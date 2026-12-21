"""Immutable payoff evaluation context, exercise decisions, and evaluation-mode guards (Section 4).

Supplies everything required to evaluate a contractual payoff deterministically
while enforcing Section 4.2 guarantees:
- No implicit system-clock dependency (explicit UTC ``effective_at`` and ``knowledge_time``).
- No market-data retrieval unless explicitly delegated to an injected resolver.
- No mutation of source observations or lifecycle snapshots.
- Strict point-in-time eligibility (no look-ahead from snapshots or future exercise events).
- Strict separation between confirmed realised data and hypothetical/simulated inputs.
- No implicit optimal-exercise assumptions for American/Bermudan options.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...core.calendar.types import UTCTimestamp
from ..base.types import InstrumentReference
from ..lifecycle.types import LifecycleSnapshot
from ..observables.protocols import ObservationResolverProtocol
from ..observables.snapshots.snapshot import ObservationSnapshot as SealedObservationSnapshot
from ..observables.types import (
    ObservationContext,
    ObservationSnapshot as CoreObservationSnapshot,
)
from ..specifications.identifiers import _text
from .enums import EvaluationMode
from .types import (
    ObservationSnapshotLike,
    PayoffNumericalPolicy,
    PayoffState,
    _freeze_mapping,
    _normalize_currency,
    _opt_decimal,
    _opt_text,
    _req_utc,
)

__all__ = (
    "PayoffParameters",
    "ExerciseDecision",
    "PayoffContext",
    "ContextValidationIssue",
    "ContextValidationReport",
    "create_realised_context",
    "create_partial_context",
    "create_scenario_context",
    "create_simulated_context",
    "create_symbolic_context",
    "validate_payoff_context",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffParameters:
    """Immutable container of contractual numeric/structural parameters supplied to payoff evaluation."""

    strike: Decimal | None = None
    quantity: Decimal | None = None
    notional: Decimal | None = None
    cap: Decimal | None = None
    floor: Decimal | None = None
    barrier_level: Decimal | None = None
    participation_rate: Decimal | None = None
    currency: str | None = None
    unit: str | None = None
    values: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "strike", _opt_decimal(self.strike, "strike"))
        object.__setattr__(self, "quantity", _opt_decimal(self.quantity, "quantity"))
        object.__setattr__(self, "notional", _opt_decimal(self.notional, "notional"))
        cap = _opt_decimal(self.cap, "cap")
        flr = _opt_decimal(self.floor, "floor")
        if cap is not None and flr is not None and cap < flr:
            raise ValueError(f"cap ({cap}) cannot be less than floor ({flr})")
        object.__setattr__(self, "cap", cap)
        object.__setattr__(self, "floor", flr)
        object.__setattr__(self, "barrier_level", _opt_decimal(self.barrier_level, "barrier_level"))
        object.__setattr__(self, "participation_rate", _opt_decimal(self.participation_rate, "participation_rate"))
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "values", _freeze_mapping(self.values, "values"))

    def get(self, key: str, default: Any = None) -> Any:
        if key in self.values:
            return self.values[key]
        if hasattr(self, key) and key != "values":
            val = getattr(self, key)
            return default if val is None else val
        return default


@dataclass(frozen=True, slots=True, kw_only=True)
class ExerciseDecision:
    """Explicit contractual or externally supplied exercise decision (never inferred via optimal exercise).

    In ``EvaluationMode.REALISED``, only decisions with ``is_confirmed_realised=True``
    are eligible; hypothetical/modelled exercise decisions must carry
    ``is_confirmed_realised=False`` and are restricted to ``SCENARIO``/``SIMULATED`` modes.
    """

    decision_id: str
    exercised: bool
    decision_time: datetime
    exercise_quantity: Decimal | None = None
    is_confirmed_realised: bool = False
    is_automatic: bool = False
    exercise_policy_reference: str | None = None
    lifecycle_event_reference: str | None = None
    notes: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "decision_id", _text(self.decision_id, "decision_id"))
        if not isinstance(self.exercised, bool):
            raise TypeError("exercised must be a bool")
        object.__setattr__(self, "decision_time", _req_utc(self.decision_time, "decision_time"))
        qty = _opt_decimal(self.exercise_quantity, "exercise_quantity")
        if qty is not None and qty < Decimal("0"):
            raise ValueError("exercise_quantity cannot be negative")
        object.__setattr__(self, "exercise_quantity", qty)
        if not isinstance(self.is_confirmed_realised, bool):
            raise TypeError("is_confirmed_realised must be a bool")
        if not isinstance(self.is_automatic, bool):
            raise TypeError("is_automatic must be a bool")
        object.__setattr__(self, "exercise_policy_reference", _opt_text(self.exercise_policy_reference, "exercise_policy_reference"))
        object.__setattr__(self, "lifecycle_event_reference", _opt_text(self.lifecycle_event_reference, "lifecycle_event_reference"))
        object.__setattr__(self, "notes", _opt_text(self.notes, "notes"))


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffContext:
    """Complete immutable evaluation environment for contractual payoffs (Section 4).

    Guarantees explicit UTC timestamps (no system clock), point-in-time safety,
    isolation between realised and hypothetical observations, and no automatic
    optimal-exercise assumptions.
    """

    evaluation_mode: EvaluationMode | str
    effective_at: datetime
    knowledge_time: datetime
    instrument_reference: InstrumentReference | None = None
    observation_snapshot: ObservationSnapshotLike | None = None
    contractual_parameters: PayoffParameters | None = None
    lifecycle_snapshot: LifecycleSnapshot | None = None
    exercise_decisions: tuple[ExerciseDecision, ...] = ()
    contractual_state: PayoffState | None = None
    numerical_policy: PayoffNumericalPolicy | None = None
    # Optional explicit inputs & opt-in injected resolver (no implicit market-data retrieval)
    realised_observations: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    hypothetical_observations: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    observation_context: ObservationContext | None = None
    observation_resolver: ObservationResolverProtocol | None = None
    currency: str | None = None
    unit: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        mode = (
            self.evaluation_mode
            if isinstance(self.evaluation_mode, EvaluationMode)
            else EvaluationMode(str(self.evaluation_mode))
        )
        eff = _req_utc(self.effective_at, "effective_at")
        kt = _req_utc(self.knowledge_time, "knowledge_time")

        if self.instrument_reference is not None and not isinstance(self.instrument_reference, InstrumentReference):
            raise TypeError("instrument_reference must be an InstrumentReference or None")
        if self.observation_snapshot is not None and not isinstance(
            self.observation_snapshot, (SealedObservationSnapshot, CoreObservationSnapshot)
        ):
            raise TypeError("observation_snapshot must be an ObservationSnapshot or None")
        if self.contractual_parameters is not None and not isinstance(self.contractual_parameters, PayoffParameters):
            raise TypeError("contractual_parameters must be a PayoffParameters or None")
        if self.lifecycle_snapshot is not None and not isinstance(self.lifecycle_snapshot, LifecycleSnapshot):
            raise TypeError("lifecycle_snapshot must be a LifecycleSnapshot or None")

        decisions = tuple(self.exercise_decisions)
        for dec in decisions:
            if not isinstance(dec, ExerciseDecision):
                raise TypeError("All exercise_decisions must be ExerciseDecision instances")

        if self.contractual_state is not None and not isinstance(self.contractual_state, PayoffState):
            raise TypeError("contractual_state must be a PayoffState or None")
        if self.numerical_policy is not None and not isinstance(self.numerical_policy, PayoffNumericalPolicy):
            raise TypeError("numerical_policy must be a PayoffNumericalPolicy or None")
        if self.observation_context is not None and not isinstance(self.observation_context, ObservationContext):
            raise TypeError("observation_context must be an ObservationContext or None")
        if self.observation_resolver is not None and not isinstance(
            self.observation_resolver, ObservationResolverProtocol
        ):
            raise TypeError("observation_resolver must satisfy ObservationResolverProtocol")

        real_obs = _freeze_mapping(self.realised_observations, "realised_observations")
        hypo_obs = _freeze_mapping(self.hypothetical_observations, "hypothetical_observations")
        meta = _freeze_mapping(self.metadata, "metadata")

        # Point-in-time cutoff enforcement on snapshots
        if self.observation_snapshot is not None:
            snap_kt = (
                self.observation_snapshot.knowledge_time
                if isinstance(self.observation_snapshot, SealedObservationSnapshot)
                else self.observation_snapshot.as_of
            )
            if snap_kt > kt:
                raise ValueError(
                    f"observation_snapshot cutoff ({snap_kt.isoformat()}) exceeds context knowledge_time "
                    f"({kt.isoformat()}); look-ahead bias is prohibited"
                )

        if self.lifecycle_snapshot is not None:
            lc_as_of = self.lifecycle_snapshot.as_of.value
            if lc_as_of > kt:
                raise ValueError(
                    f"lifecycle_snapshot as_of ({lc_as_of.isoformat()}) exceeds context knowledge_time "
                    f"({kt.isoformat()}); look-ahead bias is prohibited"
                )

        # Strict separation between realised and hypothetical/simulated inputs (Section 4.1 & 4.2)
        if mode is EvaluationMode.REALISED:
            if hypo_obs:
                raise ValueError(
                    "hypothetical_observations cannot be supplied in EvaluationMode.REALISED; "
                    "use EvaluationMode.SCENARIO or EvaluationMode.SIMULATED"
                )
            for dec in decisions:
                if not dec.is_confirmed_realised:
                    raise ValueError(
                        f"ExerciseDecision {dec.decision_id!r} is not confirmed realised; "
                        "EvaluationMode.REALISED accepts only confirmed contractual decisions"
                    )
                if dec.decision_time > kt:
                    raise ValueError(
                        f"ExerciseDecision {dec.decision_id!r} timestamp ({dec.decision_time.isoformat()}) "
                        f"exceeds context knowledge_time ({kt.isoformat()})"
                    )

        if mode is EvaluationMode.PARTIAL:
            if hypo_obs:
                raise ValueError(
                    "hypothetical_observations cannot be mixed into EvaluationMode.PARTIAL; "
                    "keep realised partial evaluations separate from scenario/simulated inputs"
                )
            for dec in decisions:
                if dec.decision_time > kt:
                    raise ValueError(
                        f"ExerciseDecision {dec.decision_id!r} timestamp ({dec.decision_time.isoformat()}) "
                        f"exceeds context knowledge_time ({kt.isoformat()})"
                    )

        object.__setattr__(self, "evaluation_mode", mode)
        object.__setattr__(self, "effective_at", eff)
        object.__setattr__(self, "knowledge_time", kt)
        object.__setattr__(self, "exercise_decisions", decisions)
        object.__setattr__(self, "realised_observations", real_obs)
        object.__setattr__(self, "hypothetical_observations", hypo_obs)
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "metadata", meta)

    @property
    def effective_numerical_policy(self) -> PayoffNumericalPolicy:
        """Return explicit numerical policy or the deterministic Decimal default."""
        return self.numerical_policy if self.numerical_policy is not None else PayoffNumericalPolicy()

    @property
    def is_realised_mode(self) -> bool:
        return self.evaluation_mode is EvaluationMode.REALISED

    @property
    def is_partial_mode(self) -> bool:
        return self.evaluation_mode is EvaluationMode.PARTIAL

    @property
    def is_hypothetical_mode(self) -> bool:
        return self.evaluation_mode in (EvaluationMode.SCENARIO, EvaluationMode.SIMULATED)

    @property
    def is_symbolic_mode(self) -> bool:
        return self.evaluation_mode is EvaluationMode.SYMBOLIC

    @property
    def has_injected_resolver(self) -> bool:
        return self.observation_resolver is not None

    def get_observation_value(self, key: str) -> tuple[Any, bool, str]:
        """Look up an observation value respecting realised-vs-hypothetical isolation.

        Returns ``(value, is_resolved, source_tag)``; never coerces a missing
        observation to zero.
        """
        if self.evaluation_mode is EvaluationMode.SYMBOLIC:
            return None, False, "symbolic_unevaluated"

        if key in self.realised_observations and self.realised_observations[key] is not None:
            return self.realised_observations[key], True, "realised"

        if self.is_hypothetical_mode and key in self.hypothetical_observations and self.hypothetical_observations[key] is not None:
            return self.hypothetical_observations[key], True, self.evaluation_mode.value

        if self.observation_snapshot is not None:
            from ..observables.resolution import _known
            from ..observables.types import ObservationValue
            snapshot = self.observation_snapshot
            cutoff = getattr(snapshot, "knowledge_time", None) or snapshot.as_of
            if cutoff > self.knowledge_time:
                return None, False, "future_snapshot"
            eligible = []
            for record in snapshot.observations:
                if key not in (record.observation_id, record.observable_id):
                    continue
                known = getattr(record, "knowledge_time", None) or _known(record)
                if known is None or known > cutoff or record.status == "withdrawn":
                    continue
                if getattr(record, "availability", "available") != "available":
                    continue
                if getattr(getattr(record, "quality", None), "status", None) == "invalid":
                    continue
                value = record.value
                if value is not None:
                    eligible.append(value.value if isinstance(value, ObservationValue) else value)
            if len(eligible) == 1:
                return eligible[0], True, "snapshot"
            if eligible:
                return None, False, "ambiguous_snapshot"
        return None, False, "unresolved"

    def get_exercise_decision(self, decision_id: str | None = None) -> ExerciseDecision | None:
        """Return the matching explicit :class:`ExerciseDecision` (never assuming optimal exercise)."""
        if not self.exercise_decisions:
            return None
        if decision_id is None:
            return self.exercise_decisions[-1]
        for dec in self.exercise_decisions:
            if dec.decision_id == decision_id:
                return dec
        return None


@dataclass(frozen=True, slots=True, kw_only=True)
class ContextValidationIssue:
    """Single validation issue found on a :class:`PayoffContext`."""

    code: str
    message: str
    severity: str = "error"


@dataclass(frozen=True, slots=True, kw_only=True)
class ContextValidationReport:
    """Structured validation outcome for a :class:`PayoffContext`."""

    is_valid: bool
    issues: tuple[ContextValidationIssue, ...]

    @property
    def errors(self) -> tuple[ContextValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "error")

    @property
    def warnings(self) -> tuple[ContextValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "warning")


# ---------------------------------------------------------------------------
# Mode-Specific Convenience Builders & Validation
# ---------------------------------------------------------------------------


def create_realised_context(
    *,
    effective_at: datetime | UTCTimestamp,
    knowledge_time: datetime | UTCTimestamp,
    instrument_reference: InstrumentReference | None = None,
    observation_snapshot: ObservationSnapshotLike | None = None,
    contractual_parameters: PayoffParameters | None = None,
    lifecycle_snapshot: LifecycleSnapshot | None = None,
    exercise_decisions: tuple[ExerciseDecision, ...] = (),
    contractual_state: PayoffState | None = None,
    numerical_policy: PayoffNumericalPolicy | None = None,
    realised_observations: Mapping[str, Any] | None = None,
    observation_resolver: ObservationResolverProtocol | None = None,
    currency: str | None = None,
    unit: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> PayoffContext:
    """Build a strict ``EvaluationMode.REALISED`` context."""
    return PayoffContext(
        evaluation_mode=EvaluationMode.REALISED,
        effective_at=effective_at,  # type: ignore[arg-type]
        knowledge_time=knowledge_time,  # type: ignore[arg-type]
        instrument_reference=instrument_reference,
        observation_snapshot=observation_snapshot,
        contractual_parameters=contractual_parameters,
        lifecycle_snapshot=lifecycle_snapshot,
        exercise_decisions=exercise_decisions,
        contractual_state=contractual_state,
        numerical_policy=numerical_policy,
        realised_observations=realised_observations or {},
        observation_resolver=observation_resolver,
        currency=currency,
        unit=unit,
        metadata=metadata or {},
    )


def create_partial_context(
    *,
    effective_at: datetime | UTCTimestamp,
    knowledge_time: datetime | UTCTimestamp,
    instrument_reference: InstrumentReference | None = None,
    observation_snapshot: ObservationSnapshotLike | None = None,
    contractual_parameters: PayoffParameters | None = None,
    lifecycle_snapshot: LifecycleSnapshot | None = None,
    exercise_decisions: tuple[ExerciseDecision, ...] = (),
    contractual_state: PayoffState | None = None,
    numerical_policy: PayoffNumericalPolicy | None = None,
    realised_observations: Mapping[str, Any] | None = None,
    currency: str | None = None,
    unit: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> PayoffContext:
    """Build an ``EvaluationMode.PARTIAL`` context tracking known vs unresolved components."""
    return PayoffContext(
        evaluation_mode=EvaluationMode.PARTIAL,
        effective_at=effective_at,  # type: ignore[arg-type]
        knowledge_time=knowledge_time,  # type: ignore[arg-type]
        instrument_reference=instrument_reference,
        observation_snapshot=observation_snapshot,
        contractual_parameters=contractual_parameters,
        lifecycle_snapshot=lifecycle_snapshot,
        exercise_decisions=exercise_decisions,
        contractual_state=contractual_state,
        numerical_policy=numerical_policy,
        realised_observations=realised_observations or {},
        currency=currency,
        unit=unit,
        metadata=metadata or {},
    )


def create_scenario_context(
    *,
    effective_at: datetime | UTCTimestamp,
    knowledge_time: datetime | UTCTimestamp,
    hypothetical_observations: Mapping[str, Any],
    realised_observations: Mapping[str, Any] | None = None,
    instrument_reference: InstrumentReference | None = None,
    contractual_parameters: PayoffParameters | None = None,
    exercise_decisions: tuple[ExerciseDecision, ...] = (),
    contractual_state: PayoffState | None = None,
    numerical_policy: PayoffNumericalPolicy | None = None,
    currency: str | None = None,
    unit: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> PayoffContext:
    """Build an ``EvaluationMode.SCENARIO`` context over explicitly supplied hypothetical observations."""
    return PayoffContext(
        evaluation_mode=EvaluationMode.SCENARIO,
        effective_at=effective_at,  # type: ignore[arg-type]
        knowledge_time=knowledge_time,  # type: ignore[arg-type]
        instrument_reference=instrument_reference,
        contractual_parameters=contractual_parameters,
        exercise_decisions=exercise_decisions,
        contractual_state=contractual_state,
        numerical_policy=numerical_policy,
        realised_observations=realised_observations or {},
        hypothetical_observations=hypothetical_observations,
        currency=currency,
        unit=unit,
        metadata=metadata or {},
    )


def create_simulated_context(
    *,
    effective_at: datetime | UTCTimestamp,
    knowledge_time: datetime | UTCTimestamp,
    hypothetical_observations: Mapping[str, Any],
    realised_observations: Mapping[str, Any] | None = None,
    instrument_reference: InstrumentReference | None = None,
    contractual_parameters: PayoffParameters | None = None,
    exercise_decisions: tuple[ExerciseDecision, ...] = (),
    contractual_state: PayoffState | None = None,
    numerical_policy: PayoffNumericalPolicy | None = None,
    currency: str | None = None,
    unit: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> PayoffContext:
    """Build an ``EvaluationMode.SIMULATED`` context for external model-generated paths and policies."""
    return PayoffContext(
        evaluation_mode=EvaluationMode.SIMULATED,
        effective_at=effective_at,  # type: ignore[arg-type]
        knowledge_time=knowledge_time,  # type: ignore[arg-type]
        instrument_reference=instrument_reference,
        contractual_parameters=contractual_parameters,
        exercise_decisions=exercise_decisions,
        contractual_state=contractual_state,
        numerical_policy=numerical_policy,
        realised_observations=realised_observations or {},
        hypothetical_observations=hypothetical_observations,
        currency=currency,
        unit=unit,
        metadata=metadata or {},
    )


def create_symbolic_context(
    *,
    effective_at: datetime | UTCTimestamp,
    knowledge_time: datetime | UTCTimestamp,
    instrument_reference: InstrumentReference | None = None,
    contractual_parameters: PayoffParameters | None = None,
    numerical_policy: PayoffNumericalPolicy | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> PayoffContext:
    """Build an ``EvaluationMode.SYMBOLIC`` context returning an unevaluated mathematical representation."""
    return PayoffContext(
        evaluation_mode=EvaluationMode.SYMBOLIC,
        effective_at=effective_at,  # type: ignore[arg-type]
        knowledge_time=knowledge_time,  # type: ignore[arg-type]
        instrument_reference=instrument_reference,
        contractual_parameters=contractual_parameters,
        numerical_policy=numerical_policy,
        metadata=metadata or {},
    )


def validate_payoff_context(context: PayoffContext) -> ContextValidationReport:
    """Validate point-in-time, mode, and policy consistency of ``context``."""
    if not isinstance(context, PayoffContext):
        raise TypeError("context must be a PayoffContext")

    issues: list[ContextValidationIssue] = []

    if context.evaluation_mode in (EvaluationMode.SCENARIO, EvaluationMode.SIMULATED):
        if not context.hypothetical_observations and not context.realised_observations and context.observation_snapshot is None:
            issues.append(
                ContextValidationIssue(
                    code="EMPTY_HYPOTHETICAL_CONTEXT",
                    message=f"{context.evaluation_mode.value} context supplies no hypothetical or realised observations",
                    severity="warning",
                )
            )

    if context.evaluation_mode is EvaluationMode.REALISED and context.numerical_policy is not None:
        if context.numerical_policy.backend.value != "decimal":
            issues.append(
                ContextValidationIssue(
                    code="NON_DECIMAL_REALISED_BACKEND",
                    message="Realised contractual payoff evaluation should use NumericalBackend.DECIMAL",
                    severity="warning",
                )
            )

    if context.contractual_state is not None and context.contractual_state.as_of > context.knowledge_time:
        issues.append(
            ContextValidationIssue(
                code="STATE_EXCEEDS_KNOWLEDGE_TIME",
                message=(
                    f"contractual_state.as_of ({context.contractual_state.as_of.isoformat()}) "
                    f"exceeds context knowledge_time ({context.knowledge_time.isoformat()})"
                ),
            )
        )

    return ContextValidationReport(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )

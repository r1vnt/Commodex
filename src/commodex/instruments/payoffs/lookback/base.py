"""Shared immutable base class for fixed-strike and floating-strike lookback payoffs (Section 12)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..enums import (
    EvaluationMode,
    EvaluationStatus,
    ObservationTreatment,
    PayoffOutcomeType,
    PayoffRight,
)
from ..linear.base import (
    QuotationScale,
    RoundingConfig,
    _normalize_ccy,
    apply_rounding,
    validate_contract_multiplier,
)
from ..types import PayoffResult, PayoffState
from ..vanilla.base import OptionPositionSide
from .continuous import evaluate_continuous_lookback_extrema
from .discrete import evaluate_discrete_lookback_extrema
from .historical_extrema import LookbackRevisionPolicy, RealisedExtrema

__all__ = ("BaseLookbackPayoff",)


@dataclass(frozen=True, kw_only=True)
class BaseLookbackPayoff(NonLinearPayoff):
    """Common immutable base for all lookback commodity option payoffs (Section 12)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.STATE_DEPENDENT,
            PayoffCapability.SCALAR,
        }
    )

    currency: str
    right: PayoffRight
    path_key: str
    monitoring: ObservationTreatment = ObservationTreatment.DISCRETE
    revision_policy: LookbackRevisionPolicy = LookbackRevisionPolicy.LATEST_AVAILABLE
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    contract_multiplier: Decimal = Decimal("1")
    quotation_scale: QuotationScale | None = None
    rounding: RoundingConfig | None = None
    window_start: date | datetime | None = None
    window_end: date | datetime | None = None
    expected_observation_count: int | None = None
    require_all_final: bool = False
    external_attestation_key: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        r = self.right if isinstance(self.right, PayoffRight) else PayoffRight(str(self.right))
        if r not in (PayoffRight.CALL, PayoffRight.PUT):
            raise ValueError(f"Lookback option right must be CALL or PUT (got {r!r})")
        object.__setattr__(self, "right", r)
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        mon = (
            self.monitoring
            if isinstance(self.monitoring, ObservationTreatment)
            else ObservationTreatment(str(self.monitoring))
        )
        object.__setattr__(self, "monitoring", mon)
        rp = (
            self.revision_policy
            if isinstance(self.revision_policy, LookbackRevisionPolicy)
            else LookbackRevisionPolicy(str(self.revision_policy))
        )
        object.__setattr__(self, "revision_policy", rp)
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        if self.window_start is not None and self.window_end is not None:
            if type(self.window_start) is not type(self.window_end):
                raise TypeError("window_start and window_end must have matching type")
            if self.window_end < self.window_start:  # type: ignore[operator]
                raise ValueError("window_end cannot precede window_start")
        if self.external_attestation_key is not None:
            object.__setattr__(
                self, "external_attestation_key", _text(self.external_attestation_key, "external_attestation_key")
            )

    def resolve_extrema(self, context: Any) -> RealisedExtrema:
        """Resolve realised extrema preserving known max/min separately from future requirements."""
        if self.monitoring is ObservationTreatment.CONTINUOUS:
            return evaluate_continuous_lookback_extrema(
                context=context,
                path_key=self.path_key,
                external_attestation_key=self.external_attestation_key,
                revision_policy=self.revision_policy,
                window_start=self.window_start,
                window_end=self.window_end,
                require_all_final=self.require_all_final,
            )
        return evaluate_discrete_lookback_extrema(
            context=context,
            path_key=self.path_key,
            revision_policy=self.revision_policy,
            window_start=self.window_start,
            window_end=self.window_end,
            expected_count=self.expected_observation_count,
            require_all_final=self.require_all_final,
        )

    def _build_partial_result(
        self,
        *,
        extrema: RealisedExtrema,
        mode: EvaluationMode,
        context: Any,
        extra_unresolved: tuple[str, ...] = (),
    ) -> PayoffResult:
        as_of = getattr(context, "effective_at", None) or datetime(1970, 1, 1, tzinfo=timezone.utc)
        state = PayoffState(
            state_id=f"{self.payoff_id}:state",
            as_of=as_of,
            step_index=extrema.observation_count,
            values={
                "known_maximum": extrema.known_maximum,
                "known_minimum": extrema.known_minimum,
                "future_requirements": extrema.future_requirements,
            },
        )
        diag = [
            f"monitoring={self.monitoring.value}",
            f"extrema_detail={extrema.detail}",
            f"revision_policy={extrema.revision_policy.value}",
        ]
        if extrema.known_maximum is not None:
            diag.append(f"known_maximum={format(extrema.known_maximum.normalize(), 'f')}")
        if extrema.known_minimum is not None:
            diag.append(f"known_minimum={format(extrema.known_minimum.normalize(), 'f')}")

        status = EvaluationStatus.PARTIAL if extrema.observation_count > 0 else EvaluationStatus.UNRESOLVED
        unres = tuple(dict.fromkeys((*extrema.future_requirements, *extra_unresolved)))
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=status,
            outcome_type=PayoffOutcomeType.CASH,
            mode=mode,
            value=None,
            currency=self.currency,
            unit=self.currency,
            resulting_state=state,
            unresolved_requirements=unres or (self.path_key,),
            diagnostics=tuple(diag),
        )

    def _build_complete_result(
        self,
        *,
        per_unit: Decimal,
        total_qty: Decimal,
        extrema: RealisedExtrema,
        mode: EvaluationMode,
        context: Any,
        extra_diagnostics: tuple[str, ...] = (),
    ) -> PayoffResult:
        as_of = getattr(context, "effective_at", None) or datetime(1970, 1, 1, tzinfo=timezone.utc)
        state = PayoffState(
            state_id=f"{self.payoff_id}:state",
            as_of=as_of,
            step_index=extrema.observation_count,
            values={
                "known_maximum": extrema.known_maximum,
                "known_minimum": extrema.known_minimum,
                "future_requirements": (),
            },
        )
        signed = apply_rounding(
            per_unit * total_qty * self.position_side.sign, self.rounding, unit=self.currency
        )
        diag = [
            f"monitoring={self.monitoring.value}",
            f"payoff_per_unit={format(per_unit.normalize(), 'f')}",
            *extra_diagnostics,
        ]
        if extrema.known_maximum is not None:
            diag.append(f"M_T={format(extrema.known_maximum.normalize(), 'f')}")
        if extrema.known_minimum is not None:
            diag.append(f"m_T={format(extrema.known_minimum.normalize(), 'f')}")
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=mode,
            value=signed,
            quantity=total_qty,
            currency=self.currency,
            unit=self.currency,
            resulting_state=state,
            diagnostics=tuple(diag),
        )

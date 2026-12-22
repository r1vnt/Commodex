"""Shared plumbing for the per-source generators in the ``from_*`` modules.

Each source module turns one kind of input (payoff outcomes, schedules,
deliveries...) into candidate cashflows plus everything the source learned on
the way: observations still needed, lifecycle events awaited, non-monetary
outcomes and diagnostics. They all return a :class:`SourceOutput`, and
:class:`~.engine.CashFlowGenerationEngine` adds the outputs together in a
fixed source order before reconciling against prior cashflows.

:class:`GenerationScope` carries what every source needs from the run: the
instrument identity, the specification version, the context (perspective
party, rounding, evaluation time) and the standard metadata stamp.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from ...base.protocols import InstrumentProtocol
from ..currency.rounding import RoundingLevel
from ..identifiers import CurrencyCode, InstrumentId, LegId, ObligationId, SpecificationVersion
from ..metadata import CashFlowMetadata
from ..references import PartyReference
from ..base import CashFlow
from .context import CashFlowContext
from .enums import CashFlowGenerationSource
from .result import (
    GenerationDiagnostic,
    NonMonetaryOutcome,
    RequiredLifecycleEvent,
    RequiredObservation,
    UnresolvedScheduleEntry,
)

__all__ = [
    "GenerationScope",
    "SourceOutput",
]

ZERO = Decimal("0")


def _specification_version(instrument: InstrumentProtocol, context: CashFlowContext) -> SpecificationVersion | None:
    if context.specification_version is not None:
        return context.specification_version
    terms = instrument.get_terms() if hasattr(instrument, "get_terms") else None
    spec_ref = getattr(terms, "specification_reference", None)
    if spec_ref is not None:
        ver = getattr(spec_ref, "version", None)
        if ver is not None:
            return SpecificationVersion(str(ver))
    return None


@dataclass(frozen=True, slots=True)
class GenerationScope:
    """Run-wide facts shared by every source generator."""

    instrument_id: InstrumentId
    instrument_version: str
    context: CashFlowContext
    specification_version: SpecificationVersion | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.context, CashFlowContext):
            raise TypeError(f"Expected CashFlowContext, got {type(self.context).__name__}")
        object.__setattr__(self, "instrument_id", InstrumentId(str(self.instrument_id)))
        object.__setattr__(self, "instrument_version", str(self.instrument_version))

    @classmethod
    def for_instrument(cls, instrument: InstrumentProtocol, context: CashFlowContext) -> GenerationScope:
        """Scope for ``instrument``; the context's specification version wins over the instrument's terms."""
        if not isinstance(context, CashFlowContext):
            raise TypeError(f"Expected CashFlowContext, got {type(context).__name__}")
        return cls(
            InstrumentId(str(instrument.instrument_id)),
            str(instrument.version),
            context,
            _specification_version(instrument, context),
        )

    def metadata(self, source: CashFlowGenerationSource, extra: dict[str, object] | None = None) -> CashFlowMetadata:
        """Standard metadata: generation source, instrument version, calculation time, spec version."""
        attrs: dict[str, object] = {
            "generation_source": source.value,
            "instrument_version": self.instrument_version,
        }
        if extra:
            attrs.update(extra)
        return CashFlowMetadata(
            calculated_at=self.context.evaluation_time,
            source_specification_version=self.specification_version,
            attributes=attrs,
        )

    def round_amount(self, value: Decimal, currency: CurrencyCode) -> Decimal:
        """Apply the context's individual-cashflow rounding, if any."""
        schedule = self.context.rounding_schedule
        if schedule is None:
            return value
        return schedule.apply(RoundingLevel.INDIVIDUAL_CASHFLOW, value, currency=currency).rounded_value

    def perspective(self, default: PartyReference) -> PartyReference:
        """The context's perspective party, or ``default`` when none is set."""
        return self.context.perspective_party if self.context.perspective_party is not None else default


def obligation_id(raw: ObligationId | str | None) -> ObligationId | None:
    if raw is None or isinstance(raw, ObligationId):
        return raw
    return ObligationId(str(raw))


def leg_id(raw: LegId | str | None) -> LegId | None:
    return LegId(str(raw)) if raw is not None else None


@dataclass(slots=True)
class SourceOutput:
    """Everything one source produced. Outputs add together in order with ``+``."""

    cashflows: list[CashFlow] = field(default_factory=list)
    required_observations: list[RequiredObservation] = field(default_factory=list)
    required_lifecycle_events: list[RequiredLifecycleEvent] = field(default_factory=list)
    unresolved_schedules: list[UnresolvedScheduleEntry] = field(default_factory=list)
    non_monetary_outcomes: list[NonMonetaryOutcome] = field(default_factory=list)
    diagnostics: list[GenerationDiagnostic] = field(default_factory=list)
    cancelled_obligation_ids: set[ObligationId] = field(default_factory=set)

    def __add__(self, other: SourceOutput) -> SourceOutput:
        if not isinstance(other, SourceOutput):
            return NotImplemented
        return SourceOutput(
            self.cashflows + other.cashflows,
            self.required_observations + other.required_observations,
            self.required_lifecycle_events + other.required_lifecycle_events,
            self.unresolved_schedules + other.unresolved_schedules,
            self.non_monetary_outcomes + other.non_monetary_outcomes,
            self.diagnostics + other.diagnostics,
            self.cancelled_obligation_ids | other.cancelled_obligation_ids,
        )

    def observe(
        self,
        keys,
        source: CashFlowGenerationSource,
        cashflow_id,
        obligation: ObligationId | None,
    ) -> None:
        """Record each key in ``keys`` as an observation the cashflow still needs."""
        for key in keys:
            self.required_observations.append(RequiredObservation(
                observation_key=key, source=source, related_cashflow_id=cashflow_id, related_obligation_id=obligation,
            ))

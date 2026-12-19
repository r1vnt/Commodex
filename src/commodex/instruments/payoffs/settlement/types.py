"""Core types, enums, and base abstraction for payoff settlement outcomes (Section 32).

Settlement outcomes express the contractual economic obligation produced by payoff evaluation
(cash payment, physical delivery, entitlement transfer, futures position creation, instrument
creation, service right, hybrid obligations, or no further obligation) along with event/timing
references for downstream ``instruments/cashflows/`` binding — without executing brokerage
trades or duplicating clearing-house variation settlement.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ...specifications.identifiers import _text

__all__ = (
    "SettlementOutcomeKind",
    "PositionDirection",
    "ObligationDirection",
    "BaseSettlementOutcome",
    "NoFurtherObligationOutcome",
)


class SettlementOutcomeKind(StrEnum):
    """Canonical settlement outcome classifications (Section 32.1)."""

    CASH = "cash"
    PHYSICAL = "physical"
    ENTITLEMENT = "entitlement"
    POSITION_CREATION = "position_creation"
    INSTRUMENT_CREATION = "instrument_creation"
    SERVICE = "service"
    HYBRID = "hybrid"
    CONDITIONAL = "conditional"
    PROVISIONAL = "provisional"
    RESIDUAL = "residual"
    NO_FURTHER_OBLIGATION = "no_further_obligation"


class PositionDirection(StrEnum):
    """Direction of a created futures, forward, or swap position (Section 32.2)."""

    LONG = "long"
    SHORT = "short"


class ObligationDirection(StrEnum):
    """Contractual performance direction for cash, physical, entitlement, or service obligations."""

    RECEIVE = "receive"
    PAY = "pay"
    DELIVER = "deliver"
    ACCEPT = "accept"
    PROVIDE = "provide"
    CONSUME = "consume"


@dataclass(frozen=True, kw_only=True)
class BaseSettlementOutcome:
    """Immutable base for all non-cash and cash payoff settlement outcomes."""

    outcome_id: str = "outcome"
    outcome_kind: SettlementOutcomeKind
    leg_id: str | None = None
    event_reference: str | None = None
    timing_reference: str | None = None
    settlement_convention_reference: str | None = None
    diagnostics: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "outcome_id", _text(self.outcome_id, "outcome_id"))
        k = (
            self.outcome_kind
            if isinstance(self.outcome_kind, SettlementOutcomeKind)
            else SettlementOutcomeKind(str(self.outcome_kind))
        )
        object.__setattr__(self, "outcome_kind", k)
        for attr in ("leg_id", "event_reference", "timing_reference", "settlement_convention_reference"):
            val = getattr(self, attr)
            if val is not None:
                object.__setattr__(self, attr, _text(val, attr))
        object.__setattr__(self, "diagnostics", tuple(str(d) for d in self.diagnostics))


@dataclass(frozen=True, kw_only=True)
class NoFurtherObligationOutcome(BaseSettlementOutcome):
    """Explicit outcome representing a valid expiry, lapse, or zero-obligation discharge (Section 32.1)."""

    outcome_kind: SettlementOutcomeKind = SettlementOutcomeKind.NO_FURTHER_OBLIGATION
    reason: str = "expired_without_exercise"

    def __post_init__(self) -> None:
        object.__setattr__(self, "outcome_kind", SettlementOutcomeKind.NO_FURTHER_OBLIGATION)
        object.__setattr__(self, "reason", _text(self.reason, "reason"))
        super().__post_init__()

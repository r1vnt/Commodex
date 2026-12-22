"""Partial termination: part of an outstanding period's quantity ends early.

The terminated quantity is recorded in the quantity ledger as a
``PARTIAL_TERMINATION`` amendment, so the original contracted quantity stays
readable. Only outstanding periods can be partially terminated.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..quantities.adjustments import (
    QuantityAmendment,
    QuantityAmendmentKind,
    QuantityLedger,
)
from ..quantities.fixed import QuantityAmount
from ..settlement.closeout import CloseoutResult
from .definitions import ForwardEventType, forward_event

__all__ = ["PartialTermination", "PartialTerminationResult", "partially_terminate"]


@dataclass(frozen=True, slots=True, kw_only=True)
class PartialTermination:
    termination_id: str
    instrument_id: str
    period: str
    quantity: QuantityAmount
    effective_at: datetime
    recorded_at: datetime
    reason: str
    closeout: CloseoutResult | None = None

    def __post_init__(self):
        for name in ("termination_id", "instrument_id", "period", "reason"):
            object.__setattr__(self, name, _text(str(getattr(self, name)), name))
        if not isinstance(self.quantity, QuantityAmount) or self.quantity.magnitude <= 0:
            raise ForwardValidationError("A partial termination ends a positive quantity")
        for name in ("effective_at", "recorded_at"):
            value = getattr(self, name)
            if not isinstance(value, datetime) or value.tzinfo is None:
                raise ForwardValidationError(f"{name} must be a timezone-aware datetime")
        if self.closeout is not None and not (isinstance(self.closeout, CloseoutResult)
                                              and self.closeout.closeout.is_partial):
            raise ForwardValidationError("A partial termination carries a partial closeout")


@dataclass(frozen=True, slots=True)
class PartialTerminationResult:
    amendment: QuantityAmendment
    event: object
    ledger: QuantityLedger | None


def partially_terminate(termination: PartialTermination, *, ledger: QuantityLedger | None = None,
                        settled_periods=()) -> PartialTerminationResult:
    """Record the terminated quantity; the ledger rejects terminating more than is outstanding."""
    if not isinstance(termination, PartialTermination):
        raise ForwardValidationError("Supply a partial termination")
    if termination.period in set(settled_periods):
        raise ForwardValidationError(f"{termination.period} is already settled and cannot be terminated")
    amendment = (termination.closeout.amendment if termination.closeout and termination.closeout.amendment else
                 QuantityAmendment(f"{termination.termination_id}:amendment",
                                   QuantityAmendmentKind.PARTIAL_TERMINATION, termination.period,
                                   termination.quantity, termination.effective_at, reason=termination.reason))
    if amendment.period != termination.period or amendment.quantity != termination.quantity:
        raise ForwardValidationError("The closeout terminated a different period or quantity")
    if ledger is not None:
        ledger = ledger.record(amendment)
    key = termination.instrument_id
    event = forward_event(
        ForwardEventType.PARTIAL_TERMINATION, event_id=f"{key}:partial-termination:{termination.termination_id}",
        instrument_id=key, effective_at=termination.effective_at, recorded_at=termination.recorded_at,
        payload={"termination_id": termination.termination_id, "period": termination.period,
                 "quantity": str(termination.quantity.magnitude), "unit": termination.quantity.unit,
                 "reason": termination.reason},
    )
    return PartialTerminationResult(amendment, event, ledger)

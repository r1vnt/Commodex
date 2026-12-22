"""Full termination of a forward before its natural end.

The termination records its basis and reason. If a closeout was agreed or
determined (see ``settlement.closeout``), its payments and the deliveries it
extinguished are carried with the termination; otherwise the outstanding
deliveries are extinguished by the termination itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from ...specifications.identifiers import _text
from ..delivery.failures import extinguish
from ..exceptions import ForwardValidationError
from ..settlement.closeout import CloseoutResult
from .definitions import ForwardEventType, forward_event

__all__ = ["FullTermination", "TerminationBasis", "TerminationResult", "terminate"]


class TerminationBasis(StrEnum):
    MUTUAL = "mutual"
    TERMINATION_RIGHT = "termination_right"
    DEFAULT = "default"
    FORCE_MAJEURE = "force_majeure"
    ILLEGALITY = "illegality"


@dataclass(frozen=True, slots=True, kw_only=True)
class FullTermination:
    termination_id: str
    instrument_id: str
    basis: TerminationBasis
    effective_at: datetime
    recorded_at: datetime
    reason: str
    closeout: CloseoutResult | None = None

    def __post_init__(self):
        for name in ("termination_id", "instrument_id", "reason"):
            object.__setattr__(self, name, _text(str(getattr(self, name)), name))
        object.__setattr__(self, "basis", TerminationBasis(self.basis))
        for name in ("effective_at", "recorded_at"):
            value = getattr(self, name)
            if not isinstance(value, datetime) or value.tzinfo is None:
                raise ForwardValidationError(f"{name} must be a timezone-aware datetime")
        if self.closeout is not None:
            if not isinstance(self.closeout, CloseoutResult):
                raise ForwardValidationError("Supply a closeout result")
            if self.closeout.closeout.is_partial:
                raise ForwardValidationError("A partial closeout is a partial termination")
            if self.closeout.closeout.instrument_id != self.instrument_id:
                raise ForwardValidationError("The closeout belongs to another forward")


@dataclass(frozen=True, slots=True)
class TerminationResult:
    termination: FullTermination
    event: object
    extinguished: tuple
    cashflows: tuple


def terminate(termination: FullTermination, deliveries=()) -> TerminationResult:
    if not isinstance(termination, FullTermination):
        raise ForwardValidationError("Supply a full termination")
    closeout = termination.closeout
    if closeout is not None:
        extinguished, cashflows = closeout.extinguished, closeout.cashflows
        if deliveries:
            raise ForwardValidationError("The closeout already settled the outstanding deliveries")
    else:
        extinguished = tuple(extinguish(d, at=termination.effective_at, by="termination",
                                        reason=termination.reason) for d in deliveries)
        cashflows = ()
    key = termination.instrument_id
    payload = {"termination_id": termination.termination_id, "basis": termination.basis.value,
               "reason": termination.reason}
    if closeout is not None:
        payload["closeout_id"] = closeout.closeout.closeout_id
    event = forward_event(ForwardEventType.FULL_TERMINATION, event_id=f"{key}:termination:{termination.termination_id}",
                          instrument_id=key, effective_at=termination.effective_at,
                          recorded_at=termination.recorded_at, payload=payload)
    return TerminationResult(termination, event, extinguished, cashflows)

"""Election events: quantity, timing, pricing and destination elections.

The flexibility and pricing packages decide whether an election is valid;
this module records each one as a lifecycle event. An accepted election
occurred; a rejected one is recorded as failed with its reason, so the
history shows what was attempted as well as what took effect.
"""

from __future__ import annotations

from ...lifecycle.enums import LifecycleEventStatus
from ..exceptions import ForwardValidationError
from .definitions import ForwardEventType, forward_event

__all__ = ["ELECTION_EVENT_TYPES", "election_events"]

ELECTION_EVENT_TYPES = {
    "quantity": ForwardEventType.QUANTITY_ELECTION,
    "timing": ForwardEventType.TIMING_ELECTION,
    "pricing": ForwardEventType.PRICING_ELECTION,
    "destination": ForwardEventType.DESTINATION_ELECTION,
}


def _describe(election) -> dict:
    fields = {}
    for name in ("right_id", "tranche_id", "choice", "change"):
        value = getattr(election, name, None)
        if value is not None:
            fields[name] = str(value)
    quantity = getattr(election, "quantity", None)
    if quantity is not None:
        fields["quantity"] = str(getattr(quantity, "magnitude", quantity))
    window = getattr(election, "window", None) or getattr(election, "interval", None)
    if window is not None:
        fields["window_start"] = str(getattr(window, "start", ""))
    return fields


def election_events(kind: str, elections, *, instrument_id: str):
    """``elections`` is an outcome's ``history`` of ``(election, reason)`` pairs, or plain accepted elections.

    An empty reason means the election was accepted.
    """
    if kind not in ELECTION_EVENT_TYPES:
        raise ForwardValidationError(f"Unknown election kind {kind!r}")
    events = []
    for item in elections:
        election, reason = item if isinstance(item, tuple) else (item, "")
        made_at = getattr(election, "made_at", None) or getattr(election, "elected_at", None)
        identifier = getattr(election, "election_id", None) or (
            f"{election.tranche_id}:r{election.revision}" if hasattr(election, "tranche_id") else None)
        if made_at is None or identifier is None:
            raise ForwardValidationError("An election needs an id and the time it was made")
        payload = {"party": str(election.party), "accepted": not reason, **_describe(election)}
        if reason:
            payload["rejection_reason"] = reason
        events.append(forward_event(
            ELECTION_EVENT_TYPES[kind], event_id=f"{instrument_id}:election:{identifier}", instrument_id=instrument_id,
            status=LifecycleEventStatus.FAILED if reason else LifecycleEventStatus.OCCURRED, occurred_at=made_at,
            recorded_at=made_at, payload=payload,
        ))
    return tuple(events)

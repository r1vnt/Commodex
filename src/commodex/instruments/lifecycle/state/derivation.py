"""Replay observable facts, preserving superseded events for historical cutoffs."""

from dataclasses import replace

from ..base import _compare_temporal_for_query
from ..events.ordering import order_events
from ..events.priorities import get_event_priority
from ..enums import LifecycleEventType
from .payment_state import project_payment
from ..types import LifecycleEvent, _temporal_point
from .transitions import apply_transition
from .types import InstrumentState

_TARGETS = {
    "contract_formation": ("contractual", "effective"),
    "maturity": ("contractual", "matured"),
    "early_termination": ("contractual", "terminated"),
    "natural_termination": ("contractual", "terminated"),
    "cancellation": ("contractual", "terminated"),
    "listing": ("listing", "listed"), "series_activation": ("listing", "listed"),
    "trading_open": ("trading", "open"), "first_trade": ("trading", "open"),
    "trading_close": ("trading", "closed"), "last_trade": ("trading", "closed"),
    "suspension": ("trading", "suspended"),
    "exercise_window_open": ("exercise", "eligible"), "exercise": ("exercise", "exercised"),
    "lapse": ("exercise", "lapsed"),
    "pricing_start": ("pricing", "in_progress"),
    "delivery_start": ("delivery", "in_progress"), "first_delivery": ("delivery", "in_progress"),
    "partial_delivery": ("delivery", "partial"), "payment_due": ("payment", "due"),
    "archival": ("record", "archived"),
}


def _project(state, event):
    data = event.payload
    kind = event.event_type
    at = event.occurred_at or event.effective_at

    def move(dimension, target, **facts):
        if getattr(state, dimension) == target:
            return state
        return apply_transition(state, dimension, target, at=at, **facts)

    if kind == "state_transition":
        return apply_transition(state, data["dimension"], data["target"], at=at, **data["evidence"])
    if state.record != "active":
        raise ValueError("Cannot change a historical record")
    if data.get("settlement_event_kind") and data.get("obligation_ids"):
        state = replace(state, obligation="outstanding",
                        outstanding_obligation_ids=state.outstanding_obligation_ids.union(
                            data["obligation_ids"]
                        ))
    if kind == "exercise_deadline" and state.exercise == "eligible":
        # The right is no longer open. Lapse requires a separate determination.
        return replace(state, exercise="pending")
    if data.get("action") == "delisting":
        return move("listing", "delisted")
    if "listing_id" in data and kind in ("suspension", "resumption"):
        if kind == "suspension":
            return move("listing", "suspended")
        return move("listing", "listed", relisting_reference=data["listing_id"])
    if kind == "resumption":
        return move("trading", data.get("resumed_status", "open"))
    if data.get("trading_event") == "CLOSE_ONLY":
        return move("trading", "close_only")
    if data.get("trading_event") == "TRADING_TERMINATION":
        return move("trading", "terminated")
    if "termination_status" in data and kind != "archival":
        if data["termination_status"] == "terminated":
            result = move("contractual", "terminated")
            residual = result.outstanding_obligation_ids
            if data.get("termination_event_kind") == "discharge":
                residual = residual.difference(data["obligation_ids"])
            residual = residual.union(data.get("residual_obligation_ids", ()))
            if residual or result.outstanding_obligation_ids:
                return replace(result, outstanding_obligation_ids=residual,
                               obligation="outstanding" if residual else "discharged")
            return result
        return state
    fixing = data.get("fixing_event_kind")
    if fixing in ("fixing_accepted", "fixing_correction"):
        remaining = state.mandatory_fixings - {data["fixing_id"]}
        return replace(state, mandatory_fixings=remaining)
    if fixing == "final_price_confirmed":
        return move("pricing", "finalised")
    if fixing == "price_determined":
        return move("pricing", "provisional")
    if data.get("milestone") == "delivery_completion" and event.status == "completed":
        return move("delivery", "complete", performance_confirmed=True)
    if data.get("settlement_event_kind") == "settlement_confirmation":
        if data["state_status"] == "completed":
            return move("settlement", "complete", settlement_confirmed=True)
        if data["state_status"] == "partially_settled":
            return move("settlement", "partial")
    if data.get("settlement_event_kind") == "provisional_settlement":
        return move("settlement", "provisional")
    if "payment_obligation_ids" in data:
        return project_payment(state, data)
    if data.get("payment_event_kind") == "payment_overdue":
        return move("payment", "overdue")
    if data.get("payment_event_kind") == "partial_payment":
        return move("payment", "partial")
    if kind == "discharge" and event.status == "completed" and data.get("obligation_id"):
        oid = data["obligation_id"]
        if oid not in state.outstanding_obligation_ids:
            raise ValueError("Unknown outstanding obligation")
        residual = state.outstanding_obligation_ids - {oid}
        return replace(state, outstanding_obligation_ids=residual,
                       obligation=state.obligation if residual else "discharged")
    if kind == "exercise" and data.get("is_partial"):
        move("exercise", "exercised", exercise_authorisation=data.get("exercise_authorisation"))
        return state
    if kind in _TARGETS:
        return move(*_TARGETS[kind], exercise_authorisation=data.get("exercise_authorisation"))
    return state


def _visible_events(initial, events, cutoff):
    history = {}
    for event in events:
        if not isinstance(event, LifecycleEvent) or event.instrument_id != initial.instrument_id:
            raise ValueError("Expected a lifecycle event for this instrument")
        if history.setdefault(event.event_id, event) != event:
            raise ValueError("Conflicting events with the same ID")
    visible = {}
    replacements = {}
    for key, event in history.items():
        if event.status not in ("occurred", "completed", "confirmed", "due", "partially_completed"):
            continue
        if event.occurred_at is None and event.effective_at is None:
            raise ValueError("State changes require an occurrence or effective time")
        times = (event.recorded_at, event.published_at, event.occurred_at, event.effective_at)
        if cutoff and any(_compare_temporal_for_query(t, cutoff) > 0 for t in times if t is not None):
            continue
        visible[key] = event
        previous = event.supersedes_event_id
        if previous:
            if previous not in history or previous in replacements:
                raise ValueError("Unknown or ambiguous supersession")
            replacements[previous] = key
    # Preserve input sequence for same-time explicit changes and preserve a
    # correction's original place among peers when the effective time is unchanged.
    ordered = []
    for index, key in enumerate(history):
        if history[key].supersedes_event_id:
            continue
        while key in replacements:
            key = replacements.pop(key)
        if key in visible:
            event = visible[key]
            if event.event_type == "state_transition" and "sequence_number" not in event.payload:
                event = replace(event, payload={**event.payload, "sequence_number": index})
            if "payment_sequence" in event.payload:
                # Same-day invoice changes follow the payment engine's accepted order.
                event = replace(event, payload={
                    "priority": get_event_priority(LifecycleEventType.PAYMENT_RECEIVED),
                    "sequence_number": event.payload["payment_sequence"], **event.payload,
                })
            ordered.append(event)
    if replacements:
        raise ValueError("Cyclic or disconnected supersession")
    return order_events(ordered)


def derive_state(initial: InstrumentState, events=(), *, as_of=None) -> InstrumentState:
    """Replay confirmed facts visible at the cutoff, ignoring forecasts and schedules."""
    state = initial
    for event in _visible_events(initial, events, _temporal_point(as_of, "as_of")):
        state = _project(state, event)
    return state

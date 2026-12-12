"""Scheduled lifecycle queries. No inference of actual delivery, payment or exercise."""

from datetime import date, timedelta

from ..types import DateRange, IntervalSet, TimeInterval, UTCTimestamp
from .enums import *
from .types import LifecycleError, MissingLifecycleInput, temporal


def get_contract_event(lifecycle, event_type, *, occurrence_index=0):
    kind = ContractEventType.from_wire(event_type)
    event = next(
        (
            e
            for e in lifecycle.events
            if e.event_type == kind and e.occurrence_index == occurrence_index
        ),
        None,
    )
    if event is None:
        raise MissingLifecycleInput(
            f"Event {kind}:{occurrence_index} is not defined for this contract."
        )
    return event


def get_contract_events(lifecycle, event_types=None):
    kinds = (
        None
        if event_types is None
        else {ContractEventType.from_wire(v) for v in event_types}
    )
    return tuple(e for e in lifecycle.events if kinds is None or e.event_type in kinds)


def event_value(
    lifecycle, event_type, *, occurrence_index=0, precision=None, timezone=None
):
    event = get_contract_event(lifecycle, event_type, occurrence_index=occurrence_index)
    if event.value is None:
        raise MissingLifecycleInput(
            f"{event.event_type} has no resolved value ({event.applicability})."
        )
    value = event.value
    if precision == "timestamp" and not isinstance(value, UTCTimestamp):
        raise MissingLifecycleInput(
            "Only a date is known; an exact cutoff cannot be inferred."
        )
    if precision == "date" and isinstance(value, UTCTimestamp):
        if timezone is None and event.event_date is not None:
            return event.event_date
        zone = timezone or event.timezone
        if zone is None:
            raise MissingLifecycleInput("An explicit local date timezone is required.")
        return value.to_local(zone).naive.date()
    return value


def get_contract_event_window(lifecycle, window_type):
    """Return all disjoint windows, preserving explicit endpoint inclusion policies."""
    kind = LifecycleWindowType.from_wire(window_type)
    return tuple(w for w in lifecycle.windows if w.window_type == kind)


def get_contract_window_set(lifecycle, window_type):
    """Canonical half-open union, without bridging gaps or rounding timestamp endpoints."""
    values = []
    for window in get_contract_event_window(lifecycle, window_type):
        if not window.include_start or window.include_end:
            raise LifecycleError(
                "IntervalSet projection requires half-open windows; use explicit windows for other boundaries."
            )
        cls = DateRange if type(window.start) is date else TimeInterval
        values.append(cls(window.start, window.end))
    return IntervalSet(values)


def _compare(value, at):
    if type(value) is not type(at):
        return None
    return (value > at) - (value < at)


def get_lifecycle_state(lifecycle, at):
    """Return coexisting scheduled states. Precision gaps yield UNKNOWN."""
    at = temporal(at)
    states, unknown = set(), False
    active = {
        LifecycleWindowType.TRADING: LifecycleState.TRADING,
        LifecycleWindowType.NOTICE: LifecycleState.NOTICE_ELIGIBLE,
        LifecycleWindowType.EXERCISE: LifecycleState.EXERCISE_ELIGIBLE,
        LifecycleWindowType.DELIVERY: LifecycleState.DELIVERY_ELIGIBLE,
        LifecycleWindowType.FIXING: LifecycleState.FIXING_IN_PROGRESS,
    }
    ended = {
        LifecycleWindowType.NOTICE: LifecycleState.NOTICE_CLOSED,
        LifecycleWindowType.EXERCISE: LifecycleState.EXERCISE_CLOSED,
        LifecycleWindowType.DELIVERY: LifecycleState.DELIVERY_PERIOD_ENDED,
        LifecycleWindowType.FIXING: LifecycleState.FIXING_COMPLETE,
    }
    for window in lifecycle.windows:
        if type(window.start) is not type(at):
            unknown = True
            continue
        if window.contains(at) and window.window_type in active:
            states.add(active[window.window_type])
        if (
            at > window.end or at == window.end and not window.include_end
        ) and window.window_type in ended:
            states.add(ended[window.window_type])
    after = {
        ContractEventType.ANN: LifecycleState.ANNOUNCED,
        ContractEventType.FLD: LifecycleState.LISTED,
        ContractEventType.LTD: LifecycleState.TRADING_TERMINATED,
        ContractEventType.LTT: LifecycleState.TRADING_TERMINATED,
        ContractEventType.EXP: LifecycleState.EXPIRED,
        ContractEventType.OPT_EXP: LifecycleState.EXPIRED,
        ContractEventType.DELST: LifecycleState.DELISTED,
    }
    for event in lifecycle.events:
        if event.value is None:
            if event.applicability != EventApplicability.NOT_APPLICABLE:
                unknown = True
            continue
        comparison = _compare(event.value, at)
        if comparison is None:
            unknown = True
            continue
        if event.event_type in after and comparison < 0:
            states.add(after[event.event_type])
        if event.event_type == ContractEventType.FLD and comparison > 0:
            states.add(LifecycleState.NOT_YET_LISTED)
        if event.event_type == ContractEventType.PAY and comparison == 0:
            states.add(LifecycleState.PAYMENT_DUE)
    suspensions = [
        e.value
        for e in lifecycle.events
        if e.event_type == ContractEventType.SUSP
        and e.value is not None
        and type(e.value) is type(at)
        and e.value <= at
    ]
    resumes = [
        e.value
        for e in lifecycle.events
        if e.event_type == ContractEventType.RESUME
        and e.value is not None
        and type(e.value) is type(at)
        and e.value <= at
    ]
    if suspensions and (not resumes or max(suspensions) > max(resumes)):
        states.discard(LifecycleState.TRADING)
        states.add(LifecycleState.SUSPENDED)
    if unknown or not states:
        states.add(LifecycleState.UNKNOWN)
    return frozenset(states)


def get_next_lifecycle_event(lifecycle, at, *, include_at=False):
    at = temporal(at)
    if any(
        e.value is None
        and e.applicability != EventApplicability.NOT_APPLICABLE
        or e.value is not None
        and type(e.value) is not type(at)
        for e in lifecycle.events
    ):
        raise MissingLifecycleInput(
            "A definitive next event requires resolved values with matching temporal precision."
        )
    eligible = [
        e
        for e in lifecycle.events
        if e.value is not None
        and type(e.value) is type(at)
        and (e.value > at or include_at and e.value == at)
    ]
    if not eligible:
        return ()
    first = min(e.value for e in eligible)
    return tuple(e for e in eligible if e.value == first)


def time_to_event(lifecycle, event_type, at, *, occurrence_index=0):
    at = temporal(at)
    value = event_value(lifecycle, event_type, occurrence_index=occurrence_index)
    if not isinstance(at, UTCTimestamp) or not isinstance(value, UTCTimestamp):
        raise MissingLifecycleInput(
            "Elapsed duration requires two exact timestamps; use calendar_days_to_event for dates."
        )
    return value - at


def calendar_days_to_event(lifecycle, event_type, at, **kwargs):
    if type(at) is not date:
        raise TypeError("Calendar-day distance requires a date.")
    return (event_value(lifecycle, event_type, precision="date", **kwargs) - at).days


def business_days_to_event(lifecycle, event_type, at, calendar, **kwargs):
    from ..business_days import business_day_distance

    return business_day_distance(
        at, event_value(lifecycle, event_type, precision="date", **kwargs), calendar
    )


def trading_days_to_event(lifecycle, event_type, at, calendar, **kwargs):
    from ..trading_days import trading_day_distance

    return trading_day_distance(
        at, event_value(lifecycle, event_type, precision="date", **kwargs), calendar
    )


def trading_hours_to_event(lifecycle, event_type, at, calendar, **kwargs):
    """Exact eligible trading duration as timedelta; no implicit financial year fraction."""
    from ..sessions import trading_duration

    return trading_duration(
        calendar,
        at,
        event_value(lifecycle, event_type, precision="timestamp", **kwargs),
        as_of=lifecycle.as_of,
    )


def remaining_event_window(lifecycle, window_type, at):
    at = temporal(at)
    result = timedelta()
    for window in get_contract_event_window(lifecycle, window_type):
        if not isinstance(at, UTCTimestamp) or not isinstance(
            window.start, UTCTimestamp
        ):
            raise MissingLifecycleInput(
                "Remaining elapsed duration requires exact windows."
            )
    # Canonical union prevents overlapping windows being counted twice.
    for interval in get_contract_window_set(lifecycle, window_type).intervals:
        if interval.end > at:
            result += interval.end - max(interval.start, at)
    return result


def get_elapsed_lifecycle_duration(lifecycle, start_event, end_event):
    start = event_value(lifecycle, start_event, precision="timestamp")
    end = event_value(lifecycle, end_event, precision="timestamp")
    return end - start


def get_lifecycle_coverage(lifecycle):
    applicable = [
        e
        for e in lifecycle.events
        if e.applicability != EventApplicability.NOT_APPLICABLE
    ]
    return {
        "completeness": lifecycle.completeness,
        "defined": len(lifecycle.events),
        "applicable": len(applicable),
        "resolved": sum(e.value is not None for e in applicable),
        "projected": sum(
            e.status == EventResolutionStatus.PROJECTED for e in applicable
        ),
        "unresolved": tuple(
            (e.event_type, e.occurrence_index) for e in applicable if e.value is None
        ),
        "verification_status": lifecycle.verification_status,
    }


def validate_contract_lifecycle(lifecycle):
    from .types import content_hash

    if lifecycle.content_hash != content_hash(lifecycle):
        raise LifecycleError("Lifecycle integrity mismatch.")
    keys = [(e.event_type, e.occurrence_index) for e in lifecycle.events]
    if len(keys) != len(set(keys)):
        raise LifecycleError("Duplicate lifecycle event.")
    return True


def notice_risk(
    lifecycle, at, *, position_side, settlement_election=None, broker_deadline=None
):
    """Eligibility only; never predicts assignment or a broker's liquidation action."""
    side = PositionSide.from_wire(position_side)
    if lifecycle.settlement_method == SettlementMethod.CASH:
        return {"eligible": False, "position_side": side, "reason": "cash settlement"}
    if lifecycle.settlement_method in (
        SettlementMethod.UNKNOWN,
        SettlementMethod.OPTIONAL,
        SettlementMethod.MIXED,
    ):
        if settlement_election not in ("physical", "cash"):
            raise MissingLifecycleInput("Explicit settlement election required.")
        if settlement_election == "cash":
            return {"eligible": False, "position_side": side, "reason": "cash election"}
    windows = tuple(
        w
        for w in get_contract_event_window(lifecycle, LifecycleWindowType.NOTICE)
        if w.position_side is None or w.position_side == side
    )
    if not windows:
        raise MissingLifecycleInput(
            "An explicit notice eligibility window is required."
        )
    at = temporal(at)
    return {
        "eligible": any(w.contains(at) for w in windows),
        "position_side": side,
        "broker_deadline": None
        if broker_deadline is None
        else temporal(broker_deadline),
        "assignment_predicted": False,
    }

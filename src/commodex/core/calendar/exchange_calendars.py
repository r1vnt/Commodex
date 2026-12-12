"""Regulated-exchange/venue facade over product-specific schedule resolution.

Discovery catalogues contain no assumed trading hours. Queries describe scheduled
permissions; live halts, outages and actual trading belong to runtime market data.
"""

from datetime import date, timedelta

from . import sessions as engine
from .enums import CalendarStatus, VerificationStatus
from .exchanges.base import (
    ProductCalendarHandle,
    explain_calendar_resolution,
    resolve_product_calendar,
    trace_calendar_resolution,
)
from .exchanges.classifications import ActivityType, MarketSessionState, MarketType
from .exchanges.coverage import (
    get_exchange_coverage,
    get_product_coverage,
    state_or_discovery,
)
from .exchanges.registry import (
    MarketCalendarError,
    MissingMarketCalendarError,
    UnknownTradingPermissionError,
    require_reference,
    visible_operational_records,
)
from .exchanges.types import (
    ActivityWindow,
    SessionInterval,
    TradingPermissions,
    TradingSchedule,
    TradingSession,
    stamp,
)
from .intervals import date_range
from .timezones import get_timezone
from .types import IntervalSet, TimeInterval


def list_exchanges(*, registry=None):
    return tuple(
        item
        for item in state_or_discovery(registry).markets
        if item.market_type
        in {
            MarketType.FUTURES_EXCHANGE,
            MarketType.OPTIONS_EXCHANGE,
            MarketType.HISTORICAL_VENUE,
        }
    )


def get_exchange(exchange, *, registry=None):
    rows = [
        item
        for item in list_exchanges(registry=registry)
        if exchange in (item.market_id, item.exchange_id, item.name, *item.aliases)
        or item.exchange_id is not None
        and exchange == item.exchange_id.split(".")[-1]
    ]
    if len(rows) != 1:
        raise MissingMarketCalendarError("A unique exchange identity is required.")
    return rows[0]


def list_execution_venues(*, registry=None):
    return tuple(
        item
        for item in state_or_discovery(registry).markets
        if item.market_type
        in {MarketType.ELECTRONIC_VENUE, MarketType.OPEN_OUTCRY_VENUE}
    )


def get_execution_venue(venue, *, registry=None):
    rows = [
        item
        for item in list_execution_venues(registry=registry)
        if venue in (item.market_id, item.venue_id, item.name, *item.aliases)
    ]
    if len(rows) != 1:
        raise MissingMarketCalendarError(
            "A unique execution-venue identity is required."
        )
    return rows[0]


def list_exchange_products(exchange=None, *, registry):
    state = state_or_discovery(registry)
    if exchange is None:
        return state.products
    from .exchanges.base import resolve_identity

    identifier = resolve_identity(state, exchange, "exchange_id")
    return tuple(
        item
        for item in state.products
        if item.exchange_id == identifier or item.exchange_id.split(".")[-1] == exchange
    )


def list_product_groups(exchange=None, *, registry):
    return tuple(
        sorted(
            {
                item.product_group_id
                for item in list_exchange_products(exchange, registry=registry)
                if item.product_group_id is not None
            }
        )
    )


def get_product_calendar(
    product,
    *,
    registry=None,
    exchange=None,
    venue=None,
    as_of=None,
    strict=True,
    contract_id=None,
):
    return ProductCalendarHandle(
        state_or_discovery(registry),
        product,
        exchange,
        venue,
        stamp(as_of),
        strict,
        contract_id,
    )


def _assigned_calendar(
    target_type,
    target_id,
    *,
    registry,
    on_date,
    as_of=None,
    activity="trading",
    strict=True,
):
    from .exchanges.registry import select_record

    state = state_or_discovery(registry)
    rows = tuple(
        item
        for item in state.assignments
        if item.target_type == target_type
        and item.target_id == target_id
        and item.activity == activity
        and item.calendar_id is not None
    )
    selected = select_record(rows, on_date, as_of, strict=strict)
    require_reference(selected.metadata, on_date, as_of, strict)
    return state.calendars.get_calendar(
        selected.calendar_id,
        version=selected.metadata.calendar_version,
        on_date=on_date,
        as_of=as_of,
        include_unpublished=not strict,
    )


def get_exchange_calendar(exchange, **options):
    return _assigned_calendar("exchange", exchange, **options)


def get_venue_calendar(venue, **options):
    return _assigned_calendar("venue", venue, **options)


def _handle(calendar, as_of, strict):
    if not isinstance(calendar, ProductCalendarHandle):
        raise TypeError(
            "Exchange schedules require an explicitly resolved ProductCalendarHandle."
        )
    value = calendar._at(as_of)
    if strict is not None:
        if type(strict) is not bool:
            raise TypeError("strict must be a bool.")
        from dataclasses import replace

        value = replace(value, strict=strict)
    return value


def _source_provenance(resolved, day):
    cutoff, source = resolved.as_of, resolved.calendar
    notices = [
        item
        for item in source.overrides
        if item.trade_date == day and engine._visible(item.provenance, cutoff)
    ]
    notice = engine._select(notices, lambda item: engine._publication(item.provenance))
    if notice is not None and notice.provenance.status != CalendarStatus.WITHDRAWN:
        return notice.provenance
    schedules = [
        item
        for item in source.schedules
        if item.effective_from <= day
        and (item.effective_to is None or day < item.effective_to)
        and engine._visible(item.provenance, cutoff)
    ]
    schedule = engine._select(
        schedules,
        lambda item: (engine._publication(item.provenance), item.effective_from),
    )
    if schedule is None:
        raise MissingMarketCalendarError(
            "No published product schedule covers this trade date."
        )
    return schedule.provenance


def _visible_record(record, cutoff, strict, day):
    if record.status == CalendarStatus.WITHDRAWN:
        return False
    publication = record.provenance.published_at
    if cutoff is not None and publication is not None and publication > cutoff:
        return False
    if strict:
        if record.metadata is None:
            raise MissingMarketCalendarError(
                "Strict operational activities require versioned reference metadata."
            )
        require_reference(record.metadata, day, cutoff, True)
    return True


def get_trading_session(calendar, trade_date, *, as_of=None, strict=None):
    handle = _handle(calendar, as_of, strict)
    resolved = handle.resolve(trade_date)
    provenance = _source_provenance(resolved, trade_date)
    if handle.strict and (
        provenance.published_at is None
        or provenance.status not in {CalendarStatus.CONFIRMED, CalendarStatus.REVISED}
        or provenance.verification_status
        not in {
            VerificationStatus.INDEPENDENTLY_VERIFIED,
            VerificationStatus.OFFICIAL_REFERENCE_VERIFIED,
        }
    ):
        raise MissingMarketCalendarError(
            "Underlying session schedule is not confirmed and independently verified."
        )
    native = engine.get_session(resolved.calendar, trade_date, as_of=resolved.as_of)
    if native is None:
        return None
    product, source = resolved.product, resolved.calendar
    states = {"trading": "continuous_trading", "auction": "call_auction"}
    state_names = {value.value for value in MarketSessionState}
    intervals = tuple(
        SessionInterval(
            f"{product.product_id}:{trade_date}:{position}",
            item.start,
            item.end,
            item.segment
            if item.segment in state_names
            else states.get(item.state.value, item.state.value),
            resolved.permission_overrides.get(
                item.segment,
                TradingPermissions(
                    order_entry=item.order_entry_allowed,
                    order_cancellation=item.order_cancel_allowed,
                    trade_execution=item.execution_allowed,
                ),
            ),
            not bool(resolved.applied_overrides),
            bool(resolved.applied_overrides),
            native.provenance,
        )
        for position, item in enumerate(engine.get_session_intervals(native))
    )
    zone = get_timezone(source.timezone)

    def belongs(item):
        point = getattr(item, "timestamp", getattr(item, "start", None))
        label = item.trade_date
        assigned = (
            label == trade_date
            if label is not None
            else point.value.astimezone(zone).date() == trade_date
            or native.intervals[0].start <= point < native.intervals[-1].end
        )
        return (
            item.product_id in (None, product.product_id)
            and item.venue_id == product.venue_id
            and assigned
        )

    activities = tuple(
        item
        for item in visible_operational_records(
            handle.registry.activities, resolved.as_of, identity="activity_id"
        )
        if belongs(item)
        and _visible_record(item, resolved.as_of, handle.strict, trade_date)
    )
    events = tuple(
        item
        for item in visible_operational_records(
            handle.registry.events, resolved.as_of, identity="event_id"
        )
        if belongs(item)
        and _visible_record(item, resolved.as_of, handle.strict, trade_date)
    )
    settlement = tuple(
        ActivityWindow(
            f"{product.product_id}:settlement:{position}",
            ActivityType.SETTLEMENT_OBSERVATION,
            item.start,
            item.end,
            product.venue_id,
            product.product_id,
            native.status,
            native.provenance,
        )
        for position, item in enumerate(native.settlement_windows)
    )
    sources = [native.provenance]
    for item in (*activities, *events):
        if item.provenance not in sources:
            sources.append(item.provenance)
    status = (
        CalendarStatus.PROJECTED
        if any(
            item.status in {CalendarStatus.PROJECTED, CalendarStatus.PROVISIONAL}
            for item in (*activities, *events)
        )
        else native.status
    )
    return TradingSession(
        f"{product.product_id}:{trade_date}:{resolved.calendar_version}",
        native.calendar_id,
        product.exchange_id,
        product.venue_id,
        product.product_group_id,
        product.product_id,
        trade_date,
        source.timezone,
        "local",
        intervals,
        (*activities, *settlement),
        events,
        native.interruptions,
        resolved.applied_overrides,
        resolved.calendar_version,
        native.is_half_day or bool(resolved.applied_overrides),
        status,
        native.provenance.published_at,
        resolved.as_of,
        tuple(sources),
    )


def get_trading_schedule(
    calendar, start, end, *, as_of=None, strict=None, max_days=365250
):
    handle = _handle(calendar, as_of, strict)
    sessions, closed, projected = [], [], False
    for day in date_range(start, end, max_days=max_days):
        session = get_trading_session(handle, day)
        if session is None:
            closed.append(day)
            status = _source_provenance(handle.resolve(day), day).status
        else:
            sessions.append(session)
            status = session.status
        projected |= status in {CalendarStatus.PROJECTED, CalendarStatus.PROVISIONAL}
    return TradingSchedule(
        start,
        end,
        tuple(sessions),
        tuple(closed),
        handle.as_of,
        projected,
        ("Projected product schedule explicitly requested.",) if projected else (),
    )


def get_trading_intervals(
    calendar, start, end, *, as_of=None, permission="trade_execution", strict=None
):
    domain = None
    if type(start) is date and type(end) is date:
        sessions = get_trading_schedule(
            calendar, start, end, as_of=as_of, strict=strict
        ).sessions
    else:
        first, last = stamp(start), stamp(end)
        if first is None or last is None:
            raise TypeError(
                "Trading interval bounds must both be dates or absolute timestamps."
            )
        domain = TimeInterval(first, last)
        if domain.is_empty():
            return IntervalSet()
        handle = _handle(calendar, as_of, strict)
        resolved = handle.resolve(first.value.date())
        lo, hi = engine._label_bounds(
            resolved.calendar, first, last - timedelta(microseconds=1)
        )
        if hi - lo > 365250:
            raise ValueError("Trading interval query exceeds the date resource limit.")
        sessions = tuple(
            session
            for ordinal in range(lo, hi + 1)
            if (session := get_trading_session(handle, date.fromordinal(ordinal)))
            is not None
        )
    output = []
    for session in sessions:
        for item in session.intervals:
            window = item.to_time_interval()
            if domain is not None:
                if not window.overlaps(domain):
                    continue
                window = window.intersection(domain)
            if not hasattr(item.permissions, permission):
                raise ValueError("Unknown trading permission.")
            allowed = getattr(item.permissions, permission)
            if allowed is None:
                raise UnknownTradingPermissionError(
                    "Requested scheduled permission is unknown."
                )
            if allowed:
                output.append(window)
    return IntervalSet(output)


def get_trade_date(calendar, timestamp, *, as_of=None, strict=None, max_search_days=7):
    """Map to a designated session label independently of execution permission.

    Scheduled interruptions retain their surrounding session's trade date;
    permission queries separately report that execution is unavailable.
    """
    point, handle = stamp(timestamp), _handle(calendar, as_of, strict)
    if (
        point is None
        or type(max_search_days) is not int
        or not 1 <= max_search_days <= 366
    ):
        raise ValueError("Timestamp and a bounded trade-date search are required.")
    civil = point.value.date()
    # Use the actual declared overnight offsets instead of treating unrelated
    # days in an arbitrary search halo as missing required reference data.
    resolved = handle.resolve(civil)
    first, last = engine._label_bounds(resolved.calendar, point, point)
    if last - first > 2 * max_search_days:
        raise MissingMarketCalendarError(
            "Declared multi-day session exceeds the trade-date search bound."
        )
    matches, missing = [], []
    for ordinal in range(first, last + 1):
        day = date.fromordinal(ordinal)
        try:
            session = get_trading_session(handle, day)
        except MissingMarketCalendarError as error:
            missing.append(error)
            continue
        if session is not None:
            resolved = handle.resolve(day)
            native = engine.get_session(resolved.calendar, day, as_of=resolved.as_of)
            if native is not None and native.open_time <= point < native.close_time:
                matches.append(day)
    if len(matches) > 1:
        raise MarketCalendarError(
            "Timestamp maps to more than one designated trade date."
        )
    if matches:
        return matches[0]
    if missing:
        raise missing[0]
    return None


def get_trade_dates(calendar, start, end, **options):
    return tuple(
        item.trade_date
        for item in get_trading_schedule(calendar, start, end, **options).sessions
    )


def get_scheduled_permissions(calendar, timestamp, **options):
    day = get_trade_date(calendar, timestamp, **options)
    if day is None:
        return TradingPermissions(
            order_entry=False, order_cancellation=False, trade_execution=False
        )
    session = get_trading_session(
        calendar, day, as_of=options.get("as_of"), strict=options.get("strict")
    )
    point = stamp(timestamp)
    matches = [
        item.permissions for item in session.intervals if item.start <= point < item.end
    ]
    return (
        matches[0]
        if matches
        else TradingPermissions(
            order_entry=False, order_cancellation=False, trade_execution=False
        )
    )


def is_trading_scheduled(calendar, timestamp, **options):
    value = get_scheduled_permissions(calendar, timestamp, **options).trade_execution
    if value is None:
        raise UnknownTradingPermissionError(
            "Scheduled execution permission is unknown."
        )
    return value


def is_scheduled_open(calendar, timestamp, **options):
    return is_trading_scheduled(calendar, timestamp, **options)


def _next_boundary(
    calendar, timestamp, closing, *, as_of=None, strict=None, max_search_days=366
):
    if type(max_search_days) is not int or not 1 <= max_search_days <= 366:
        raise ValueError("Search must be bounded in 1..366 days.")
    point = stamp(timestamp)
    resolved = _handle(calendar, as_of, strict).resolve(point.value.date())
    _, upper_offset = engine._offsets(resolved.calendar)
    first = max(
        date.min.toordinal(), point.value.date().toordinal() - max(upper_offset, 0) - 1
    )
    last = min(date.max.toordinal(), point.value.date().toordinal() + max_search_days)
    candidates, failures = [], []
    for ordinal in range(first, last + 1):
        try:
            session = get_trading_session(
                calendar, date.fromordinal(ordinal), as_of=as_of, strict=strict
            )
        except MissingMarketCalendarError as error:
            failures.append((date.fromordinal(ordinal), error))
            continue
        if session is None:
            continue
        candidates.extend(
            (item.end if closing else item.start)
            for item in session.intervals
            if item.permissions.trade_execution is True
            and (item.end if closing else item.start) > point
        )
    if not candidates:
        if failures:
            raise failures[0][1]
        raise MissingMarketCalendarError(
            "No scheduled boundary within declared search bounds."
        )
    selected = min(candidates)
    local_date = selected.value.astimezone(
        get_timezone(resolved.calendar.timezone)
    ).date()
    required_start = point.value.astimezone(
        get_timezone(resolved.calendar.timezone)
    ).date()
    for day, error in failures:
        if required_start <= day <= local_date:
            raise error
    return selected


def next_scheduled_open(calendar, timestamp, **options):
    return _next_boundary(calendar, timestamp, False, **options)


def next_scheduled_close(calendar, timestamp, **options):
    return _next_boundary(calendar, timestamp, True, **options)


def get_clearing_windows(calendar, day, **options):
    session = get_trading_session(calendar, day, **options)
    return (
        ()
        if session is None
        else tuple(
            item
            for item in session.activity_windows
            if item.activity_type == ActivityType.CLEARING
        )
    )


def get_settlement_windows(calendar, day, **options):
    session = get_trading_session(calendar, day, **options)
    return (
        ()
        if session is None
        else tuple(
            item
            for item in session.activity_windows
            if item.activity_type == ActivityType.SETTLEMENT_OBSERVATION
        )
    )


def get_interruptions(calendar, day, **options):
    session = get_trading_session(calendar, day, **options)
    return () if session is None else session.interruptions


def get_special_sessions(calendar, start, end, **options):
    return tuple(
        item
        for item in get_trading_schedule(calendar, start, end, **options).sessions
        if item.is_special_session
    )


def get_schedule_as_of(calendar, start, end, as_of, **options):
    return get_trading_schedule(calendar, start, end, as_of=as_of, **options)


def explain_schedule(calendar, day, *, as_of=None):
    return calendar.resolve(day, as_of=as_of)


__all__ = (
    "explain_calendar_resolution",
    "explain_schedule",
    "get_clearing_windows",
    "get_exchange",
    "get_exchange_calendar",
    "get_exchange_coverage",
    "get_execution_venue",
    "get_interruptions",
    "get_product_calendar",
    "get_product_coverage",
    "get_schedule_as_of",
    "get_scheduled_permissions",
    "get_settlement_windows",
    "get_special_sessions",
    "get_trade_date",
    "get_trade_dates",
    "get_trading_intervals",
    "get_trading_schedule",
    "get_trading_session",
    "get_venue_calendar",
    "is_scheduled_open",
    "is_trading_scheduled",
    "list_exchange_products",
    "list_exchanges",
    "list_execution_venues",
    "list_product_groups",
    "next_scheduled_close",
    "next_scheduled_open",
    "resolve_product_calendar",
    "trace_calendar_resolution",
)

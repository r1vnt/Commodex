"""Universal validation functions for Commodex calendar types, rules, configs, and batches.

This module enforces a strict distinction between:
1. Syntactically or calendrically invalid inputs (e.g. ``2026-02-30`` or naive datetimes),
   which raise :class:`InvalidDateError` / :class:`NaiveDatetimeError`.
2. Valid Gregorian dates outside a calendar's hard ``[valid_from, valid_to]`` lifespan,
   which raise :class:`DateOutOfRangeError`.
3. Valid Gregorian dates (e.g. ``2045-01-01``) beyond the officially confirmed horizon
   or relying on provisional/unverified schedules, which raise
   :class:`CalendarCoverageError` / :class:`UnconfirmedCalendarError`.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
from collections.abc import Collection, Iterable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from commodex.core.calendar.constants import (
    DAYS_PER_WEEK,
    MAX_CALENDAR_OFFSET_DAYS,
    MAX_SUPPORTED_DATE,
    MAX_SUPPORTED_UTC_DATETIME,
    MAX_SUPPORTED_YEAR,
    MIN_SUPPORTED_DATE,
    MIN_SUPPORTED_UTC_DATETIME,
    MIN_SUPPORTED_YEAR,
    RESERVED_SYSTEM_CALENDAR_IDS,
    SUPPORTED_REFERENCE_DATA_SCHEMA_VERSIONS,
    UTC_ALIASES,
    UTC_ZONEINFO,
)
from commodex.core.calendar.enums import (
    CalculationPolicy,
    CalendarStatus,
    MissingDataPolicy,
    OffsetType,
    OverrideType,
    SessionState,
    TenorType,
    VerificationStatus,
)
from commodex.core.calendar.exceptions import (
    BatchInputError,
    CalendarCoverageError,
    CalendarVersionMismatchError,
    CircularDateRuleError,
    ConfigurationSchemaError,
    ConflictingOverrideError,
    DateOutOfRangeError,
    DateOverflowError,
    DuplicateCalendarError,
    HolidayCollisionError,
    InvalidCalendarError,
    InvalidConfigurationError,
    InvalidDateError,
    InvalidDateRangeError,
    InvalidDateRuleError,
    InvalidDurationError,
    InvalidHolidayRuleError,
    InvalidIntervalError,
    InvalidOffsetError,
    InvalidSchemaVersionError,
    InvalidSessionError,
    InvalidSessionIntervalError,
    InvalidTenorError,
    InvalidTradeDateError,
    MissingReferenceDataError,
    NaiveDatetimeError,
    NoBusinessDayError,
    ReferenceDataIntegrityError,
    SessionOverlapError,
    TimezoneVersionMismatchError,
    UnconfirmedCalendarError,
    UnknownTimezoneError,
)
from commodex.core.calendar.protocols import CalendarProtocol
from commodex.core.calendar.types import (
    BusinessDayOffset,
    CalendarDayOffset,
    CalendarDefinition,
    CalendarOverride,
    CalendarSnapshot,
    CalendarVersion,
    ContractTenor,
    DateRange,
    Holiday,
    HolidayRule,
    SessionInterval,
    SessionTemplate,
    TimeInterval,
    TradingSession,
    UTCTimestamp,
    WeekMask,
    YearMonth,
    YearQuarter,
    YearSeason,
)

# ---------------------------------------------------------------------------
# 1. Dates, Datetimes, Timezones, and Weekmasks
# ---------------------------------------------------------------------------


def _check_calendar_horizon(
    d: date,
    calendar: CalendarDefinition | CalendarSnapshot | CalendarProtocol,
    *,
    confirmed_range: DateRange | None,
    policy: CalculationPolicy,
    require_confirmed: bool,
) -> None:
    defn: CalendarDefinition | None = None
    if isinstance(calendar, CalendarDefinition):
        defn = calendar
    elif isinstance(calendar, CalendarSnapshot):
        defn = calendar.definition

    cal_id = getattr(calendar, "calendar_id", None)
    cal_ver = getattr(calendar, "version", None)

    if defn is not None:
        if defn.provenance.status == CalendarStatus.WITHDRAWN:
            raise InvalidCalendarError(
                f"Calendar {defn.calendar_id!r} version {defn.version!r} has been withdrawn.",
                calendar_id=defn.calendar_id,
                requested_date=d,
                version=defn.version,
            )
        if d < defn.valid_from or (defn.valid_to is not None and d > defn.valid_to):
            raise DateOutOfRangeError(
                f"Date {d.isoformat()} lies outside calendar {defn.calendar_id!r} validity "
                f"[{defn.valid_from.isoformat()}, {defn.valid_to.isoformat() if defn.valid_to else 'open'}].",
                calendar_id=defn.calendar_id,
                requested_date=d,
                version=defn.version,
            )
        if require_confirmed and policy == CalculationPolicy.STRICT:
            if defn.provenance.status in (
                CalendarStatus.PROJECTED,
                CalendarStatus.PROVISIONAL,
            ):
                raise UnconfirmedCalendarError(
                    f"Calendar {defn.calendar_id!r} has status={defn.provenance.status.to_wire()!r}, "
                    "which is disallowed under CalculationPolicy.STRICT when require_confirmed=True.",
                    calendar_id=defn.calendar_id,
                    requested_date=d,
                    version=defn.version,
                )
            if defn.provenance.verification_status == VerificationStatus.UNVERIFIED:
                raise UnconfirmedCalendarError(
                    f"Calendar {defn.calendar_id!r} is unverified under CalculationPolicy.STRICT.",
                    calendar_id=defn.calendar_id,
                    requested_date=d,
                    version=defn.version,
                )
    elif isinstance(calendar, CalendarProtocol) and not calendar.supports_date(d):
        raise DateOutOfRangeError(
            f"Date {d.isoformat()} is not supported by calendar {cal_id!r}.",
            calendar_id=cal_id,
            requested_date=d,
            version=cal_ver,
        )

    if confirmed_range is not None:
        if not isinstance(confirmed_range, DateRange):
            raise InvalidDateRangeError("confirmed_range must be a DateRange.")
        if not confirmed_range.contains(d):
            raise CalendarCoverageError(
                f"Gregorian date {d.isoformat()} is valid, but lies outside confirmed calendar coverage "
                f"[{confirmed_range.start.isoformat()}, {confirmed_range.end.isoformat()}).",
                calendar_id=cal_id,
                requested_date=d,
                version=cal_ver,
                details={
                    "confirmed_start": confirmed_range.start.isoformat(),
                    "confirmed_end": confirmed_range.end.isoformat(),
                },
            )


def validate_date(
    value: Any,
    *,
    allow_iso: bool = False,
    min_date: date = MIN_SUPPORTED_DATE,
    max_date: date = MAX_SUPPORTED_DATE,
    calendar: CalendarDefinition | CalendarSnapshot | CalendarProtocol | None = None,
    confirmed_range: DateRange | None = None,
    policy: CalculationPolicy | str = CalculationPolicy.STRICT,
    require_confirmed: bool = False,
) -> date:
    """Validate Gregorian dates against explicit data-validation bounds/coverage.

    The legacy default lower data bound is 1583-01-01, not a calendar-system
    cutover. calendar_days.validate_civil_date separately accepts Python's full
    proleptic Gregorian range 0001-01-01..9999-12-31. Source coverage, publication
    status and confirmed horizons must still be supplied/checked independently.
    """
    resolved_policy = CalculationPolicy.from_wire(policy)
    if type(value) is date:
        d = value
    elif (
        callable(getattr(value, "to_date", None))
        and type(getattr(value, "value", None)) is date
    ):
        d = value.to_date()
    elif allow_iso and isinstance(value, str):
        cleaned = value.strip()
        try:
            d = date.fromisoformat(cleaned)
        except ValueError as exc:
            raise InvalidDateError(
                f"Invalid ISO-8601 Gregorian date {value!r}: {exc}",
                requested_date=value,
                cause=exc,
            ) from exc
    else:
        raise InvalidDateError(
            f"Expected exact datetime.date (not {type(value).__name__}); "
            "pass allow_iso=True to parse ISO date strings.",
            requested_date=value,
        )

    if d < min_date or d > max_date:
        raise DateOutOfRangeError(
            f"Date {d.isoformat()} lies outside supported Gregorian bounds "
            f"[{min_date.isoformat()}, {max_date.isoformat()}].",
            requested_date=d,
        )

    if calendar is not None or confirmed_range is not None:
        if calendar is not None and not isinstance(
            calendar, (CalendarDefinition, CalendarSnapshot, CalendarProtocol)
        ):
            raise InvalidCalendarError(
                f"Unsupported calendar object {type(calendar).__name__}."
            )
        if calendar is not None:
            _check_calendar_horizon(
                d,
                calendar,
                confirmed_range=confirmed_range,
                policy=resolved_policy,
                require_confirmed=require_confirmed,
            )
        elif confirmed_range is not None:
            if not isinstance(confirmed_range, DateRange):
                raise InvalidDateRangeError("confirmed_range must be a DateRange.")
            if not confirmed_range.contains(d):
                raise CalendarCoverageError(
                    f"Gregorian date {d.isoformat()} lies outside confirmed coverage "
                    f"[{confirmed_range.start.isoformat()}, {confirmed_range.end.isoformat()}).",
                    requested_date=d,
                )
    return d


def validate_datetime(
    value: Any,
    *,
    require_aware: bool = True,
    allow_iso: bool = False,
    min_utc: datetime = MIN_SUPPORTED_UTC_DATETIME,
    max_utc: datetime = MAX_SUPPORTED_UTC_DATETIME,
) -> datetime:
    """Validate a ``datetime`` (or :class:`UTCTimestamp`) for timezone awareness and horizon bounds."""
    if isinstance(value, UTCTimestamp):
        dt = value.value
    elif type(value) is datetime:
        dt = value
    elif allow_iso and isinstance(value, str):
        cleaned = value.strip()
        if cleaned.endswith("Z"):
            cleaned = cleaned[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(cleaned)
        except ValueError as exc:
            raise InvalidDateError(
                f"Invalid ISO-8601 datetime {value!r}: {exc}",
                requested_date=value,
                cause=exc,
            ) from exc
    else:
        raise InvalidDateError(
            f"Expected exact datetime.datetime, got {type(value).__name__}.",
            requested_date=value,
        )

    is_aware = dt.tzinfo is not None and dt.utcoffset() is not None
    if require_aware and not is_aware:
        raise NaiveDatetimeError(
            "Timezone-aware datetime required; naive datetime has ambiguous wall-clock semantics.",
            requested_date=dt,
        )
    if not require_aware and is_aware:
        raise InvalidDateError(
            "Expected timezone-naive wall-clock datetime, got timezone-aware datetime.",
            requested_date=dt,
        )
    if is_aware:
        as_utc = dt.astimezone(UTC)
        if as_utc < min_utc or as_utc > max_utc:
            raise DateOutOfRangeError(
                f"Timestamp {as_utc.isoformat()} lies outside supported UTC bounds.",
                requested_date=dt,
            )
    else:
        if dt.year < MIN_SUPPORTED_YEAR or dt.year > MAX_SUPPORTED_YEAR:
            raise DateOutOfRangeError(
                f"Naive datetime {dt.isoformat()} lies outside supported year bounds.",
                requested_date=dt,
            )
    return dt


def _installed_tzdata_version() -> str | None:
    import importlib.metadata

    try:
        return importlib.metadata.version("tzdata")
    except importlib.metadata.PackageNotFoundError:
        return None


def validate_timezone(
    tz_name: Any,
    *,
    required_tzdata_version: str | None = None,
) -> ZoneInfo:
    """Validate an IANA timezone name (or ``ZoneInfo``) and optional ``tzdata`` version."""
    if isinstance(tz_name, ZoneInfo):
        zone = tz_name
    elif isinstance(tz_name, str):
        cleaned = tz_name.strip()
        if not cleaned:
            raise UnknownTimezoneError(
                "Timezone identifier must be non-empty.", details={"timezone": tz_name}
            )
        if cleaned.upper() in UTC_ALIASES:
            zone = UTC_ZONEINFO
        else:
            try:
                zone = ZoneInfo(cleaned)
            except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
                raise UnknownTimezoneError(
                    f"Unknown or unavailable IANA timezone {tz_name!r}.",
                    cause=exc,
                    details={"timezone": tz_name},
                ) from exc
    else:
        raise UnknownTimezoneError(
            f"Timezone must be an IANA string or ZoneInfo, got {type(tz_name).__name__}.",
            details={"timezone": repr(tz_name)},
        )

    if required_tzdata_version is not None:
        actual = _installed_tzdata_version()
        if actual != required_tzdata_version:
            raise TimezoneVersionMismatchError(
                f"IANA tzdata version mismatch: required {required_tzdata_version!r}, installed {actual!r}.",
                version=actual,
                details={
                    "required_tzdata_version": required_tzdata_version,
                    "installed_tzdata_version": actual,
                },
            )
    return zone


def validate_weekmask(
    value: Any,
    *,
    require_at_least_one_business_day: bool = True,
) -> WeekMask:
    """Validate a 7-day :class:`WeekMask` specification."""
    try:
        mask = WeekMask.from_spec(value)
    except (TypeError, ValueError) as exc:
        raise InvalidCalendarError(
            f"Invalid weekmask {value!r}: {exc}", cause=exc
        ) from exc
    if len(mask.days) != DAYS_PER_WEEK:
        raise InvalidCalendarError("WeekMask must contain exactly 7 days.")
    if require_at_least_one_business_day and not mask.working_weekdays:
        raise NoBusinessDayError(
            "WeekMask '0000000' declares zero working weekdays; no business day can exist.",
            details={"weekmask": mask.to_bitstring()},
        )
    return mask


# ---------------------------------------------------------------------------
# 2. Date Ranges, Time Intervals, and Durations
# ---------------------------------------------------------------------------


def validate_date_range(
    value: DateRange | tuple[date, date] | None = None,
    *,
    start: date | None = None,
    end: date | None = None,
    allow_empty: bool = True,
    calendar: CalendarDefinition | CalendarSnapshot | CalendarProtocol | None = None,
    confirmed_range: DateRange | None = None,
    policy: CalculationPolicy | str = CalculationPolicy.STRICT,
    require_confirmed: bool = False,
) -> DateRange:
    """Validate a half-open :class:`DateRange` ``[start, end)`` and optional calendar coverage."""
    resolved_policy = CalculationPolicy.from_wire(policy)
    if isinstance(value, DateRange):
        if start is not None or end is not None:
            raise InvalidDateRangeError(
                "Pass either a DateRange or (start=, end=), not both."
            )
        dr = value
    elif isinstance(value, tuple) and len(value) == 2:
        s_d = validate_date(value[0])
        e_d = validate_date(value[1])
        dr = DateRange(s_d, e_d)
    elif value is None and start is not None and end is not None:
        s_d = validate_date(start)
        e_d = validate_date(end)
        dr = DateRange(s_d, e_d)
    else:
        raise InvalidDateRangeError(
            "Supply a DateRange instance, a (start, end) 2-tuple, or start=... and end=...",
            requested_date=value,
        )

    validate_date(dr.start)
    validate_date(dr.end)
    if not allow_empty and dr.is_empty():
        raise InvalidDateRangeError(
            f"Empty DateRange [{dr.start.isoformat()}, {dr.end.isoformat()}) is disallowed when allow_empty=False.",
            requested_date=(dr.start, dr.end),
        )

    if not dr.is_empty() and (calendar is not None or confirmed_range is not None):
        last_included = dr.end - timedelta(days=1)
        validate_date(
            dr.start,
            calendar=calendar,
            confirmed_range=confirmed_range,
            policy=resolved_policy,
            require_confirmed=require_confirmed,
        )
        validate_date(
            last_included,
            calendar=calendar,
            confirmed_range=confirmed_range,
            policy=resolved_policy,
            require_confirmed=require_confirmed,
        )
    return dr


def validate_interval(
    value: TimeInterval | tuple[Any, Any] | None = None,
    *,
    start: Any = None,
    end: Any = None,
    allow_empty: bool = True,
) -> TimeInterval:
    """Validate a half-open :class:`TimeInterval` ``[start, end)``."""
    if isinstance(value, TimeInterval):
        if start is not None or end is not None:
            raise InvalidIntervalError(
                "Pass either a TimeInterval or (start=, end=), not both."
            )
        iv = value
    elif isinstance(value, tuple) and len(value) == 2:
        s_dt = validate_datetime(value[0], require_aware=True)
        e_dt = validate_datetime(value[1], require_aware=True)
        iv = TimeInterval(s_dt, e_dt)
    elif value is None and start is not None and end is not None:
        s_dt = validate_datetime(start, require_aware=True)
        e_dt = validate_datetime(end, require_aware=True)
        iv = TimeInterval(s_dt, e_dt)
    else:
        raise InvalidIntervalError(
            "Supply a TimeInterval instance, a (start, end) 2-tuple, or start=... and end=...",
            requested_date=value,
        )

    validate_datetime(iv.start, require_aware=True)
    validate_datetime(iv.end, require_aware=True)
    if not allow_empty and iv.is_empty():
        raise InvalidIntervalError(
            f"Empty TimeInterval [{iv.start.isoformat()}, {iv.end.isoformat()}) is disallowed when allow_empty=False.",
            requested_date=(iv.start, iv.end),
        )
    return iv


def validate_duration(
    value: Any,
    *,
    allow_zero: bool = True,
    allow_negative: bool = False,
    max_duration: timedelta | None = None,
) -> timedelta:
    """Validate an elapsed ``timedelta`` duration."""
    if not isinstance(value, timedelta):
        raise InvalidDurationError(
            f"Expected datetime.timedelta, got {type(value).__name__}."
        )
    total_s = value.total_seconds()
    if not math.isfinite(total_s):
        raise InvalidDurationError("Duration must be finite.")
    if not allow_negative and value < timedelta(0):
        raise InvalidDurationError(f"Negative duration {value} is disallowed.")
    if not allow_zero and value == timedelta(0):
        raise InvalidDurationError("Zero duration is disallowed when allow_zero=False.")
    if max_duration is not None and abs(value) > max_duration:
        raise InvalidDurationError(
            f"Duration {value} exceeds max_duration {max_duration}."
        )
    return value


# ---------------------------------------------------------------------------
# 3. Sessions, Holidays, Offsets, and Tenors
# ---------------------------------------------------------------------------


_MAX_SESSION_TEMPLATE_HOURS = 48.0


def validate_session(session: Any) -> TradingSession:
    """Validate a :class:`TradingSession`, its segment ordering, breaks, and state transitions."""
    if not isinstance(session, TradingSession):
        raise InvalidSessionError(
            f"Expected TradingSession, got {type(session).__name__}."
        )
    validate_date(session.trade_date.value)
    if (
        session.trade_date.calendar_id
        and session.trade_date.calendar_id != session.exchange_id
    ):
        raise InvalidTradeDateError(
            f"TradeDate calendar_id {session.trade_date.calendar_id!r} disagrees with session exchange_id {session.exchange_id!r}.",
            calendar_id=session.exchange_id,
            requested_date=session.trade_date.value,
        )

    seen_trading = False
    for idx, seg in enumerate(session.intervals):
        if not isinstance(seg, SessionInterval):
            raise InvalidSessionIntervalError(
                "Session segment must be a SessionInterval."
            )
        validate_datetime(seg.start, require_aware=True)
        validate_datetime(seg.end, require_aware=True)
        if seg.state == SessionState.CLOSED:
            raise InvalidSessionError(
                "Active TradingSession segments cannot carry SessionState.CLOSED.",
                calendar_id=session.exchange_id,
                requested_date=session.trade_date.value,
                details={"segment_index": idx},
            )
        if seg.state == SessionState.BREAK and (
            idx == 0 or idx == len(session.intervals) - 1
        ):
            raise InvalidSessionError(
                "SessionState.BREAK cannot be the opening or closing segment of a TradingSession.",
                calendar_id=session.exchange_id,
                requested_date=session.trade_date.value,
            )
        if seg.state in (SessionState.TRADING, SessionState.AUCTION):
            seen_trading = True

    if not seen_trading:
        raise InvalidSessionError(
            "TradingSession must contain at least one TRADING or AUCTION segment.",
            calendar_id=session.exchange_id,
            requested_date=session.trade_date.value,
        )

    for prev, curr in zip(session.intervals, session.intervals[1:]):
        if prev.end > curr.start:
            raise SessionOverlapError(
                "Overlapping segments in TradingSession.",
                calendar_id=session.exchange_id,
                requested_date=session.trade_date.value,
            )

    if session.settlement_window is not None:
        span = TimeInterval(session.open_time, session.close_time)
        if not span.contains(session.settlement_window):
            raise InvalidSessionError(
                "TradingSession.settlement_window must lie within [open_time, close_time).",
                calendar_id=session.exchange_id,
                requested_date=session.trade_date.value,
            )
    return session


def validate_session_template(
    template: Any,
    *,
    timezone_name: str | None = None,
) -> SessionTemplate:
    """Validate a reusable :class:`SessionTemplate`."""
    if not isinstance(template, SessionTemplate):
        raise InvalidSessionError(
            f"Expected SessionTemplate, got {type(template).__name__}."
        )
    validate_weekmask(
        template.applicable_weekdays, require_at_least_one_business_day=True
    )
    if template.state == SessionState.CLOSED:
        raise InvalidSessionError(
            f"SessionTemplate {template.name!r} cannot have state=CLOSED."
        )
    anchor = date(2026, 1, 15)
    start_dt = datetime.combine(
        anchor + timedelta(days=template.open_day_offset), template.open_local
    )
    end_dt = datetime.combine(
        anchor + timedelta(days=template.close_day_offset), template.close_local
    )
    wall_hours = (end_dt - start_dt).total_seconds() / 3600.0
    if wall_hours <= 0 or wall_hours > _MAX_SESSION_TEMPLATE_HOURS:
        raise InvalidSessionError(
            f"SessionTemplate {template.name!r} wall-clock span ({wall_hours:.2f}h) must be in (0, {_MAX_SESSION_TEMPLATE_HOURS}].",
        )
    if timezone_name is not None:
        validate_timezone(timezone_name)
    return template


def validate_holiday(holiday: Any) -> Holiday:
    """Validate a materialized :class:`Holiday` record."""
    if not isinstance(holiday, Holiday):
        raise InvalidHolidayRuleError(
            f"Expected Holiday, got {type(holiday).__name__}."
        )
    validate_date(holiday.date)
    if holiday.observed_for is not None:
        validate_date(holiday.observed_for)
    if holiday.early_close is not None and not holiday.is_half_day:
        raise InvalidHolidayRuleError(
            f"Holiday {holiday.name!r} on {holiday.date.isoformat()} sets early_close without is_half_day=True.",
            requested_date=holiday.date,
            calculation_rule=holiday.name,
        )
    return holiday


_MAX_DAYS_PER_GREGORIAN_MONTH = {
    1: 31,
    2: 29,
    3: 31,
    4: 30,
    5: 31,
    6: 30,
    7: 31,
    8: 31,
    9: 30,
    10: 31,
    11: 30,
    12: 31,
}


def validate_holiday_rule(rule: Any) -> HolidayRule:
    """Validate a recurring :class:`HolidayRule`, rejecting impossible calendar day combinations."""
    if not isinstance(rule, HolidayRule):
        raise InvalidHolidayRuleError(
            f"Expected HolidayRule, got {type(rule).__name__}."
        )
    if rule.month is not None and rule.day is not None:
        max_d = _MAX_DAYS_PER_GREGORIAN_MONTH[rule.month]
        if rule.day > max_d:
            raise InvalidHolidayRuleError(
                f"Impossible fixed calendar date month={rule.month}, day={rule.day} in HolidayRule {rule.name!r}.",
                calculation_rule=rule.name,
            )
    if rule.easter_offset_days is not None and abs(rule.easter_offset_days) > 365:
        raise InvalidHolidayRuleError(
            f"Easter offset {rule.easter_offset_days} out of valid liturgical range [-365, 365].",
            calculation_rule=rule.name,
        )
    if rule.start_year is not None and (
        rule.start_year < MIN_SUPPORTED_YEAR or rule.start_year > MAX_SUPPORTED_YEAR
    ):
        raise InvalidHolidayRuleError(
            f"start_year {rule.start_year} out of supported range.",
            calculation_rule=rule.name,
        )
    if rule.end_year is not None and (
        rule.end_year < MIN_SUPPORTED_YEAR or rule.end_year > MAX_SUPPORTED_YEAR
    ):
        raise InvalidHolidayRuleError(
            f"end_year {rule.end_year} out of supported range.",
            calculation_rule=rule.name,
        )
    if rule.early_close is not None and not rule.is_half_day:
        raise InvalidHolidayRuleError(
            f"HolidayRule {rule.name!r} specifies early_close without is_half_day=True.",
            calculation_rule=rule.name,
        )
    # Dry-run resolution on a leap year (2024) or rule's start_year to catch impossible 5th-weekday specs
    probe_year = rule.start_year if rule.start_year is not None else 2024
    try:
        rule.resolve_year(probe_year)
    except ValueError as exc:
        raise InvalidHolidayRuleError(
            f"HolidayRule {rule.name!r} failed resolution for year {probe_year}: {exc}",
            calculation_rule=rule.name,
            cause=exc,
        ) from exc
    return rule


def validate_offset(
    offset: Any,
    *,
    offset_type: OffsetType | str | None = None,
    max_abs_days: int = MAX_CALENDAR_OFFSET_DAYS,
) -> CalendarDayOffset | BusinessDayOffset | tuple[int, OffsetType]:
    """Validate a typed offset object or ``(int, OffsetType)`` displacement."""
    if isinstance(offset, (CalendarDayOffset, BusinessDayOffset)):
        if offset_type is not None:
            ot = OffsetType.from_wire(offset_type)
            expected_cls = (
                CalendarDayOffset
                if ot == OffsetType.CALENDAR_DAYS
                else BusinessDayOffset
            )
            if ot in (
                OffsetType.CALENDAR_DAYS,
                OffsetType.BUSINESS_DAYS,
            ) and not isinstance(offset, expected_cls):
                raise InvalidOffsetError(
                    f"Offset {offset!r} disagrees with offset_type={ot.to_wire()!r}."
                )
        if abs(offset.days) > max_abs_days:
            raise DateOverflowError(
                f"Offset magnitude {abs(offset.days)} exceeds max_abs_days={max_abs_days}.",
                details={"days": offset.days, "max_abs_days": max_abs_days},
            )
        return offset

    if isinstance(offset, bool) or not isinstance(offset, int):
        raise InvalidOffsetError(
            f"Offset must be CalendarDayOffset, BusinessDayOffset, or int, got {type(offset).__name__}."
        )
    ot_resolved = (
        OffsetType.from_wire(offset_type)
        if offset_type is not None
        else OffsetType.CALENDAR_DAYS
    )
    if abs(offset) > max_abs_days:
        raise DateOverflowError(
            f"Offset magnitude {abs(offset)} exceeds max_abs_days={max_abs_days}.",
            details={"days": offset, "max_abs_days": max_abs_days},
        )
    return (offset, ot_resolved)


def validate_tenor(tenor: Any) -> ContractTenor:
    """Validate a :class:`ContractTenor` (or period object) and its period/granularity alignment."""
    if isinstance(tenor, YearMonth):
        return ContractTenor.from_year_month(tenor)
    if isinstance(tenor, YearQuarter):
        return ContractTenor.from_year_quarter(tenor)
    if isinstance(tenor, YearSeason):
        return ContractTenor.from_year_season(tenor)
    if not isinstance(tenor, ContractTenor):
        raise InvalidTenorError(
            f"Expected ContractTenor, YearMonth, YearQuarter, or YearSeason, got {type(tenor).__name__}."
        )

    period = tenor.period
    tt = tenor.tenor_type
    if isinstance(period, YearMonth) and tt != TenorType.MONTHLY:
        raise InvalidTenorError(
            f"YearMonth period requires TenorType.MONTHLY, got {tt.to_wire()!r}."
        )
    if isinstance(period, YearQuarter) and tt != TenorType.QUARTERLY:
        raise InvalidTenorError(
            f"YearQuarter period requires TenorType.QUARTERLY, got {tt.to_wire()!r}."
        )
    if isinstance(period, YearSeason) and tt not in (
        TenorType.SEASONAL,
        TenorType.ANNUAL,
    ):
        raise InvalidTenorError(
            f"YearSeason period requires SEASONAL or ANNUAL TenorType, got {tt.to_wire()!r}."
        )
    if type(period) is date and tt != TenorType.DAILY:
        raise InvalidTenorError(
            f"Single date period requires TenorType.DAILY, got {tt.to_wire()!r}."
        )
    if isinstance(period, DateRange):
        validate_date_range(period, allow_empty=False)
    else:
        validate_date_range(tenor.to_date_range(), allow_empty=False)
    return tenor


# ---------------------------------------------------------------------------
# 4. Calendar Definitions, Versions, Overrides, and Rule Graphs
# ---------------------------------------------------------------------------


def validate_override(
    override: Any,
    *,
    existing_overrides: Iterable[CalendarOverride] = (),
) -> CalendarOverride:
    """Validate a :class:`CalendarOverride` and detect contradictory amendments."""
    if not isinstance(override, CalendarOverride):
        raise ConflictingOverrideError(
            f"Expected CalendarOverride, got {type(override).__name__}."
        )
    validate_date(override.effective_date)
    if override.override_type == OverrideType.EARLY_CLOSE and (
        override.holiday_override is None
        or override.holiday_override.early_close is None
    ):
        raise InvalidCalendarError(
            f"CalendarOverride on {override.effective_date.isoformat()} with EARLY_CLOSE requires holiday_override.early_close.",
            requested_date=override.effective_date,
        )
    if override.override_type == OverrideType.LATE_OPEN and (
        override.holiday_override is None or override.holiday_override.late_open is None
    ):
        raise InvalidCalendarError(
            f"CalendarOverride on {override.effective_date.isoformat()} with LATE_OPEN requires holiday_override.late_open.",
            requested_date=override.effective_date,
        )

    for prev in existing_overrides:
        if prev.effective_date != override.effective_date:
            continue
        same_revision = (prev.amendment_version == override.amendment_version) and (
            prev.published_at == override.published_at
        )
        contradictory = {prev.override_type, override.override_type} in (
            {OverrideType.CLOSURE, OverrideType.REOPENING},
            {OverrideType.CLOSURE, OverrideType.EARLY_CLOSE},
            {OverrideType.CLOSURE, OverrideType.LATE_OPEN},
        )
        if same_revision and contradictory:
            raise ConflictingOverrideError(
                f"Contradictory overrides ({prev.override_type.to_wire()} vs {override.override_type.to_wire()}) "
                f"for {override.effective_date.isoformat()} at the same revision/publication timestamp.",
                requested_date=override.effective_date,
                version=override.amendment_version,
            )
    return override


def validate_calendar_version(
    version: CalendarVersion | str,
    *,
    valid_from: date | None = None,
    valid_to: date | None = None,
    published_at: UTCTimestamp | datetime | None = None,
    recorded_at: UTCTimestamp | datetime | None = None,
    expected_version: CalendarVersion | str | None = None,
    calendar_id: str | None = None,
) -> CalendarVersion | str:
    """Validate a :class:`CalendarVersion` (or version_id string) and its temporal invariants."""
    if isinstance(version, CalendarVersion):
        validate_date(version.effective_from)
        if version.effective_to is not None:
            validate_date(version.effective_to)
        if version.published_at is not None:
            validate_datetime(version.published_at, require_aware=True)
        validate_datetime(version.recorded_at, require_aware=True)
        if version.superseded_at is not None:
            validate_datetime(version.superseded_at, require_aware=True)
        ver_id = version.version_id
        cal_ref = calendar_id or version.calendar_id
    elif isinstance(version, str) and version.strip():
        ver_id = version.strip()
        cal_ref = calendar_id
    else:
        raise InvalidCalendarError(
            f"Invalid calendar version {version!r}.", calendar_id=calendar_id
        )

    if valid_from is not None:
        vf = validate_date(valid_from)
        if valid_to is not None:
            vt = validate_date(valid_to)
            if vf > vt:
                raise InvalidCalendarError(
                    f"Version {ver_id!r} valid_from ({vf.isoformat()}) exceeds valid_to ({vt.isoformat()}).",
                    calendar_id=cal_ref,
                    version=ver_id,
                )
    elif valid_to is not None:
        validate_date(valid_to)

    if published_at is not None:
        validate_datetime(published_at, require_aware=True)
    if recorded_at is not None:
        validate_datetime(recorded_at, require_aware=True)

    if expected_version is not None:
        exp_id = (
            expected_version.version_id
            if isinstance(expected_version, CalendarVersion)
            else str(expected_version).strip()
        )
        if ver_id != exp_id:
            raise CalendarVersionMismatchError(
                f"Calendar version mismatch: expected {exp_id!r}, got {ver_id!r}.",
                calendar_id=cal_ref,
                version=ver_id,
                details={"expected_version": exp_id, "actual_version": ver_id},
            )
    return version if isinstance(version, CalendarVersion) else ver_id


def validate_calendar_definition(
    definition: Any,
    *,
    existing_ids: Collection[str] = (),
    allow_reserved_id: bool = False,
    check_holiday_collisions_year: int | None = None,
) -> CalendarDefinition:
    """Validate all invariants of a :class:`CalendarDefinition`."""
    if not isinstance(definition, CalendarDefinition):
        raise InvalidCalendarError(
            f"Expected CalendarDefinition, got {type(definition).__name__}."
        )

    cid = definition.calendar_id
    if not allow_reserved_id and cid in RESERVED_SYSTEM_CALENDAR_IDS:
        raise InvalidCalendarError(
            f"Calendar ID {cid!r} is a reserved Commodex system calendar identifier.",
            calendar_id=cid,
            version=definition.version,
        )
    if cid in existing_ids:
        raise DuplicateCalendarError(
            f"Calendar ID {cid!r} is already registered.",
            calendar_id=cid,
            version=definition.version,
        )

    validate_timezone(definition.timezone)
    validate_weekmask(definition.weekmask, require_at_least_one_business_day=True)
    validate_calendar_version(
        definition.version,
        valid_from=definition.valid_from,
        valid_to=definition.valid_to,
        published_at=definition.provenance.published_at,
        calendar_id=cid,
    )

    seen_rule_names: set[str] = set()
    for rule in definition.holiday_rules:
        validate_holiday_rule(rule)
        if rule.name in seen_rule_names:
            raise InvalidHolidayRuleError(
                f"Duplicate HolidayRule name {rule.name!r} in calendar {cid!r}.",
                calendar_id=cid,
                calculation_rule=rule.name,
            )
        seen_rule_names.add(rule.name)

    if check_holiday_collisions_year is not None:
        by_date: dict[date, str] = {}
        for rule in definition.holiday_rules:
            hol = rule.resolve_year(check_holiday_collisions_year, calendar_id=cid)
            if hol is not None:
                if hol.date in by_date:
                    raise HolidayCollisionError(
                        f"Holiday rules {by_date[hol.date]!r} and {rule.name!r} collide on {hol.date.isoformat()}.",
                        calendar_id=cid,
                        requested_date=hol.date,
                        calculation_rule=rule.name,
                    )
                by_date[hol.date] = rule.name

    seen_tmpl_names: set[str] = set()
    for tmpl in definition.session_templates:
        validate_session_template(tmpl, timezone_name=definition.timezone)
        if tmpl.name in seen_tmpl_names:
            raise InvalidSessionError(
                f"Duplicate SessionTemplate name {tmpl.name!r} in calendar {cid!r}.",
                calendar_id=cid,
            )
        seen_tmpl_names.add(tmpl.name)

    # Check intra-day template overlap across shared applicable weekdays
    probe_monday = date(2026, 1, 5)
    for wd in range(DAYS_PER_WEEK):
        active_tmpls = [
            t
            for t in definition.session_templates
            if t.applicable_weekdays.is_working_weekday(wd)
        ]
        if len(active_tmpls) > 1:
            d_wd = probe_monday + timedelta(days=wd)
            segs = sorted(
                (
                    t.instantiate_interval(d_wd, definition.timezone)
                    for t in active_tmpls
                ),
                key=lambda s: (s.start, s.end),
            )
            for prev, curr in itertools.pairwise(segs):
                if prev.end > curr.start:
                    raise SessionOverlapError(
                        f"SessionTemplates in calendar {cid!r} overlap on weekday={wd}.",
                        calendar_id=cid,
                    )

    seen_overrides: list[CalendarOverride] = []
    for ov in definition.overrides:
        validate_override(ov, existing_overrides=seen_overrides)
        seen_overrides.append(ov)

    return definition


def validate_rule_graph(
    rules: Mapping[str, Iterable[str]] | Iterable[Any],
    *,
    known_rules: Iterable[str] = (),
) -> tuple[str, ...]:
    """Validate a rule dependency graph for unresolved references and cycles, returning topological order."""
    deps_map: dict[str, tuple[str, ...]] = {}
    if isinstance(rules, Mapping):
        for name, raw_deps in rules.items():
            if not isinstance(name, str) or not name.strip():
                raise InvalidDateRuleError(
                    "Rule graph node names must be non-empty strings."
                )
            if isinstance(raw_deps, (str, bytes)) or not isinstance(raw_deps, Iterable):
                raise InvalidDateRuleError(
                    f"Dependencies for rule {name!r} must be an iterable of rule names."
                )
            deps_map[name.strip()] = tuple(str(dep).strip() for dep in raw_deps)
    elif isinstance(rules, Iterable) and not isinstance(rules, (str, bytes)):
        for item in rules:
            r_name = getattr(item, "name", None)
            if not isinstance(r_name, str) or not r_name.strip():
                raise InvalidDateRuleError(
                    f"Rule object {item!r} must expose a non-empty .name."
                )
            raw_deps = getattr(item, "depends_on", ())
            deps_map[r_name.strip()] = tuple(str(dep).strip() for dep in raw_deps)
    else:
        raise InvalidDateRuleError(
            "rules must be a Mapping[name, deps] or an iterable of rule objects."
        )

    external = {str(k).strip() for k in known_rules}
    defined = set(deps_map) | external
    for node, node_deps in deps_map.items():
        for dep in node_deps:
            if not dep or dep not in defined:
                raise InvalidDateRuleError(
                    f"Rule {node!r} references unresolved dependency {dep!r}.",
                    calculation_rule=node,
                    details={"unresolved_dependency": dep},
                )

    # Deterministic 3-color DFS (0 = unvisited, 1 = visiting, 2 = completed)
    state: dict[str, int] = {node: 0 for node in deps_map}
    stack: list[str] = []
    topo_order: list[str] = []

    def _visit(node: str) -> None:
        state[node] = 1
        stack.append(node)
        for dep in deps_map[node]:
            if dep not in state:
                continue
            if state[dep] == 1:
                cycle_start = stack.index(dep)
                cycle = (*stack[cycle_start:], dep)
                rendered = " -> ".join(cycle)
                raise CircularDateRuleError(
                    f"Circular date-rule dependency detected: {rendered}",
                    calculation_rule=node,
                    details={"cycle": cycle},
                )
            if state[dep] == 0:
                _visit(dep)
        stack.pop()
        state[node] = 2
        topo_order.append(node)

    for node in sorted(deps_map):
        if state[node] == 0:
            _visit(node)

    return tuple(topo_order)


# ---------------------------------------------------------------------------
# 5. Configurations, Reference Data, and Batch Inputs
# ---------------------------------------------------------------------------


_DEFAULT_CONFIG_ALLOWED_KEYS = frozenset(
    {
        "schema_version",
        "default_timezone",
        "policy",
        "missing_data_policy",
        "calendars",
        "overrides",
        "aliases",
    }
)


def _reject_duplicate_json_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, val in pairs:
        if key in out:
            raise ConfigurationSchemaError(
                f"Duplicate configuration key {key!r} detected.",
                details={"duplicate_key": key},
            )
        out[key] = val
    return out


def validate_config(
    config: Mapping[str, Any] | str | Sequence[tuple[str, Any]],
    *,
    allowed_keys: Iterable[str] | None = None,
    required_keys: Iterable[str] = (),
) -> dict[str, Any]:
    """Validate calendar configuration schema, duplicate keys, unknown keys, and policy settings."""
    if isinstance(config, str):
        try:
            parsed = json.loads(config, object_pairs_hook=_reject_duplicate_json_pairs)
        except ConfigurationSchemaError:
            raise
        except json.JSONDecodeError as exc:
            raise ConfigurationSchemaError(
                f"Malformed JSON calendar configuration: {exc}", cause=exc
            ) from exc
        if not isinstance(parsed, dict):
            raise ConfigurationSchemaError(
                "Calendar configuration JSON root must be an object."
            )
        data = parsed
    elif isinstance(config, Mapping):
        data = dict(config)
    elif isinstance(config, Sequence) and not isinstance(config, (bytes, bytearray)):
        try:
            pairs = [(str(k), v) for k, v in config]
        except Exception as exc:
            raise ConfigurationSchemaError(
                "Configuration sequence must contain (key, value) pairs.", cause=exc
            ) from exc
        data = _reject_duplicate_json_pairs(pairs)
    else:
        raise ConfigurationSchemaError(
            f"Expected mapping or JSON string configuration, got {type(config).__name__}."
        )

    permitted = (
        frozenset(allowed_keys)
        if allowed_keys is not None
        else _DEFAULT_CONFIG_ALLOWED_KEYS
    )
    unknown = sorted(set(data) - permitted)
    if unknown:
        raise ConfigurationSchemaError(
            f"Unknown calendar configuration keys: {unknown}.",
            details={"unknown_keys": unknown},
        )

    missing = sorted(set(required_keys) - set(data))
    if missing:
        raise ConfigurationSchemaError(
            f"Missing required calendar configuration keys: {missing}.",
            details={"missing_keys": missing},
        )

    if "default_timezone" in data:
        validate_timezone(data["default_timezone"])
    if "policy" in data:
        try:
            CalculationPolicy.from_wire(data["policy"])
        except (TypeError, ValueError) as exc:
            raise InvalidConfigurationError(
                f"Invalid configuration policy: {exc}", cause=exc
            ) from exc
    if "missing_data_policy" in data:
        try:
            MissingDataPolicy.from_wire(data["missing_data_policy"])
        except (TypeError, ValueError) as exc:
            raise InvalidConfigurationError(
                f"Invalid configuration missing_data_policy: {exc}", cause=exc
            ) from exc
    if "calendars" in data:
        cals = data["calendars"]
        if not isinstance(cals, list):
            raise ConfigurationSchemaError(
                "'calendars' must be a list of calendar entries."
            )
        seen_ids: set[str] = set()
        for idx, entry in enumerate(cals):
            if isinstance(entry, CalendarDefinition):
                validate_calendar_definition(entry, existing_ids=seen_ids)
                seen_ids.add(entry.calendar_id)
            elif isinstance(entry, Mapping):
                cid = entry.get("calendar_id")
                if not isinstance(cid, str) or not cid.strip():
                    raise ConfigurationSchemaError(
                        f"Calendar entry at index {idx} is missing string 'calendar_id'."
                    )
                if cid in seen_ids:
                    raise DuplicateCalendarError(
                        f"Duplicate calendar_id {cid!r} in configuration.",
                        calendar_id=cid,
                    )
                seen_ids.add(cid)
            else:
                raise ConfigurationSchemaError(
                    f"Calendar entry at index {idx} must be a mapping or CalendarDefinition."
                )
    return data


def _canonical_reference_checksum(records_payload: Any) -> str:
    encoded = json.dumps(records_payload, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


def validate_reference_data(
    payload: Mapping[str, Any] | None,
    *,
    expected_checksum: str | None = None,
    expected_schema_version: str | None = None,
    required_coverage: DateRange | None = None,
) -> dict[str, Any]:
    """Validate a reference-data resource's schema version, cryptographic checksum, and coverage window."""
    if payload is None:
        raise MissingReferenceDataError("Reference data payload is None.")
    if not isinstance(payload, Mapping):
        raise ReferenceDataIntegrityError(
            f"Reference data must be a mapping, got {type(payload).__name__}."
        )

    data = dict(payload)
    schema_ver = str(data.get("schema_version", ""))
    if expected_schema_version is not None and schema_ver != expected_schema_version:
        raise InvalidSchemaVersionError(
            f"Reference data schema_version {schema_ver!r} != expected {expected_schema_version!r}.",
            version=schema_ver,
        )
    if schema_ver not in SUPPORTED_REFERENCE_DATA_SCHEMA_VERSIONS:
        raise InvalidSchemaVersionError(
            f"Unsupported reference data schema_version {schema_ver!r}; supported: {sorted(SUPPORTED_REFERENCE_DATA_SCHEMA_VERSIONS)}.",
            version=schema_ver,
        )

    if "records" not in data or not isinstance(data["records"], (list, dict)):
        raise ReferenceDataIntegrityError(
            "Reference data payload must contain a 'records' list or mapping."
        )

    declared_checksum = data.get("checksum")
    target_checksum = expected_checksum or declared_checksum
    if target_checksum is not None:
        actual_checksum = _canonical_reference_checksum(data["records"])
        if actual_checksum != target_checksum:
            raise ReferenceDataIntegrityError(
                f"Reference data SHA-256 checksum mismatch: expected {target_checksum!r}, computed {actual_checksum!r}.",
                details={
                    "expected_checksum": target_checksum,
                    "actual_checksum": actual_checksum,
                },
            )

    if "valid_from" in data and "valid_to" in data and data["valid_to"] is not None:
        cov = DateRange.from_inclusive(
            validate_date(data["valid_from"], allow_iso=True),
            validate_date(data["valid_to"], allow_iso=True),
        )
        if required_coverage is not None:
            validate_date_range(required_coverage, allow_empty=False)
            if not cov.contains(required_coverage):
                raise CalendarCoverageError(
                    f"Reference data coverage [{cov.start}, {cov.end}) does not cover required [{required_coverage.start}, {required_coverage.end}).",
                    requested_date=(required_coverage.start, required_coverage.end),
                )
    elif required_coverage is not None:
        raise CalendarCoverageError(
            "Reference data lacks 'valid_from'/'valid_to' bounds required to verify coverage."
        )

    return data


def _is_missing_batch_element(item: Any) -> bool:
    if item is None:
        return True
    if isinstance(item, float) and math.isnan(item):
        return True
    if isinstance(item, str) and item.strip().lower() in {"", "nat", "nan", "null"}:
        return True
    type_name = type(item).__name__
    return type_name in {"NaTType", "NAType"}


def validate_batch_input(
    values: Any,
    *,
    expected_ndim: int = 1,
    expected_length: int | None = None,
    allow_missing: bool = False,
    missing_policy: MissingDataPolicy | str = MissingDataPolicy.RAISE,
    allow_iso: bool = False,
) -> tuple[Any, ...]:
    """Validate batch sequence/array shape, missing values, and element-type homogeneity."""
    resolved_missing = MissingDataPolicy.from_wire(missing_policy)
    if isinstance(values, (str, bytes, bytearray, Mapping)):
        raise BatchInputError(
            f"Batch input must be a 1-D sequence or array, not {type(values).__name__}."
        )

    ndim = getattr(values, "ndim", None)
    if ndim is not None and ndim != expected_ndim:
        raise BatchInputError(
            f"Batch input has ndim={ndim}; expected ndim={expected_ndim}.",
            details={"ndim": ndim, "expected_ndim": expected_ndim},
        )

    if callable(getattr(values, "tolist", None)):
        items = values.tolist()
    elif isinstance(values, Iterable):
        items = list(values)
    else:
        raise BatchInputError(
            f"Batch input of type {type(values).__name__} is not iterable."
        )

    if expected_ndim == 1 and any(isinstance(el, (list, tuple)) for el in items):
        raise BatchInputError(
            "Nested multi-dimensional sequence passed where 1-D batch input is required."
        )

    if expected_length is not None and len(items) != expected_length:
        raise BatchInputError(
            f"Batch input length {len(items)} != expected_length {expected_length}.",
            details={"length": len(items), "expected_length": expected_length},
        )

    normalized: list[Any] = []
    canonical_kind: str | None = None
    can_mask = allow_missing or resolved_missing in (
        MissingDataPolicy.MASK,
        MissingDataPolicy.COLLECT_ERRORS,
        MissingDataPolicy.EXPLICITLY_PERMITTED_FALLBACK,
    )

    for idx, item in enumerate(items):
        if _is_missing_batch_element(item):
            if not can_mask:
                raise BatchInputError(
                    f"Missing value at batch index {idx} is disallowed under MissingDataPolicy.RAISE.",
                    details={"index": idx},
                )
            normalized.append(None)
            continue

        if type(item) is date:
            kind = "date"
            norm_item: Any = validate_date(item)
        elif type(item) is datetime or isinstance(item, UTCTimestamp):
            kind = "datetime"
            norm_item = validate_datetime(item, require_aware=True)
        elif allow_iso and isinstance(item, str):
            text = item.strip()
            if "T" in text:
                kind = "datetime"
                norm_item = validate_datetime(text, require_aware=True, allow_iso=True)
            else:
                kind = "date"
                norm_item = validate_date(text, allow_iso=True)
        else:
            raise BatchInputError(
                f"Unsupported batch element {item!r} ({type(item).__name__}) at index {idx}.",
                details={"index": idx, "element_type": type(item).__name__},
            )

        if canonical_kind is None:
            canonical_kind = kind
        elif kind != canonical_kind:
            raise BatchInputError(
                f"Mixed temporal element types in batch input: saw {canonical_kind!r} and {kind!r} at index {idx}.",
                details={
                    "index": idx,
                    "expected_kind": canonical_kind,
                    "actual_kind": kind,
                },
            )
        normalized.append(norm_item)

    return tuple(normalized)


__all__ = (
    "validate_batch_input",
    "validate_calendar_definition",
    "validate_calendar_version",
    "validate_config",
    "validate_date",
    "validate_date_range",
    "validate_datetime",
    "validate_duration",
    "validate_holiday",
    "validate_holiday_rule",
    "validate_interval",
    "validate_offset",
    "validate_override",
    "validate_reference_data",
    "validate_rule_graph",
    "validate_session",
    "validate_session_template",
    "validate_tenor",
    "validate_timezone",
    "validate_weekmask",
)

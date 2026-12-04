"""Scoped holiday rules, publication snapshots and collision-aware observance.

Dates from tabular/lunar providers are projections, not official declarations.
Confirmation requires a versioned publication from an explicitly trusted authority.
No system clock, network access or implicit jurisdiction defaults are used.
"""
from __future__ import annotations

from calendar import monthrange
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone

from .business_days import BusinessDayCalendar
from .enums import CalendarStatus, CalendarType, HolidayObservance, HolidayType, VerificationStatus
from .exceptions import HolidayCollisionError, HolidayDataUnavailableError, InvalidHolidayRuleError
from .types import CalendarProvenance, DateRange, Holiday, UTCTimestamp, WeekMask, _gregorian_easter


def _day(value):
    if type(value) is not date:
        raise TypeError("Expected a date, without a time component.")
    return value


def _integer(value, lower, upper):
    if type(value) is not int or not lower <= value <= upper:
        raise ValueError(f"Expected an integer in {lower}..{upper}.")
    return value


def _instant(value):
    return (value if isinstance(value, UTCTimestamp) else UTCTimestamp(value)).value


def easter_date(year: int) -> date:
    """Western Gregorian Easter; other religious calendars need explicit providers."""
    return _gregorian_easter(_integer(year, 1583, 9999))


def apply_observance(day: date, observance=HolidayObservance.NONE, *, weekmask=WeekMask.MON_FRI,
                     occupied=(), max_search_days=366, custom=None) -> date:
    """Apply a bounded policy; nearest ties select the following working date."""
    day = _day(day)
    policy = HolidayObservance.from_wire(observance)
    mask = WeekMask.from_spec(weekmask)
    limit = _integer(max_search_days, 1, 366)
    blocked = frozenset(_day(d) for d in occupied)
    if policy == HolidayObservance.NONE:
        return day
    if policy == HolidayObservance.CUSTOM:
        if not callable(custom):
            raise InvalidHolidayRuleError("CUSTOM observance requires an explicit trusted callback.")
        return _day(custom(day, mask, blocked))
    offsets = {
        HolidayObservance.MONDAY_IF_WEEKEND: {5: 2, 6: 1},
        HolidayObservance.FRIDAY_IF_SATURDAY: {5: -1},
        HolidayObservance.MONDAY_IF_SUNDAY: {6: 1},
    }
    if policy in offsets:
        return day + timedelta(days=offsets[policy].get(day.weekday(), 0))
    for distance in range(limit + 1):
        directions = (-1,) if policy == HolidayObservance.PRECEDING else (1, -1) if policy == HolidayObservance.NEAREST else (1,)
        for direction in directions:
            try:
                candidate = day + timedelta(days=distance * direction)
            except OverflowError:
                continue
            if mask.is_working_weekday(candidate.weekday()) and candidate not in blocked:
                return candidate
    raise HolidayCollisionError("No eligible substitute date within the bounded search.")


@dataclass(frozen=True, slots=True)
class HolidayRule:
    """A reusable rule. Date pattern and institutional holiday type are independent.

    ``kind`` is fixed, nth_weekday, last_weekday, easter_relative, conditional,
    multi_day, substitute, one_off, regional, announced, lunar, observational,
    election, emergency, exchange, banking, historical or working_day.
    Explicit dates or a versioned provider may underpin any institutional kind.
    """
    holiday_id: str
    name: str
    kind: str = "fixed"
    month: int | None = None
    day: int | None = None
    weekday: int | None = None
    occurrence: int = 1
    easter_offset: int | None = None
    dates: tuple[date, ...] = ()
    provider: Callable[[int], Iterable[date]] | None = None
    provider_version: str | None = None
    available_years: tuple[int, ...] = ()
    length: int = 1
    when_weekdays: tuple[int, ...] = tuple(range(7))
    start_year: int = 1583
    end_year: int = 9999
    observance: HolidayObservance = HolidayObservance.NONE
    custom_observance: Callable | None = None
    holiday_type: HolidayType = HolidayType.NATIONAL
    jurisdiction: str | None = None
    provenance: CalendarProvenance | None = None

    def __post_init__(self):
        for field in ("dates", "available_years", "when_weekdays"):
            object.__setattr__(self, field, tuple(getattr(self, field)))
        object.__setattr__(self, "observance", HolidayObservance.from_wire(self.observance))
        object.__setattr__(self, "holiday_type", HolidayType.from_wire(self.holiday_type))
        validate_holiday_rule(self)


def validate_holiday_rule(rule: HolidayRule) -> None:
    if not isinstance(rule, HolidayRule):
        raise TypeError("Expected HolidayRule.")
    if not all(isinstance(v, str) and v.strip() for v in (rule.holiday_id, rule.name)):
        raise InvalidHolidayRuleError("Holiday identifiers and names must be nonempty strings.")
    kinds = {"fixed", "nth_weekday", "last_weekday", "easter_relative", "conditional", "multi_day",
             "substitute", "one_off", "regional", "announced", "lunar", "observational", "election",
             "emergency", "exchange", "banking", "historical", "working_day"}
    if rule.kind not in kinds:
        raise InvalidHolidayRuleError("Unknown holiday rule kind.")
    _integer(rule.start_year, 1583, 9999)
    _integer(rule.end_year, rule.start_year, 9999)
    _integer(rule.length, 1, 366)
    for weekday in rule.when_weekdays:
        _integer(weekday, 0, 6)
    for year in rule.available_years:
        _integer(year, 1583, 9999)
    for day in rule.dates:
        _day(day)
    forms = bool(rule.dates) + (rule.provider is not None) + (rule.easter_offset is not None) + (rule.month is not None)
    if forms != 1:
        raise InvalidHolidayRuleError("Specify exactly one date pattern, table or provider.")
    if rule.provider is not None and (not callable(rule.provider) or not rule.provider_version or not rule.available_years):
        raise InvalidHolidayRuleError("Providers require a callable, pinned version and declared coverage years.")
    if rule.easter_offset is not None:
        _integer(rule.easter_offset, -366, 366)
    if rule.month is not None:
        _integer(rule.month, 1, 12)
        if rule.kind in {"nth_weekday", "last_weekday"}:
            _integer(rule.weekday, 0, 6)
            _integer(rule.occurrence, -5, 5)
            if rule.occurrence == 0 or rule.day is not None:
                raise InvalidHolidayRuleError("Weekday patterns require a nonzero occurrence and no day.")
        else:
            _integer(rule.day, 1, monthrange(2000, rule.month)[1])
    if rule.observance == HolidayObservance.CUSTOM and not callable(rule.custom_observance):
        raise InvalidHolidayRuleError("CUSTOM observance requires a callback.")
    if rule.provenance is not None and not isinstance(rule.provenance, CalendarProvenance):
        raise TypeError("Expected CalendarProvenance.")


def _nominal_dates(rule, year):
    if not rule.start_year <= year <= rule.end_year:
        return ()
    if rule.provider is not None:
        if year not in rule.available_years:
            raise HolidayDataUnavailableError(f"{rule.holiday_id}: no provider coverage for {year}.")
        dates = tuple(_day(d) for d in rule.provider(year))
        if any(d.year != year for d in dates):
            raise InvalidHolidayRuleError("Provider returned a date outside the requested year.")
    elif rule.dates:
        if rule.available_years and year not in rule.available_years:
            raise HolidayDataUnavailableError(f"{rule.holiday_id}: no table coverage for {year}.")
        dates = tuple(d for d in rule.dates if d.year == year)
    elif rule.easter_offset is not None:
        dates = (easter_date(year) + timedelta(days=rule.easter_offset),)
    elif rule.kind in {"nth_weekday", "last_weekday"}:
        occurrence = -1 if rule.kind == "last_weekday" else rule.occurrence
        days = [date(year, rule.month, d) for d in range(1, monthrange(year, rule.month)[1] + 1)
                if date(year, rule.month, d).weekday() == rule.weekday]
        index = occurrence - 1 if occurrence > 0 else occurrence
        dates = (days[index],) if -len(days) <= index < len(days) else ()
    else:
        try:
            dates = (date(year, rule.month, rule.day),)
        except ValueError:  # February 29 in a common year has no nominal occurrence.
            dates = ()
    return tuple(sorted({_day(d) + timedelta(days=i) for d in dates if d.weekday() in rule.when_weekdays
                         for i in range(rule.length)}))


@dataclass(frozen=True, slots=True)
class HolidayCalendar:
    calendar_id: str
    rules: tuple[HolidayRule, ...] = ()
    calendar_type: CalendarType = CalendarType.PUBLIC
    jurisdiction: str | None = None
    weekmask: WeekMask = WeekMask.MON_FRI
    notices: tuple[Holiday, ...] = ()
    trusted_authorities: tuple[str, ...] = ()
    provenance: CalendarProvenance | None = None
    confirmed_until: date | None = None
    valid_from: date = date(1583, 1, 1)
    valid_to: date = date.max

    def __post_init__(self):
        if not isinstance(self.calendar_id, str) or not self.calendar_id.strip():
            raise ValueError("calendar_id must be a nonempty string.")
        object.__setattr__(self, "calendar_type", CalendarType.from_wire(self.calendar_type))
        object.__setattr__(self, "weekmask", WeekMask.from_spec(self.weekmask))
        for field in ("rules", "notices", "trusted_authorities"):
            object.__setattr__(self, field, tuple(getattr(self, field)))
        if _day(self.valid_from) > _day(self.valid_to):
            raise ValueError("Calendar validity is reversed.")
        if self.confirmed_until is not None:
            _day(self.confirmed_until)
        ids = set()
        for rule in self.rules:
            validate_holiday_rule(rule)
            if rule.holiday_id in ids:
                raise InvalidHolidayRuleError("Duplicate holiday rule identifier.")
            ids.add(rule.holiday_id)
        for notice in self.notices:
            _validate_scope(notice, self)
        if self.provenance is not None and not isinstance(self.provenance, CalendarProvenance):
            raise TypeError("Expected CalendarProvenance.")

    def to_business_calendar(self, start, end, *, as_of=None, require_confirmed=True):
        if _day(start) >= _day(end):
            raise ValueError("Business calendar materialisation requires a nonempty range.")
        records = get_holidays(self, start, end, as_of=as_of)
        if require_confirmed and not holiday_coverage(self, start, end, as_of=as_of).confirmed:
            raise HolidayDataUnavailableError("The complete holiday schedule has not been confirmed.")
        return BusinessDayCalendar(weekmask=self.weekmask,
            holidays=frozenset(h.date for h in records if not h.is_working_day and not h.is_half_day),
            working_days=frozenset(h.date for h in records if h.is_working_day),
            valid_from=start, valid_to=end - timedelta(days=1))


def register_holiday_rule(calendar: HolidayCalendar, rule: HolidayRule) -> HolidayCalendar:
    """Return an updated immutable calendar; registration has no global side effects."""
    validate_holiday_rule(rule)
    return replace(calendar, rules=(*calendar.rules, rule))


def _validate_scope(holiday, calendar):
    if not isinstance(holiday, Holiday):
        raise TypeError("Expected Holiday.")
    if (holiday.calendar_id != calendar.calendar_id or holiday.calendar_type != calendar.calendar_type
            or holiday.jurisdiction != calendar.jurisdiction):
        raise InvalidHolidayRuleError("Holiday publication belongs to a different calendar scope.")


def _authoritative(provenance, calendar, published, as_of):
    return bool(provenance is not None and provenance.authority in calendar.trusted_authorities
        and provenance.source_version and provenance.verification_status == VerificationStatus.OFFICIAL_REFERENCE_VERIFIED
        and provenance.status in {CalendarStatus.CONFIRMED, CalendarStatus.REVISED}
        and published is not None and (as_of is None or published <= as_of)
        and (provenance.published_at is None or provenance.published_at.value <= published))


def _move(holiday, day):
    return replace(holiday, date=day, observed_date=day,
                   observed_for=holiday.nominal_date if day != holiday.nominal_date else None)


def resolve_holiday_collisions(holidays, *, observances=None, weekmask=WeekMask.MON_FRI,
                               max_search_days=366, custom_observances=None):
    """Reserve fixed dates before assigning movable substitutes, separately per scope.

    Coincident unshifted holidays remain separate records. Movable holidays are
    allocated by nominal date then stable identifier, independent of input order.
    """
    records = tuple(holidays)
    policies = observances or {}
    custom = custom_observances or {}
    occupied = {}
    for h in records:
        policy = HolidayObservance.from_wire(policies.get(h.holiday_id, HolidayObservance.NONE))
        key = (h.calendar_id, h.calendar_type, h.jurisdiction)
        if policy == HolidayObservance.NONE and not h.is_working_day:
            occupied.setdefault(key, set()).add(h.date)
    output = []
    for h in sorted(records, key=lambda h: (h.nominal_date, h.holiday_id)):
        key = (h.calendar_id, h.calendar_type, h.jurisdiction)
        used = occupied.setdefault(key, set())
        policy = HolidayObservance.from_wire(policies.get(h.holiday_id, HolidayObservance.NONE))
        if h.is_working_day:
            output.append(h)
            continue
        day = apply_observance(h.date if policy == HolidayObservance.NONE else h.nominal_date, policy, weekmask=weekmask, occupied=used,
                              max_search_days=max_search_days, custom=custom.get(h.holiday_id))
        if policy != HolidayObservance.NONE and day in used:
            day = apply_observance(day, HolidayObservance.SUBSTITUTE_WORKDAY, weekmask=weekmask,
                                   occupied=used, max_search_days=max_search_days)
        used.add(day)
        output.append(_move(h, day))
    return tuple(sorted(output, key=lambda h: (h.date, h.holiday_id)))


def resolve_substitute_holidays(holidays, **kwargs):
    """Allocate every supplied record under SUBSTITUTE_WORKDAY unless overridden."""
    records = tuple(holidays)
    kwargs.setdefault("observances", {h.holiday_id: HolidayObservance.SUBSTITUTE_WORKDAY for h in records})
    return resolve_holiday_collisions(records, **kwargs)


def apply_holiday_overrides(holidays, calendar: HolidayCalendar, *, as_of=None):
    """Replay trusted publications by publication time; withdrawal removes a closure.

    A record's identity is (holiday_id, nominal_date). Working-day publications
    reopen their observed date. Conflicting simultaneous publications are rejected.
    """
    cutoff = None if as_of is None else _instant(as_of)
    result = {(h.holiday_id, h.nominal_date): h for h in holidays}
    for holiday in result.values():
        _validate_scope(holiday, calendar)
    seen = {}
    notices = sorted(calendar.notices, key=lambda h: (h.published_at or datetime.min.replace(tzinfo=timezone.utc), h.holiday_id))
    for h in notices:
        if not _authoritative(h.provenance, calendar, h.published_at, cutoff):
            continue
        key = (h.holiday_id, h.nominal_date)
        publication = (*key, h.published_at)
        if publication in seen and seen[publication] != h:
            raise HolidayCollisionError("Conflicting simultaneous holiday publications.")
        seen[publication] = h
        if h.status == CalendarStatus.WITHDRAWN:
            result.pop(key, None)
        else:
            result[key] = h
    return tuple(sorted(result.values(), key=lambda h: (h.date, h.holiday_id)))


def generate_holidays(calendar: HolidayCalendar, year: int, *, as_of=None):
    """Return records observed in a Gregorian year, including boundary substitutes."""
    year = _integer(year, 1583, 9999)
    cutoff = None if as_of is None else _instant(as_of)
    records, policies, custom = [], {}, {}
    for rule in calendar.rules:
        requested_dates = _nominal_dates(rule, year)
        # A missing adjacent nominal year can hide a substitute observed in this
        # year. Bounded 366-day searches can cross two Gregorian boundaries.
        if (rule.provider is not None or rule.available_years) and rule.observance != HolidayObservance.NONE:
            needed = set(range(max(rule.start_year, year - 2), min(rule.end_year, year + 2) + 1))
            if not needed.issubset(rule.available_years):
                raise HolidayDataUnavailableError("Tabular observance requires coverage of boundary nominal years.")
        policies[rule.holiday_id] = rule.observance
        custom[rule.holiday_id] = rule.custom_observance
        provenance = rule.provenance or calendar.provenance or CalendarProvenance("Unspecified holiday rule", status=CalendarStatus.PROJECTED)
        published = None if provenance.published_at is None else provenance.published_at.value
        authoritative = _authoritative(provenance, calendar, published, cutoff)
        # A normative formula does not confirm an observational/lunar occurrence.
        status = CalendarStatus.CONFIRMED if authoritative and rule.kind not in {"lunar", "observational", "announced"} else CalendarStatus.PROJECTED
        for nominal_year in range(max(1583, year - 2), min(9999, year + 2) + 1):
            if nominal_year != year and (rule.provider is not None or rule.available_years) and nominal_year not in rule.available_years:
                continue
            for day in requested_dates if nominal_year == year else _nominal_dates(rule, nominal_year):
                if rule.jurisdiction is not None and rule.jurisdiction != calendar.jurisdiction:
                    continue
                records.append(Holiday(name=rule.name, holiday_id=rule.holiday_id, nominal_date=day,
                    observed_date=day, calendar_id=calendar.calendar_id, calendar_type=calendar.calendar_type,
                    jurisdiction=calendar.jurisdiction, holiday_type=rule.holiday_type, status=status,
                    published_at=published, provenance=provenance, is_working_day=rule.kind == "working_day"))
    resolved = resolve_holiday_collisions(records, observances=policies, custom_observances=custom, weekmask=calendar.weekmask)
    resolved = apply_holiday_overrides(resolved, calendar, as_of=cutoff)
    return tuple(h for h in resolved if h.date.year == year and calendar.valid_from <= h.date <= calendar.valid_to)


def get_holidays(calendar: HolidayCalendar, start, end=None, *, as_of=None, confirmed_only=False):
    """Query a half-open date range, a single date, a DateRange, or a year."""
    if type(start) is int:
        records = generate_holidays(calendar, start, as_of=as_of)
    else:
        if isinstance(start, DateRange):
            start, end = start.start, start.end
        start = _day(start)
        if end is None:
            records = tuple(h for h in generate_holidays(calendar, start.year, as_of=as_of) if h.date == start)
            return tuple(h for h in records if not confirmed_only or h.status in {CalendarStatus.CONFIRMED, CalendarStatus.REVISED})
        end = _day(end)
        if end < start:
            raise ValueError("Holiday query range is reversed.")
        if end == start:
            return ()
        records = tuple(h for year in range(start.year, (end - timedelta(days=1)).year + 1) if start < end
                        for h in generate_holidays(calendar, year, as_of=as_of) if start <= h.date < end)
    return tuple(h for h in records if not confirmed_only or h.status in {CalendarStatus.CONFIRMED, CalendarStatus.REVISED})


def get_holiday_names(calendar, day, **kwargs):
    records = get_holidays(calendar, day, **kwargs)
    return () if any(h.is_working_day for h in records) else tuple(h.name for h in records)


def is_holiday(calendar, day, **kwargs):
    records = get_holidays(calendar, day, **kwargs)
    return bool(records) and not any(h.is_working_day for h in records) and any(not h.is_half_day for h in records)


def compare_holiday_calendars(left, right, start, end, *, as_of=None):
    """Compare closure dates without merging calendar identities or purposes."""
    def dates(calendar):
        records = get_holidays(calendar, start, end, as_of=as_of)
        return frozenset(h.date for h in records if not h.is_working_day and not h.is_half_day) - frozenset(h.date for h in records if h.is_working_day)
    a, b = dates(left), dates(right)
    return {"left_only": a - b, "right_only": b - a, "common": a & b}


@dataclass(frozen=True, slots=True)
class HolidayCoverage:
    interval: DateRange
    complete: bool
    confirmed: bool
    confirmed_holidays: int
    projected_holidays: int
    unavailable_years: tuple[int, ...]


def holiday_coverage(calendar, start, end, *, as_of=None):
    """Report data availability separately from authoritative whole-schedule coverage."""
    interval = DateRange(_day(start), _day(end))
    last = end - timedelta(days=1) if start < end else start
    records, missing = [], []
    for year in range(start.year, (end - timedelta(days=1)).year + 1) if start < end else ():
        try:
            records.extend(h for h in generate_holidays(calendar, year, as_of=as_of) if start <= h.date < end)
        except HolidayDataUnavailableError:
            missing.append(year)
    confirmed = sum(h.status in {CalendarStatus.CONFIRMED, CalendarStatus.REVISED} for h in records)
    provenance = calendar.provenance
    published = None if provenance is None or provenance.published_at is None else provenance.published_at.value
    cutoff = None if as_of is None else _instant(as_of)
    authoritative = _authoritative(provenance, calendar, published, cutoff)
    whole = (not missing and start >= calendar.valid_from and last <= calendar.valid_to
             and authoritative and calendar.confirmed_until is not None and last <= calendar.confirmed_until
             and confirmed == len(records))
    return HolidayCoverage(interval, not missing and start >= calendar.valid_from and last <= calendar.valid_to,
                           bool(whole), confirmed, len(records) - confirmed, tuple(missing))


__all__ = ["Holiday", "HolidayObservance", "HolidayRule", "HolidayCalendar", "HolidayCoverage",
           "generate_holidays", "get_holidays", "get_holiday_names", "is_holiday", "apply_observance",
           "resolve_substitute_holidays", "resolve_holiday_collisions", "easter_date", "apply_holiday_overrides",
           "register_holiday_rule", "validate_holiday_rule", "compare_holiday_calendars", "holiday_coverage"]

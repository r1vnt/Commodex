"""Scoped holiday rules, publication snapshots and collision-aware observance.

Dates from tabular/lunar providers are projections, not official declarations.
Confirmation requires a versioned publication from an explicitly trusted authority.
No system clock, network access or implicit jurisdiction defaults are used.
"""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from itertools import islice

from .business_days import BusinessDayCalendar
from .enums import (
    CalendarStatus,
    CalendarType,
    HolidayObservance,
    HolidayType,
    VerificationStatus,
)
from .exceptions import (
    DateOverflowError,
    HolidayCollisionError,
    HolidayDataUnavailableError,
    HolidayError,
    InvalidHolidayRuleError,
)
from .types import (
    CalendarProvenance,
    DateRange,
    Holiday,
    UTCTimestamp,
    WeekMask,
    _gregorian_easter,
)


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


def apply_observance(
    day: date,
    observance=HolidayObservance.NONE,
    *,
    weekmask=WeekMask.MON_FRI,
    occupied=(),
    max_search_days=366,
    custom=None,
    tie_break="following",
) -> date:
    """Apply a bounded policy; nearest ties follow the explicit tie_break policy."""
    day = _day(day)
    policy = HolidayObservance.from_wire(observance)
    mask = WeekMask.from_spec(weekmask)
    limit = _integer(max_search_days, 1, 366)
    if tie_break not in ("following", "preceding"):
        raise ValueError("tie_break must be following or preceding.")
    occupied = tuple(islice(iter(occupied), 100001))
    if len(occupied) > 100000:
        raise ValueError("Occupied holiday dates exceed the resource limit.")
    blocked = frozenset(_day(d) for d in occupied)
    if policy == HolidayObservance.NONE:
        return day
    if policy == HolidayObservance.CUSTOM:
        if not callable(custom):
            raise InvalidHolidayRuleError(
                "CUSTOM observance requires an explicit trusted callback."
            )
        result = _day(custom(day, mask, blocked))
        if abs((result - day).days) > limit:
            raise HolidayCollisionError(
                "Custom substitution exceeds its declared search bound."
            )
        return result
    offsets = {
        HolidayObservance.MONDAY_IF_WEEKEND: {5: 2, 6: 1},
        HolidayObservance.FRIDAY_IF_SATURDAY: {5: -1},
        HolidayObservance.MONDAY_IF_SUNDAY: {6: 1},
    }
    if policy in offsets:
        ordinal = day.toordinal() + offsets[policy].get(day.weekday(), 0)
        if not date.min.toordinal() <= ordinal <= date.max.toordinal():
            raise DateOverflowError("Holiday observance exceeds Gregorian date bounds.")
        return date.fromordinal(ordinal)
    for distance in range(limit + 1):
        directions = (
            (-1,)
            if policy == HolidayObservance.PRECEDING
            else ((1, -1) if tie_break == "following" else (-1, 1))
            if policy == HolidayObservance.NEAREST
            else (1,)
        )
        for direction in directions:
            try:
                candidate = day + timedelta(days=distance * direction)
            except OverflowError:
                continue
            if (
                mask.is_working_weekday(candidate.weekday())
                and candidate not in blocked
            ):
                return candidate
    raise HolidayCollisionError(
        "No eligible substitute date within the bounded search."
    )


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
    allow_observed_overlap: bool = False

    def __post_init__(self):
        for field in ("dates", "available_years", "when_weekdays"):
            object.__setattr__(self, field, tuple(getattr(self, field)))
        object.__setattr__(
            self, "observance", HolidayObservance.from_wire(self.observance)
        )
        object.__setattr__(
            self, "holiday_type", HolidayType.from_wire(self.holiday_type)
        )
        validate_holiday_rule(self)


def validate_holiday_rule(rule: HolidayRule) -> None:
    if not isinstance(rule, HolidayRule):
        raise TypeError("Expected HolidayRule.")
    if type(rule.allow_observed_overlap) is not bool:
        raise TypeError("allow_observed_overlap must be a bool.")
    if not all(isinstance(v, str) and v.strip() for v in (rule.holiday_id, rule.name)):
        raise InvalidHolidayRuleError(
            "Holiday identifiers and names must be nonempty strings."
        )
    kinds = {
        "fixed",
        "nth_weekday",
        "last_weekday",
        "easter_relative",
        "conditional",
        "multi_day",
        "substitute",
        "one_off",
        "regional",
        "announced",
        "lunar",
        "observational",
        "election",
        "emergency",
        "exchange",
        "banking",
        "historical",
        "working_day",
    }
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
    forms = (
        bool(rule.dates)
        + (rule.provider is not None)
        + (rule.easter_offset is not None)
        + (rule.month is not None)
    )
    if forms != 1:
        raise InvalidHolidayRuleError(
            "Specify exactly one date pattern, table or provider."
        )
    if rule.provider is not None and (
        not callable(rule.provider)
        or not rule.provider_version
        or not rule.available_years
    ):
        raise InvalidHolidayRuleError(
            "Providers require a callable, pinned version and declared coverage years."
        )
    if rule.easter_offset is not None:
        _integer(rule.easter_offset, -366, 366)
    if rule.month is not None:
        _integer(rule.month, 1, 12)
        if rule.kind in {"nth_weekday", "last_weekday"}:
            _integer(rule.weekday, 0, 6)
            _integer(rule.occurrence, -5, 5)
            if rule.occurrence == 0 or rule.day is not None:
                raise InvalidHolidayRuleError(
                    "Weekday patterns require a nonzero occurrence and no day."
                )
        else:
            _integer(rule.day, 1, monthrange(2000, rule.month)[1])
    if rule.observance == HolidayObservance.CUSTOM and not callable(
        rule.custom_observance
    ):
        raise InvalidHolidayRuleError("CUSTOM observance requires a callback.")
    if rule.provenance is not None and not isinstance(
        rule.provenance, CalendarProvenance
    ):
        raise TypeError("Expected CalendarProvenance.")


def _nominal_dates(rule, year):
    if not rule.start_year <= year <= rule.end_year:
        return ()
    if rule.provider is not None:
        if year not in rule.available_years:
            raise HolidayDataUnavailableError(
                f"{rule.holiday_id}: no provider coverage for {year}."
            )
        dates = tuple(_day(d) for d in rule.provider(year))
        if any(d.year != year for d in dates):
            raise InvalidHolidayRuleError(
                "Provider returned a date outside the requested year."
            )
    elif rule.dates:
        if rule.available_years and year not in rule.available_years:
            raise HolidayDataUnavailableError(
                f"{rule.holiday_id}: no table coverage for {year}."
            )
        dates = tuple(d for d in rule.dates if d.year == year)
    elif rule.easter_offset is not None:
        dates = (easter_date(year) + timedelta(days=rule.easter_offset),)
    elif rule.kind in {"nth_weekday", "last_weekday"}:
        occurrence = -1 if rule.kind == "last_weekday" else rule.occurrence
        days = [
            date(year, rule.month, d)
            for d in range(1, monthrange(year, rule.month)[1] + 1)
            if date(year, rule.month, d).weekday() == rule.weekday
        ]
        index = occurrence - 1 if occurrence > 0 else occurrence
        dates = (days[index],) if -len(days) <= index < len(days) else ()
    else:
        try:
            dates = (date(year, rule.month, rule.day),)
        except ValueError:  # February 29 in a common year has no nominal occurrence.
            dates = ()
    return tuple(
        sorted(
            {
                _day(d) + timedelta(days=i)
                for d in dates
                if d.weekday() in rule.when_weekdays
                for i in range(rule.length)
            }
        )
    )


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
        object.__setattr__(
            self, "calendar_type", CalendarType.from_wire(self.calendar_type)
        )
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
        if self.provenance is not None and not isinstance(
            self.provenance, CalendarProvenance
        ):
            raise TypeError("Expected CalendarProvenance.")

    def to_business_calendar(self, start, end, *, as_of=None, require_confirmed=True):
        if _day(start) >= _day(end):
            raise ValueError(
                "Business calendar materialisation requires a nonempty range."
            )
        records = get_holidays(self, start, end, as_of=as_of)
        if (
            require_confirmed
            and not holiday_coverage(self, start, end, as_of=as_of).confirmed
        ):
            raise HolidayDataUnavailableError(
                "The complete holiday schedule has not been confirmed."
            )
        return BusinessDayCalendar(
            weekmask=self.weekmask,
            holidays=frozenset(
                h.date for h in records if not h.is_working_day and not h.is_half_day
            ),
            working_days=frozenset(h.date for h in records if h.is_working_day),
            valid_from=start,
            valid_to=end - timedelta(days=1),
        )

    def is_holiday(self, day, *, as_of=None):
        _check_date(self, day)
        return is_holiday(self, day, as_of=as_of)

    def is_business_day(self, day, *, as_of=None):
        records = get_holidays_for_date(self, day, as_of=as_of)
        return any(record.is_working_day for record in records) or (
            self.weekmask.is_working_weekday(day.weekday())
            and not any(not record.is_half_day for record in records)
        )

    def _at(self, as_of):
        return (
            self
            if as_of is None
            else HolidayCalendarView(self, UTCTimestamp(_instant(as_of)))
        )


@dataclass(frozen=True, slots=True)
class HolidayCalendarView:
    definition: HolidayCalendar
    as_of: UTCTimestamp

    def __post_init__(self):
        if not isinstance(self.definition, HolidayCalendar) or not isinstance(
            self.as_of, UTCTimestamp
        ):
            raise TypeError(
                "Holiday snapshots require HolidayCalendar and UTCTimestamp."
            )

    @property
    def calendar_id(self):
        return self.definition.calendar_id

    @property
    def weekmask(self):
        return self.definition.weekmask

    @property
    def valid_from(self):
        return self.definition.valid_from

    @property
    def valid_to(self):
        return self.definition.valid_to

    def is_holiday(self, day):
        return self.definition.is_holiday(day, as_of=self.as_of)

    def is_business_day(self, day):
        return self.definition.is_business_day(day, as_of=self.as_of)


def register_holiday_rule(
    calendar: HolidayCalendar, rule: HolidayRule
) -> HolidayCalendar:
    """Return an updated immutable calendar; registration has no global side effects."""
    validate_holiday_rule(rule)
    return replace(calendar, rules=(*calendar.rules, rule))


def _validate_scope(holiday, calendar):
    if not isinstance(holiday, Holiday):
        raise TypeError("Expected Holiday.")
    if (
        holiday.calendar_id != calendar.calendar_id
        or holiday.calendar_type != calendar.calendar_type
        or holiday.jurisdiction != calendar.jurisdiction
    ):
        raise InvalidHolidayRuleError(
            "Holiday publication belongs to a different calendar scope."
        )


def _authoritative(provenance, calendar, published, as_of):
    return bool(
        provenance is not None
        and provenance.authority in calendar.trusted_authorities
        and provenance.source_version
        and provenance.verification_status
        == VerificationStatus.OFFICIAL_REFERENCE_VERIFIED
        and provenance.status in {CalendarStatus.CONFIRMED, CalendarStatus.REVISED}
        and published is not None
        and (as_of is None or published <= as_of)
        and (
            provenance.published_at is None
            or provenance.published_at.value <= published
        )
    )


def _move(holiday, day):
    return replace(
        holiday,
        date=day,
        observed_date=day,
        observed_for=holiday.nominal_date if day != holiday.nominal_date else None,
    )


def resolve_holiday_collisions(
    holidays,
    *,
    observances=None,
    weekmask=WeekMask.MON_FRI,
    max_search_days=366,
    custom_observances=None,
    allow_overlap=(),
):
    """Reserve fixed dates before assigning movable substitutes, separately per scope.

    Coincident unshifted holidays remain separate records. Movable holidays are
    allocated by nominal date then stable identifier, independent of input order.
    Labels explicitly permitted to overlap are allocated last so they do not
    displace labels which require a distinct substitute date.
    """
    records = tuple(holidays)
    _integer(max_search_days, 1, 366)
    overlap = frozenset(allow_overlap)
    if any(type(identifier) is not str or not identifier for identifier in overlap):
        raise ValueError("Intentional overlap requires explicit holiday identifiers.")
    policies = observances or {}
    custom = custom_observances or {}

    def observance(holiday):
        return HolidayObservance.from_wire(
            policies.get(
                (holiday.holiday_id, holiday.nominal_date),
                policies.get(holiday.holiday_id, HolidayObservance.NONE),
            )
        )

    occupied = {}
    for h in records:
        policy = observance(h)
        key = (h.calendar_id, h.calendar_type, h.jurisdiction)
        if policy == HolidayObservance.NONE and not h.is_working_day:
            occupied.setdefault(key, set()).add(h.date)
    output = []
    for h in sorted(
        records, key=lambda h: (h.holiday_id in overlap, h.nominal_date, h.holiday_id)
    ):
        key = (h.calendar_id, h.calendar_type, h.jurisdiction)
        used = occupied.setdefault(key, set())
        policy = observance(h)
        if h.is_working_day:
            output.append(h)
            continue
        day = apply_observance(
            h.date if policy == HolidayObservance.NONE else h.nominal_date,
            policy,
            weekmask=weekmask,
            occupied=() if h.holiday_id in overlap else used,
            max_search_days=max_search_days,
            custom=custom.get(h.holiday_id),
        )
        if (
            policy != HolidayObservance.NONE
            and day in used
            and h.holiday_id not in overlap
        ):
            day = apply_observance(
                day,
                HolidayObservance.SUBSTITUTE_WORKDAY,
                weekmask=weekmask,
                occupied=used,
                max_search_days=max_search_days,
            )
        used.add(day)
        output.append(_move(h, day))
    return tuple(sorted(output, key=lambda h: (h.date, h.holiday_id)))


def resolve_substitute_holidays(holidays, **kwargs):
    """Allocate every supplied record under SUBSTITUTE_WORKDAY unless overridden."""
    records = tuple(holidays)
    kwargs.setdefault(
        "observances",
        {h.holiday_id: HolidayObservance.SUBSTITUTE_WORKDAY for h in records},
    )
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
    notices = sorted(
        calendar.notices,
        key=lambda h: (
            h.published_at or datetime.min.replace(tzinfo=UTC),
            h.holiday_id,
        ),
    )
    for h in notices:
        if not _authoritative(h.provenance, calendar, h.published_at, cutoff):
            continue
        key = (h.holiday_id, h.nominal_date)
        publication = (*key, h.published_at)
        if publication in seen and seen[publication] != h:
            raise HolidayCollisionError(
                "Conflicting simultaneous holiday publications."
            )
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
        if (
            rule.provider is not None or rule.available_years
        ) and rule.observance != HolidayObservance.NONE:
            needed = set(
                range(max(rule.start_year, year - 2), min(rule.end_year, year + 2) + 1)
            )
            if not needed.issubset(rule.available_years):
                raise HolidayDataUnavailableError(
                    "Tabular observance requires coverage of boundary nominal years."
                )
        policies[rule.holiday_id] = rule.observance
        custom[rule.holiday_id] = rule.custom_observance
        provenance = (
            rule.provenance
            or calendar.provenance
            or CalendarProvenance(
                "Unspecified holiday rule", status=CalendarStatus.PROJECTED
            )
        )
        published = (
            None if provenance.published_at is None else provenance.published_at.value
        )
        authoritative = _authoritative(provenance, calendar, published, cutoff)
        # A normative formula does not confirm an observational/lunar occurrence.
        status = (
            CalendarStatus.CONFIRMED
            if authoritative
            and rule.kind not in {"lunar", "observational", "announced"}
            else CalendarStatus.PROJECTED
        )
        for nominal_year in range(max(1583, year - 2), min(9999, year + 2) + 1):
            if (
                nominal_year != year
                and (rule.provider is not None or rule.available_years)
                and nominal_year not in rule.available_years
            ):
                continue
            for day in (
                requested_dates
                if nominal_year == year
                else _nominal_dates(rule, nominal_year)
            ):
                if (
                    rule.jurisdiction is not None
                    and rule.jurisdiction != calendar.jurisdiction
                ):
                    continue
                records.append(
                    Holiday(
                        name=rule.name,
                        holiday_id=rule.holiday_id,
                        nominal_date=day,
                        observed_date=day,
                        calendar_id=calendar.calendar_id,
                        calendar_type=calendar.calendar_type,
                        jurisdiction=calendar.jurisdiction,
                        holiday_type=rule.holiday_type,
                        status=status,
                        published_at=published,
                        provenance=provenance,
                        is_working_day=rule.kind == "working_day",
                    )
                )
    # Published replacements are fixed occupancy before calculated substitutes
    # are allocated. Pin only the published occurrence, not every year sharing
    # its holiday_id. Withdrawals are replayed before reserving any date.
    records = apply_holiday_overrides(records, calendar, as_of=cutoff)
    published = {
        (record.holiday_id, record.nominal_date)
        for record in calendar.notices
        if _authoritative(record.provenance, calendar, record.published_at, cutoff)
    }
    for record in records:
        key = (record.holiday_id, record.nominal_date)
        if key in published:
            policies[key] = HolidayObservance.NONE
    resolved = resolve_holiday_collisions(
        records,
        observances=policies,
        custom_observances=custom,
        weekmask=calendar.weekmask,
        allow_overlap=tuple(
            rule.holiday_id for rule in calendar.rules if rule.allow_observed_overlap
        ),
    )
    return tuple(
        h
        for h in resolved
        if h.date.year == year and calendar.valid_from <= h.date <= calendar.valid_to
    )


def get_holidays(
    calendar: HolidayCalendar, start, end=None, *, as_of=None, confirmed_only=False
):
    """Query a half-open date range, a single date, a DateRange, or a year."""
    if type(start) is int:
        records = generate_holidays(calendar, start, as_of=as_of)
    else:
        if isinstance(start, DateRange):
            start, end = start.start, start.end
        start = _day(start)
        if end is None:
            records = tuple(
                h
                for h in generate_holidays(calendar, start.year, as_of=as_of)
                if h.date == start
            )
            return tuple(
                h
                for h in records
                if not confirmed_only
                or h.status in {CalendarStatus.CONFIRMED, CalendarStatus.REVISED}
            )
        end = _day(end)
        if end < start:
            raise ValueError("Holiday query range is reversed.")
        if end == start:
            return ()
        records = tuple(
            h
            for year in range(start.year, (end - timedelta(days=1)).year + 1)
            if start < end
            for h in generate_holidays(calendar, year, as_of=as_of)
            if start <= h.date < end
        )
    return tuple(
        h
        for h in records
        if not confirmed_only
        or h.status in {CalendarStatus.CONFIRMED, CalendarStatus.REVISED}
    )


def get_holiday_names(calendar, day, **kwargs):
    records = get_holidays(calendar, day, **kwargs)
    return (
        () if any(h.is_working_day for h in records) else tuple(h.name for h in records)
    )


def is_holiday(calendar, day, **kwargs):
    records = get_holidays(calendar, day, **kwargs)
    return (
        bool(records)
        and not any(h.is_working_day for h in records)
        and any(not h.is_half_day for h in records)
    )


def compare_holiday_calendars(left, right, start, end, *, as_of=None):
    """Compare closure dates without merging calendar identities or purposes."""

    def dates(calendar):
        records = get_holidays(calendar, start, end, as_of=as_of)
        return frozenset(
            h.date for h in records if not h.is_working_day and not h.is_half_day
        ) - frozenset(h.date for h in records if h.is_working_day)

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
    for year in (
        range(start.year, (end - timedelta(days=1)).year + 1) if start < end else ()
    ):
        try:
            records.extend(
                h
                for h in generate_holidays(calendar, year, as_of=as_of)
                if start <= h.date < end
            )
        except HolidayDataUnavailableError:
            missing.append(year)
    confirmed = sum(
        h.status in {CalendarStatus.CONFIRMED, CalendarStatus.REVISED} for h in records
    )
    provenance = calendar.provenance
    published = (
        None
        if provenance is None or provenance.published_at is None
        else provenance.published_at.value
    )
    cutoff = None if as_of is None else _instant(as_of)
    authoritative = _authoritative(provenance, calendar, published, cutoff)
    whole = (
        not missing
        and start >= calendar.valid_from
        and last <= calendar.valid_to
        and authoritative
        and calendar.confirmed_until is not None
        and last <= calendar.confirmed_until
        and confirmed == len(records)
    )
    return HolidayCoverage(
        interval,
        not missing and start >= calendar.valid_from and last <= calendar.valid_to,
        bool(whole),
        confirmed,
        len(records) - confirmed,
        tuple(missing),
    )


class HolidaySearchError(HolidayError, ValueError):
    """A holiday search exhausted its explicit calendar-day bound."""


def _context(calendar, as_of):
    source = getattr(calendar, "definition", calendar)
    if not isinstance(source, HolidayCalendar):
        raise TypeError(
            "Holiday operations require HolidayCalendar or a pinned view of one."
        )
    pinned = getattr(calendar, "as_of", None)
    cutoff = None if as_of is None else _instant(as_of)
    if pinned is not None:
        pinned = _instant(pinned)
        if cutoff is not None and cutoff != pinned:
            raise ValueError(
                "Holiday query cutoff conflicts with its calendar snapshot."
            )
        cutoff = pinned
    return source, cutoff


def _check_date(calendar, day):
    day = _day(day)
    if not calendar.valid_from <= day <= calendar.valid_to:
        raise HolidayDataUnavailableError(
            "Requested date is outside holiday-calendar coverage."
        )
    return day


def get_holidays_for_date(calendar, day, *, as_of=None):
    """All active labels observed on a date, including partial/working-day records."""
    source, cutoff = _context(calendar, as_of)
    return get_holidays(source, _check_date(source, day), as_of=cutoff)


def get_holidays_between(calendar, start, end=None, *, as_of=None):
    """Observed records in [start,end); no nominal dates are silently substituted."""
    source, cutoff = _context(calendar, as_of)
    if isinstance(start, DateRange):
        if end is not None:
            raise TypeError("DateRange already supplies both endpoints.")
        start, end = start.start, start.end
    span = DateRange(_day(start), _day(end))
    if not span.is_empty():
        _check_date(source, span.start)
        _check_date(source, date.fromordinal(span.end.toordinal() - 1))
    return get_holidays(source, span, as_of=cutoff)


def _nominal_year(calendar, year, cutoff):
    """Nominal-presence records only; their temporary dates are never public outputs."""
    records = []
    for rule in calendar.rules:
        if rule.jurisdiction is not None and rule.jurisdiction != calendar.jurisdiction:
            continue
        provenance = (
            rule.provenance
            or calendar.provenance
            or CalendarProvenance(
                "Unspecified holiday rule", status=CalendarStatus.PROJECTED
            )
        )
        published = (
            None if provenance.published_at is None else provenance.published_at.value
        )
        status = (
            CalendarStatus.CONFIRMED
            if _authoritative(provenance, calendar, published, cutoff)
            and rule.kind not in {"lunar", "observational", "announced"}
            else CalendarStatus.PROJECTED
        )
        seeds = (
            range(max(1583, year - 2), min(9999, year + 2) + 1)
            if rule.easter_offset is not None
            else range(max(1583, year - (rule.length > 1)), year + 1)
        )
        for seed in seeds:
            for day in _nominal_dates(rule, seed):
                if day.year == year:
                    records.append(
                        Holiday(
                            name=rule.name,
                            holiday_id=rule.holiday_id,
                            nominal_date=day,
                            observed_date=day,
                            calendar_id=calendar.calendar_id,
                            calendar_type=calendar.calendar_type,
                            jurisdiction=calendar.jurisdiction,
                            holiday_type=rule.holiday_type,
                            status=status,
                            published_at=published,
                            provenance=provenance,
                            is_working_day=rule.kind == "working_day",
                        )
                    )
    return tuple(
        record
        for record in apply_holiday_overrides(records, calendar, as_of=cutoff)
        if record.nominal_date.year == year
    )


def is_nominal_holiday(calendar, day, *, as_of=None):
    source, cutoff = _context(calendar, as_of)
    day = _check_date(source, day)
    records = tuple(
        record
        for record in _nominal_year(source, day.year, cutoff)
        if record.nominal_date == day
    )
    return any(not record.is_working_day for record in records) and not any(
        record.is_working_day for record in records
    )


def is_observed_holiday(calendar, day, *, as_of=None, include_partial=True):
    if type(include_partial) is not bool:
        raise TypeError("include_partial must be a bool.")
    records = get_holidays_for_date(calendar, day, as_of=as_of)
    return not any(record.is_working_day for record in records) and any(
        include_partial or not record.is_half_day for record in records
    )


def is_substitute_holiday(calendar, day, *, as_of=None):
    records = get_holidays_for_date(calendar, day, as_of=as_of)
    return not any(record.is_working_day for record in records) and any(
        record.nominal_date != record.observed_date for record in records
    )


def is_exceptional_holiday(calendar, day, *, as_of=None):
    """One-off, election/emergency or separately announced non-recurring closures."""
    source, cutoff = _context(calendar, as_of)
    records = get_holidays_for_date(source, day, as_of=cutoff)
    kinds = {rule.holiday_id: rule.kind for rule in source.rules}
    return not any(record.is_working_day for record in records) and any(
        record.holiday_type in (HolidayType.EMERGENCY, HolidayType.ELECTION)
        or kinds.get(record.holiday_id) in ("one_off", "emergency", "election")
        or record.holiday_id not in kinds
        for record in records
    )


def _holiday_dates(calendar, start, end, *, basis, as_of=None, include_partial=True):
    source, cutoff = _context(calendar, as_of)
    span = DateRange(_day(start), _day(end))
    if basis not in ("observed", "nominal") or type(include_partial) is not bool:
        raise ValueError(
            "Select observed/nominal holiday basis and boolean partial-day policy."
        )
    if span.is_empty():
        return ()
    _check_date(source, span.start)
    _check_date(source, date.fromordinal(span.end.toordinal() - 1))
    records = (
        get_holidays_between(source, span, as_of=cutoff)
        if basis == "observed"
        else tuple(
            record
            for year in range(
                start.year, date.fromordinal(end.toordinal() - 1).year + 1
            )
            for record in _nominal_year(source, year, cutoff)
        )
    )
    groups = {}
    for record in records:
        day = record.observed_date if basis == "observed" else record.nominal_date
        if start <= day < end:
            groups.setdefault(day, []).append(record)
    return tuple(
        sorted(
            day
            for day, labels in groups.items()
            if not any(record.is_working_day for record in labels)
            and any(include_partial or not record.is_half_day for record in labels)
        )
    )


def count_holidays(
    calendar, start, end, *, basis="observed", as_of=None, include_partial=True
):
    """Count distinct holiday dates, not overlapping holiday labels, in [start,end)."""
    return len(
        _holiday_dates(
            calendar,
            start,
            end,
            basis=basis,
            as_of=as_of,
            include_partial=include_partial,
        )
    )


def count_observed_holidays(calendar, start, end, **options):
    return count_holidays(calendar, start, end, basis="observed", **options)


def _holiday_search(
    calendar, day, direction, include_start, limit, as_of, return_records
):
    source, cutoff = _context(calendar, as_of)
    _check_date(source, day)
    limit = _integer(limit, 1, 3660)
    if type(include_start) is not bool or type(return_records) is not bool:
        raise TypeError("Holiday search flags must be bools.")
    cache = {}
    for offset in range(0 if include_start else 1, limit + 1):
        ordinal = day.toordinal() + direction * offset
        if not date.min.toordinal() <= ordinal <= date.max.toordinal():
            break
        candidate = _check_date(source, date.fromordinal(ordinal))
        if candidate.year not in cache:
            cache[candidate.year] = get_holidays(source, candidate.year, as_of=cutoff)
        records = tuple(
            record
            for record in cache[candidate.year]
            if record.observed_date == candidate
        )
        if records and not any(record.is_working_day for record in records):
            return records if return_records else candidate
    raise HolidaySearchError(
        "No holiday found within the explicit calendar-day search bound."
    )


def next_holiday(
    calendar,
    day,
    *,
    include_start=False,
    max_search_days=366,
    as_of=None,
    return_records=False,
):
    return _holiday_search(
        calendar, day, 1, include_start, max_search_days, as_of, return_records
    )


def previous_holiday(
    calendar,
    day,
    *,
    include_start=False,
    max_search_days=366,
    as_of=None,
    return_records=False,
):
    return _holiday_search(
        calendar, day, -1, include_start, max_search_days, as_of, return_records
    )


def get_holiday_periods(
    calendar, start, end, *, basis="observed", as_of=None, include_partial=True
):
    """Maximal half-open runs of actual holiday dates; ordinary weekends do not bridge gaps."""
    dates = _holiday_dates(
        calendar, start, end, basis=basis, as_of=as_of, include_partial=include_partial
    )
    output = []
    for day in dates:
        upper = date.fromordinal(
            day.toordinal() + 1
        )  # day < caller's representable exclusive end.
        if output and output[-1].end == day:
            output[-1] = DateRange(output[-1].start, upper)
        else:
            output.append(DateRange(day, upper))
    return tuple(output)


def get_consecutive_holidays(
    calendar,
    day,
    *,
    as_of=None,
    max_search_days=366,
    clip_to_coverage=False,
    include_partial=True,
):
    """All observed labels in the contiguous holiday run containing day.

    Coverage edges raise unless explicit clipping is requested. Natural Python
    date bounds terminate the representable domain without inventing a date.
    """
    source, cutoff = _context(calendar, as_of)
    limit = _integer(max_search_days, 1, 3660)
    if type(clip_to_coverage) is not bool or type(include_partial) is not bool:
        raise TypeError("Holiday run policies must be bools.")

    def selected(day):
        labels = get_holidays_for_date(source, day, as_of=cutoff)
        return (
            ()
            if any(record.is_working_day for record in labels)
            else tuple(
                record for record in labels if include_partial or not record.is_half_day
            )
        )

    initial = selected(day)
    if not initial or any(record.is_working_day for record in initial):
        return ()
    records = list(initial)
    for direction in (-1, 1):
        for offset in range(1, limit + 1):
            ordinal = day.toordinal() + direction * offset
            if not date.min.toordinal() <= ordinal <= date.max.toordinal():
                break
            candidate = date.fromordinal(ordinal)
            if (
                not source.valid_from <= candidate <= source.valid_to
                and clip_to_coverage
            ):
                break
            found = selected(candidate)
            if not found or any(record.is_working_day for record in found):
                break
            records.extend(found)
        else:
            raise HolidaySearchError(
                "Consecutive holiday run exceeds the search bound."
            )
    return tuple(
        sorted(records, key=lambda record: (record.observed_date, record.holiday_id))
    )


def apply_substitution(
    day,
    algorithm="next_available_working_day",
    *,
    weekmask=WeekMask.MON_FRI,
    occupied=(),
    max_search_days=366,
    tie_break="following",
    custom=None,
    official=None,
    calendar=None,
    as_of=None,
):
    """Resolve an explicit substitution algorithm without assigning jurisdiction defaults.

    weekday algorithms ignore occupied holidays; available-working-day algorithms
    skip them. Monday substitution means weekend->Monday; Friday substitution
    means Saturday->Friday. Official replacements require a trusted versioned
    publication and are preserved verbatim, even when they overlap another label.
    """
    day = _day(day)
    algorithms = {
        "none": HolidayObservance.NONE,
        "following_weekday": HolidayObservance.FOLLOWING,
        "preceding_weekday": HolidayObservance.PRECEDING,
        "nearest_weekday": HolidayObservance.NEAREST,
        "monday_substitution": HolidayObservance.MONDAY_IF_WEEKEND,
        "friday_substitution": HolidayObservance.FRIDAY_IF_SATURDAY,
        "next_available_working_day": HolidayObservance.SUBSTITUTE_WORKDAY,
        "previous_available_working_day": HolidayObservance.PRECEDING,
        "custom": HolidayObservance.CUSTOM,
    }
    if algorithm == "official":
        source, cutoff = _context(calendar, as_of)
        if not isinstance(official, Holiday):
            raise TypeError(
                "Official substitution requires the published Holiday record."
            )
        _validate_scope(official, source)
        if (
            official.nominal_date != day
            or official.is_working_day
            or official.status not in (CalendarStatus.CONFIRMED, CalendarStatus.REVISED)
            or not _authoritative(
                official.provenance, source, official.published_at, cutoff
            )
        ):
            raise HolidayDataUnavailableError(
                "Official replacement is not authoritative/available under the selected publication cutoff."
            )
        return _check_date(source, official.observed_date)
    if algorithm not in algorithms or official is not None:
        raise ValueError("Unknown substitution algorithm or misplaced official record.")
    if custom is not None and algorithm != "custom":
        raise ValueError("Custom callback applies only to custom substitution.")
    blocked = (
        occupied
        if algorithm
        in ("next_available_working_day", "previous_available_working_day", "custom")
        else ()
    )
    return apply_observance(
        day,
        algorithms[algorithm],
        weekmask=weekmask,
        occupied=blocked,
        max_search_days=max_search_days,
        custom=custom,
        tie_break=tie_break,
    )


@dataclass(frozen=True, slots=True)
class HolidayDayEffect:
    day: date
    before_eligible: bool
    after_eligible: bool
    affects_eligibility: bool
    holidays: tuple[Holiday, ...]
    method: str
    is_projected: bool
    baseline_session: object = None
    actual_session: object = None

    def __post_init__(self):
        _day(self.day)
        for field in (
            "before_eligible",
            "after_eligible",
            "affects_eligibility",
            "is_projected",
        ):
            if type(getattr(self, field)) is not bool:
                raise TypeError(f"{field} must be a bool.")
        records = tuple(self.holidays)
        if any(
            not isinstance(record, Holiday) or record.observed_date != self.day
            for record in records
        ):
            raise ValueError(
                "Holiday effects require records observed on the calculation date."
            )
        object.__setattr__(self, "holidays", records)
        if not isinstance(self.method, str) or not self.method.strip():
            raise ValueError("Holiday effects require a calculation method.")
        if self.affects_eligibility and self.before_eligible == self.after_eligible:
            raise ValueError(
                "An eligibility effect requires a changed eligibility result."
            )


def holiday_affects_business_day(
    calendar, day, *, baseline_calendar=None, as_of=None, return_details=False
):
    """Does this holiday layer change baseline eligibility? Half days remain eligible.

    The optional baseline must exclude this holiday layer. With no baseline,
    only the holiday calendar's recurring weekmask supplies normal eligibility.
    Explicit working-day publications can reopen a normally closed date.
    """
    source, cutoff = _context(calendar, as_of)
    records = get_holidays_for_date(source, day, as_of=cutoff)
    if type(return_details) is not bool:
        raise TypeError("return_details must be a bool.")
    baseline = (
        BusinessDayCalendar(weekmask=source.weekmask)
        if baseline_calendar is None
        else baseline_calendar
    )
    from .adjustments import _Context

    context = _Context(day, calendar=baseline, as_of=cutoff)
    before = context.eligible(day)
    closure = (
        bool(records)
        and not any(record.is_working_day for record in records)
        and any(not record.is_half_day for record in records)
    )
    after = any(record.is_working_day for record in records) or before and not closure
    result = HolidayDayEffect(
        day,
        before,
        after,
        before != after,
        records,
        "business_holiday_layer",
        any(
            record.status in (CalendarStatus.PROJECTED, CalendarStatus.PROVISIONAL)
            for record in records
        ),
    )
    return result if return_details else result.affects_eligibility


def holiday_affects_trading_day(
    calendar,
    day,
    *,
    trading_calendar,
    baseline_calendar,
    as_of=None,
    policy=None,
    return_details=False,
):
    """Compare product sessions with an explicit holiday-free counterfactual.

    The caller supplies the same product calendar with/without the holiday
    amendment. A public/business holiday alone never implies a trading closure;
    shortened sessions still qualify when permitted trading remains.
    """
    from .trading_days import qualify_trading_day

    if type(return_details) is not bool:
        raise TypeError("return_details must be a bool.")
    source, cutoff = _context(calendar, as_of)
    records = get_holidays_for_date(source, day, as_of=cutoff)
    if getattr(trading_calendar, "calendar_id", None) != getattr(
        baseline_calendar, "calendar_id", None
    ):
        raise InvalidHolidayRuleError(
            "Trading holiday comparisons require the same product identity."
        )
    before = qualify_trading_day(day, baseline_calendar, policy=policy, as_of=cutoff)
    actual = qualify_trading_day(day, trading_calendar, policy=policy, as_of=cutoff)
    active = bool(records)
    result = HolidayDayEffect(
        day,
        before.eligible,
        actual.eligible,
        active and before.eligible != actual.eligible,
        records,
        "caller_supplied_product_counterfactual",
        before.is_projected
        or actual.is_projected
        or any(
            record.status in (CalendarStatus.PROJECTED, CalendarStatus.PROVISIONAL)
            for record in records
        ),
        before.session,
        actual.session,
    )
    return (
        result
        if return_details
        or policy is not None
        and (policy.allow_projected or policy.missing_data != "raise")
        else result.affects_eligibility
    )


__all__ = [
    "Holiday",
    "HolidayCalendar",
    "HolidayCalendarView",
    "HolidayCoverage",
    "HolidayDayEffect",
    "HolidayObservance",
    "HolidayRule",
    "HolidaySearchError",
    "apply_holiday_overrides",
    "apply_observance",
    "apply_substitution",
    "compare_holiday_calendars",
    "count_holidays",
    "count_observed_holidays",
    "easter_date",
    "generate_holidays",
    "get_consecutive_holidays",
    "get_holiday_names",
    "get_holiday_periods",
    "get_holidays",
    "get_holidays_between",
    "get_holidays_for_date",
    "holiday_affects_business_day",
    "holiday_affects_trading_day",
    "holiday_coverage",
    "is_exceptional_holiday",
    "is_holiday",
    "is_nominal_holiday",
    "is_observed_holiday",
    "is_substitute_holiday",
    "next_holiday",
    "previous_holiday",
    "register_holiday_rule",
    "resolve_holiday_collisions",
    "resolve_substitute_holidays",
    "validate_holiday_rule",
]

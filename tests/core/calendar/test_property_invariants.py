"""Property-based invariants from Section 11.5 across calendar, delivery, batch and replay."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from commodex.core import calendar as cal
from commodex.core.calendar.adjustments import adjust_date
from commodex.core.calendar.batch import is_business_day_batch
from commodex.core.calendar.business_days import BusinessDayCalendar, is_business_day
from commodex.core.calendar.cache import CacheKey, ScheduleCache
from commodex.core.calendar.composite_calendars import (
    CalendarComponent,
    CalendarDateBasis,
    CompositeCalendar,
)
from commodex.core.calendar.contract_cycles import (
    generate_contract_months,
    get_contract_cycle,
)
from commodex.core.calendar.enums import (
    CalendarCombination,
    CalendarStatus,
    CalendarType,
)
from commodex.core.calendar.reference import (
    ReferenceLedger,
    ReferenceRecord,
    ReferenceSource,
)
from commodex.core.calendar.serialisation import dumps, loads
from commodex.core.calendar.sessions import (
    SessionCalendar,
    SessionSchedule,
    SessionTemplate,
)
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarProvenance,
    DateRange,
    HolidayRule,
    UTCTimestamp,
    WeekMask,
    YearMonth,
)

DATES = st.dates(min_value=date(2005, 1, 1), max_value=date(2040, 12, 31))
DEFAULT_CAL = BusinessDayCalendar()
KNOWN = UTCTimestamp(datetime(2026, 1, 1, tzinfo=UTC))


@settings(max_examples=40)
@given(
    DATES,
    st.sampled_from(
        ["following", "preceding", "modified_following", "modified_preceding"]
    ),
)
def test_business_day_adjustment_is_eligible_and_idempotent(
    day: date, algorithm: str
) -> None:
    adjusted = adjust_date(day, algorithm, calendar=DEFAULT_CAL)
    assert DEFAULT_CAL.is_business_day(adjusted)
    assert adjust_date(adjusted, algorithm, calendar=DEFAULT_CAL) == adjusted


@settings(max_examples=25)
@given(st.lists(DATES, min_size=1, max_size=15))
def test_batch_is_equivalent_to_scalar_business_days(days: list[date]) -> None:
    scalar = [DEFAULT_CAL.is_business_day(d) for d in days]
    batch_result = is_business_day_batch(days, DEFAULT_CAL)
    assert batch_result == scalar


@settings(max_examples=25)
@given(DATES)
def test_session_intervals_are_ordered_and_have_unique_ids(day: date) -> None:
    template = SessionTemplate(
        "REG", time(9, 0), time(17, 30), applicable_weekdays=WeekMask.ALL_DAYS
    )
    schedule = SessionSchedule(
        (template,),
        provenance=CalendarProvenance(
            "Synthetic", published_at=KNOWN, status=CalendarStatus.CONFIRMED
        ),
    )
    ses_cal = SessionCalendar(
        "CAL.SES",
        "Europe/London",
        (schedule,),
        business_calendar=BusinessDayCalendar(WeekMask.ALL_DAYS),
    )
    session = ses_cal.session_for_date(day, as_of=KNOWN)
    assert session.intervals
    assert all(iv.start < iv.end for iv in session.intervals)
    assert all(
        a.end <= b.start for a, b in zip(session.intervals, session.intervals[1:])
    )


@settings(max_examples=20)
@given(DATES)
def test_power_delivery_partition_reconstructs_parent_hours(day: date) -> None:
    from commodex.core.calendar.physical import (
        gb_settlement_convention,
        resolve_power_delivery,
    )

    convention = gb_settlement_convention(
        published_at=KNOWN, recorded_at=KNOWN, effective_from=date(2000, 1, 1)
    )
    ctx = cal.PricingPeriodContext(
        reference_timestamp=KNOWN,
        as_of=KNOWN,
        period_profile=cal.PricingPeriodProfile(
            "PROP", "UTC", published_at=KNOWN, recorded_at=KNOWN
        ),
        strict=False,
    )
    schedule = resolve_power_delivery(day.isoformat(), convention, context=ctx)
    assert sum(Decimal(i.hours) for i in schedule.intervals) == schedule.hours


@settings(max_examples=20)
@given(
    st.integers(min_value=2000, max_value=2050), st.integers(min_value=1, max_value=12)
)
def test_serialisation_and_cycle_ordering_roundtrip(year: int, month: int) -> None:
    ym = YearMonth(year, month)
    assert loads(dumps(ym)) == ym
    cycle = get_contract_cycle("CBOT.CORN.ZC")
    months = generate_contract_months(cycle, count=8, start=date(year, month, 1))
    assert months == tuple(sorted(months))


@settings(max_examples=25)
@given(DATES)
def test_composite_intersection_and_union_match_components(day: date) -> None:
    london_hol = CalendarDefinition(
        "CAL.LON",
        "London",
        CalendarType.BUSINESS,
        "UTC",
        WeekMask.MON_FRI,
        (HolidayRule("NewYear", month=1, day=1),),
        (),
        (),
        date(2000, 1, 1),
        None,
        "1",
        CalendarProvenance(
            "Synth", published_at=KNOWN, status=CalendarStatus.CONFIRMED
        ),
    )
    ny_hol = CalendarDefinition(
        "CAL.NY",
        "NY",
        CalendarType.BUSINESS,
        "UTC",
        WeekMask.MON_FRI,
        (HolidayRule("Xmas", month=12, day=25),),
        (),
        (),
        date(2000, 1, 1),
        None,
        "1",
        CalendarProvenance(
            "Synth", published_at=KNOWN, status=CalendarStatus.CONFIRMED
        ),
    )
    comps = (
        CalendarComponent("CAL.LON", "1", london_hol),
        CalendarComponent("CAL.NY", "1", ny_hol),
    )
    basis = CalendarDateBasis("UTC")
    inter = CompositeCalendar(
        "COMP.INT", comps, basis, operation=CalendarCombination.INTERSECTION
    )
    union = CompositeCalendar(
        "COMP.UNI", comps, basis, operation=CalendarCombination.UNION
    )
    b1 = is_business_day(day, london_hol)
    b2 = is_business_day(day, ny_hol)
    assert inter.is_business_day(day) == (b1 and b2)
    assert union.is_business_day(day) == (b1 or b2)


@settings(max_examples=20)
@given(DATES)
def test_historical_lookup_cannot_see_future_published_amendment(day: date) -> None:
    early_pub = UTCTimestamp(datetime(2020, 1, 1, tzinfo=UTC))
    future_pub = UTCTimestamp(datetime(2030, 1, 1, tzinfo=UTC))
    base_rec = ReferenceRecord(
        "R.BASE",
        "PROP.HIST",
        "operational_market",
        "1",
        "calendar_date",
        date(2000, 1, 1),
        None,
        early_pub,
        early_pub,
        ReferenceSource("SRC", "Example", "Base"),
        {"flag": "v1"},
        "confirmed",
        "unverified",
    )
    future_rec = ReferenceRecord(
        "R.FUT",
        "PROP.HIST",
        "operational_market",
        "2",
        "calendar_date",
        date(2000, 1, 1),
        None,
        future_pub,
        future_pub,
        ReferenceSource("SRC", "Example", "Amendment"),
        {"flag": "v2"},
        "confirmed",
        "unverified",
        supersedes=("R.BASE",),
    )
    ledger_early = ReferenceLedger((base_rec,))
    ledger_both = ReferenceLedger((base_rec, future_rec))
    cutoff = UTCTimestamp(datetime(2026, 6, 1, tzinfo=UTC))
    r1 = ledger_early.lookup(
        "PROP.HIST", applicability={"calendar_date": day}, as_of=cutoff
    )
    r2 = ledger_both.lookup(
        "PROP.HIST", applicability={"calendar_date": day}, as_of=cutoff
    )
    assert r1.value == r2.value == {"flag": "v1"}


def test_cache_and_uncached_business_day_lookup_agree() -> None:
    cache = ScheduleCache(max_entries=16)
    day = date(2027, 1, 4)
    key = CacheKey(
        "CAL.TEST",
        "1",
        "iana",
        DateRange(day, day + timedelta(days=1)),
        "strict",
        KNOWN.value,
        "a" * 64,
    )
    uncached = DEFAULT_CAL.is_business_day(day)
    cached_first = cache.get_or_compute(key, lambda: DEFAULT_CAL.is_business_day(day))
    cached_second = cache.get_or_compute(key, lambda: False)
    assert uncached is cached_first is cached_second is True
    cache.clear_cache()

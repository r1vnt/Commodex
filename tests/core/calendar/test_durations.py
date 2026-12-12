"""Duration bases remain explicit across DST, date labels, sessions and products."""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal as D
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from commodex.core.calendar import durations as d
from commodex.core.calendar.enums import DurationBasis as B
from commodex.core.calendar.enums import SessionState as S
from commodex.core.calendar.exceptions import (
    IncompatibleIntervalError,
    InvalidDurationError,
    NaiveDatetimeError,
    SessionDataUnavailableError,
)
from commodex.core.calendar.timezones import local_day_bounds, localise
from commodex.core.calendar.types import (
    DateRange,
    DeliveryPeriod,
    FixingDate,
    IntervalSet,
    LocalTimestamp,
    PricingPeriod,
    SessionInterval,
    TimeInterval,
    TradeDate,
    TradingSession,
    UTCTimestamp,
    WeekMask,
    YearMonth,
    YearQuarter,
)

T = datetime(2026, 1, 5, tzinfo=UTC)
DATES = DateRange(date(2026, 1, 5), date(2026, 1, 12))


def window(a=0, b=24):
    return TimeInterval(T + timedelta(hours=a), T + timedelta(hours=b))


def session():
    # Assigned Monday session starts on Sunday night and excludes an auction,
    # a lunch break and a maintenance segment from ordinary trading time.
    intervals = tuple(
        SessionInterval(
            UTCTimestamp(T + timedelta(hours=a)),
            UTCTimestamp(T + timedelta(hours=b)),
            state=state,
        )
        for a, b, state in [
            (-2, 0, S.TRADING),
            (0, 1, S.AUCTION),
            (1, 3, S.TRADING),
            (3, 4, S.BREAK),
            (4, 5, S.TRADING),
            (5, 6, S.MAINTENANCE),
        ]
    )
    return TradingSession(TradeDate(T.date()), "synthetic", intervals)


@pytest.mark.parametrize(
    "function,factor",
    [(d.elapsed_seconds, D(1)), (d.elapsed_minutes, D(60)), (d.elapsed_hours, D(3600))],
)
def test_elapsed_numeric_boundaries_use_integer_microseconds(function, factor):
    a = datetime(1, 1, 1, tzinfo=UTC)
    b = datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=UTC)
    delta = b - a
    micros = (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds
    assert function(a, b) == D(micros) / (D(1_000_000) * factor)
    assert function(a, a) == 0
    assert isinstance(function(a, b, as_decimal=False), float)
    assert function(TimeInterval(a, b)) == function(a, b)
    with pytest.raises(TypeError):
        function(a, b, as_decimal="yes")


@settings(max_examples=50, deadline=None)
@given(micros=st.integers(0, 10**14))
def test_elapsed_subdivision_adds_without_intermediate_rounding(micros):
    end = T + timedelta(microseconds=micros)
    middle = T + timedelta(microseconds=micros // 2)
    assert d.elapsed_duration(T, middle) + d.elapsed_duration(middle, end) == timedelta(
        microseconds=micros
    )
    assert d.elapsed_seconds(T, end) == D(micros) / D(1_000_000)


@pytest.mark.parametrize(
    "day,elapsed", [(date(2026, 3, 29), 23), (date(2026, 10, 25), 25)]
)
def test_elapsed_wall_and_gregorian_day_measures_are_distinct(day, elapsed):
    zone = ZoneInfo("Europe/London")
    a, b = (
        datetime.combine(day, time(), zone),
        datetime.combine(day + timedelta(days=1), time(), zone),
    )
    assert d.elapsed_hours(a, b) == elapsed
    assert d.wall_clock_hours(a, b) == 24
    assert d.wall_clock_hours(TimeInterval(a, b), tz=zone) == 24
    assert d.calendar_day_count(day, day + timedelta(days=1)) == 1
    assert d.duration(TimeInterval(a, b), basis=B.WALL_CLOCK_TIME, tz=zone) == 24


def test_repeated_hour_wall_difference_can_be_negative_while_elapsed_is_positive():
    zone = ZoneInfo("Europe/London")
    a = datetime(2026, 10, 25, 1, 45, tzinfo=zone, fold=0)
    b = datetime(2026, 10, 25, 1, 15, tzinfo=zone, fold=1)
    assert d.elapsed_minutes(a, b) == 30
    assert d.wall_clock_hours(a, b) == D("-.5")
    assert d.wall_clock_duration(a, b) == timedelta(minutes=-30)
    assert d.wall_clock_hours(a.replace(tzinfo=None), b.replace(tzinfo=None)) == D(
        "-.5"
    )
    assert d.wall_clock_hours(
        LocalTimestamp(a.replace(tzinfo=None), "Europe/London"),
        LocalTimestamp(b.replace(tzinfo=None), "Europe/London", fold=1),
    ) == D("-.5")


def test_wall_clock_requires_explicit_zone_when_endpoints_have_different_zones():
    a, b = T, (T + timedelta(hours=2)).astimezone(ZoneInfo("Europe/Berlin"))
    with pytest.raises(ValueError, match="different timezones"):
        d.wall_clock_hours(a, b)
    assert d.wall_clock_hours(a, b, tz="UTC") == 2
    for x, y in [
        (T.replace(tzinfo=None), T.replace(tzinfo=None)),
        (
            LocalTimestamp(T.replace(tzinfo=None), "UTC"),
            LocalTimestamp(T.replace(tzinfo=None), "UTC"),
        ),
    ]:
        with pytest.raises(ValueError):
            d.wall_clock_hours(x, y, tz="UTC")
    with pytest.raises(ValueError):
        d.wall_clock_hours(
            LocalTimestamp(T.replace(tzinfo=None), "UTC"),
            LocalTimestamp(T.replace(tzinfo=None), "Europe/London"),
        )
    assert d.wall_clock_hours(window()) == 24


def test_elapsed_unions_remove_double_counting_and_preserve_gaps():
    union = IntervalSet([window(0, 3), window(1, 5), window(7, 9)])
    assert d.elapsed_duration(union) == timedelta(hours=7)
    assert d.elapsed_duration(IntervalSet()) == timedelta()
    assert d.overlap_duration(union, window(4, 8)) == timedelta(hours=2)
    assert d.overlap_duration(window(), window(30, 40)) == timedelta()
    for cutoff, expected in [(-1, 7), (2, 5), (6, 2), (9, 0), (10, 0)]:
        assert d.remaining_duration(union, T + timedelta(hours=cutoff)) == timedelta(
            hours=expected
        )
    assert d.remaining_duration(
        window(), T, eligible=[window(1, 3), window(2, 4)]
    ) == timedelta(hours=3)


def test_day_predicates_keep_trading_settlement_delivery_and_pricing_isolated():
    calendar = SimpleNamespace(
        is_business_day=lambda x: x.weekday() < 5,
        is_trading_day=lambda x: x.weekday() in {0, 2, 4},
        is_settlement_day=lambda x: x.weekday() in {1, 3},
        is_delivery_day=lambda x: True,
        is_pricing_day=lambda x: x.weekday() == 4,
    )
    assert d.calendar_day_count(DATES) == 7
    assert d.business_day_count(DATES) == 5
    assert (
        d.business_day_count(DATES, calendar=calendar, holidays=[date(2026, 1, 5)]) == 4
    )
    assert d.business_day_count(DATES, weekmask=WeekMask.ALL_DAYS) == 7
    for function, expected in [
        (d.trading_day_count, 3),
        (d.settlement_day_count, 2),
        (d.delivery_day_count, 7),
        (d.pricing_day_count, 1),
    ]:
        assert function(DATES, calendar=calendar) == expected
        assert (
            function(DATES.start, DATES.end, calendar=lambda day: day.weekday() == 0)
            == 1
        )
    labels = IntervalSet([DATES, DateRange(date(2026, 1, 7), date(2026, 1, 13))])
    assert d.calendar_day_count(labels) == 8
    with pytest.raises(TypeError, match="is_trading_day"):
        d.trading_day_count(
            DATES, calendar=SimpleNamespace(is_business_day=lambda x: True)
        )

    class CallableCalendar:
        def __call__(self, day):
            return True

        def is_trading_day(self, day):
            return False

    assert d.trading_day_count(DATES, calendar=CallableCalendar()) == 0


def test_materialised_fixings_and_delivery_labels_are_counted_directly():
    fixings = (FixingDate(date(2026, 1, 5)), FixingDate(date(2026, 1, 9)))
    period = PricingPeriod(DATES, "synthetic", fixings)
    assert d.pricing_day_count(period) == 2
    assert d.duration(period, basis="pricing_days") == 2
    assert d.pricing_day_count(PricingPeriod(DATES, "synthetic")) == 0
    with pytest.raises(ValueError):
        d.pricing_day_count(period, calendar=lambda day: True)
    delivery = DeliveryPeriod(DATES, timezone="Europe/London")
    assert d.delivery_day_count(delivery, calendar=lambda day: True) == 7


def test_session_time_excludes_nontrading_states_and_clips_partial_overnight_windows():
    trading_session = session()
    calendar = SimpleNamespace(
        is_trading_day=lambda day: day == T.date(),
        session_for_date=lambda day: trading_session,
    )
    assert d.trading_duration(DATES, calendar=calendar) == timedelta(hours=5)
    assert d.trading_duration(DATES.start, DATES.end, calendar=calendar) == timedelta(
        hours=5
    )
    assert d.trading_duration(window(0, 4), sessions=[trading_session]) == timedelta(
        hours=2
    )
    assert d.trading_duration(
        window(0, 4), calendar=calendar, trade_dates=DATES
    ) == timedelta(hours=2)
    assert d.trading_duration(
        window(-3, 8), sessions=[trading_session], states=[S.TRADING, "auction"]
    ) == timedelta(hours=6)
    assert (
        d.trading_duration(window(-3, 8), sessions=[trading_session], states=[])
        == timedelta()
    )
    assert d.trading_duration(
        window(-3, 8), sessions=[trading_session.intervals[0]]
    ) == timedelta(hours=2)
    assert d.trading_duration(
        window(), sessions=[window(1, 3), window(2, 4)]
    ) == timedelta(hours=3)
    assert d.trading_duration(
        IntervalSet([window(1, 2), window(4, 5)]), sessions=[trading_session]
    ) == timedelta(hours=2)


@pytest.mark.parametrize(
    "options",
    [
        {},
        {"calendar": object(), "sessions": []},
        {
            "calendar": SimpleNamespace(
                is_trading_day=lambda day: True, session_for_date=lambda day: None
            )
        },
        {"sessions": [], "trade_dates": DATES},
        {"sessions": [object()]},
    ],
)
def test_invalid_or_ambiguous_session_context_is_rejected(options):
    with pytest.raises((TypeError, ValueError)):
        d.trading_duration(window(), **options)


def test_trading_queries_do_not_suppress_missing_data_or_provider_errors():
    calendar = SimpleNamespace(
        is_trading_day=lambda day: True, session_for_date=lambda day: None
    )
    with pytest.raises(SessionDataUnavailableError):
        d.trading_duration(DATES, calendar=calendar)
    with pytest.raises(ValueError):
        d.trading_duration(DATES, sessions=[])
    with pytest.raises(ValueError):
        d.trading_duration(DATES, calendar=calendar, trade_dates=DATES)

    def fail(day):
        raise RuntimeError("unavailable official session")

    calendar.session_for_date = fail
    with pytest.raises(RuntimeError, match="official session"):
        d.trading_duration(DATES, calendar=calendar)
    calendar.session_for_date = lambda day: session()
    with pytest.raises(InvalidDurationError, match="trade date conflicts"):
        d.trading_duration(
            DateRange(date(2026, 1, 6), date(2026, 1, 7)), calendar=calendar
        )
    with pytest.raises(SessionDataUnavailableError):
        d.trading_duration(window(), sessions=[None])


@pytest.mark.parametrize(
    "day,total", [(date(2026, 3, 29), 23), (date(2026, 10, 25), 25)]
)
def test_delivery_profiles_partition_actual_dst_hours(day, total):
    domain = local_day_bounds(day, "Europe/London")
    peak = TimeInterval(
        localise(datetime.combine(day, time(8)), "Europe/London"),
        localise(datetime.combine(day, time(20)), "Europe/London"),
    )
    base = d.delivery_duration(domain)
    peak_time = d.delivery_duration(domain, profile="peak", peak_intervals=[peak, peak])
    off_peak = d.delivery_duration(domain, profile="off_peak", peak_intervals=peak)
    assert base == timedelta(hours=total)
    assert peak_time == timedelta(hours=12)
    assert peak_time + off_peak == base
    assert d.duration(domain, basis="peak_hours", peak_intervals=peak) == 12
    assert d.duration(domain, basis="off_peak_hours", peak_intervals=peak) == total - 12
    assert d.duration(domain, basis="delivery_hours") == total


def test_delivery_calendar_uses_contract_labels_and_can_clip_observed_window():
    def gas_day(label):
        return local_day_bounds(label, "Europe/Amsterdam", day_start=time(6))

    calendar = SimpleNamespace(
        is_delivery_day=lambda day: day.weekday() < 5,
        delivery_interval_for_date=gas_day,
    )
    assert d.delivery_duration(DATES, calendar=calendar) == timedelta(hours=120)
    assert d.delivery_duration(DATES.start, DATES.end, calendar=calendar) == timedelta(
        hours=120
    )
    assert d.delivery_duration(
        DeliveryPeriod(DATES, timezone="Europe/Amsterdam"), calendar=calendar
    ) == timedelta(hours=120)
    observed = gas_day(DATES.start)
    assert d.delivery_duration(
        observed, calendar=calendar, delivery_dates=DATES
    ) == timedelta(hours=24)
    assert d.delivery_duration(
        window(), intervals=[window(2, 3), window(2, 5)]
    ) == timedelta(hours=3)
    assert d.delivery_duration(
        DeliveryPeriod(local_day_bounds(date(2026, 3, 29), "Europe/London"))
    ) == timedelta(hours=23)


@pytest.mark.parametrize(
    "options",
    [
        {"calendar": object(), "intervals": []},
        {"profile": "regional-guess"},
        {
            "calendar": SimpleNamespace(
                is_delivery_day=lambda day: True,
                delivery_interval_for_date=lambda day: window(),
            )
        },
        {"delivery_dates": DATES},
        {"profile": "peak"},
        {"peak_intervals": []},
        {"intervals": ["wrong"]},
    ],
)
def test_delivery_requires_consistent_contract_metadata(options):
    with pytest.raises((TypeError, ValueError)):
        d.delivery_duration(window(), **options)


def test_delivery_period_profile_is_preserved_and_conflicts_are_rejected():
    period = DeliveryPeriod(window(), profile="peak")
    assert d.delivery_duration(period, peak_intervals=window(8, 20)) == timedelta(
        hours=12
    )
    with pytest.raises(ValueError):
        d.duration(window(), basis=B.PEAK_HOURS, profile="off_peak")
    calendar = SimpleNamespace(
        is_delivery_day=lambda day: True,
        delivery_interval_for_date=lambda day: window(),
    )
    with pytest.raises(ValueError):
        d.delivery_duration(DATES, calendar=calendar, delivery_dates=DATES)
    for profile in ("", "unsupported"):
        with pytest.raises(ValueError):
            d.delivery_duration(window(), profile=profile)
    with pytest.raises(TypeError):
        d.delivery_duration(window(), profile=False)
    assert d.delivery_duration(
        period, profile=" OFF-PEAK ", peak_intervals=window(8, 20)
    ) == timedelta(hours=12)


def test_calendar_relative_period_distances_are_signed_indices_not_year_fractions():
    assert d.month_distance(date(2024, 1, 31), date(2024, 2, 1)) == 1
    assert d.month_distance(YearMonth(2026, 3), YearMonth(2025, 12)) == -3
    assert d.quarter_distance(date(2025, 12, 31), date(2026, 1, 1)) == 1
    assert d.quarter_distance(YearQuarter(2026, 1), YearQuarter(2025, 2)) == -3
    assert d.year_distance(date(2024, 2, 29), date(2025, 2, 28)) == 1
    assert d.year_distance(YearMonth(2026, 1), YearQuarter(2025, 4)) == -1
    assert (
        d.duration(
            DateRange(date(2026, 1, 31), date(2026, 3, 1)), basis="calendar_months"
        )
        == 2
    )
    for a, b in [(T, T), ("2026-01-01", "2026-01-02"), (True, False)]:
        with pytest.raises(TypeError):
            d.year_distance(a, b)
    with pytest.raises(TypeError):
        d.month_distance(YearQuarter(2026, 1), YearQuarter(2026, 2))


def test_weighted_duration_is_an_exact_weighted_sum_without_normalisation():
    spans = [window(0, 2), window(1, 5)]
    weights = [D(".25"), D(".5")]
    assert d.weighted_duration(spans, weights) == D("2.5")
    assert d.weighted_duration(dict(zip(spans, weights))) == D("2.5")
    assert d.weighted_duration(zip(spans, weights), unit="minutes") == 150
    assert (
        d.weighted_duration(zip(spans, weights), unit="seconds", as_decimal=False)
        == 9000.0
    )
    assert d.weighted_duration([]) == 0
    tiny = TimeInterval(T, T + timedelta(microseconds=1))
    assert d.weighted_duration([(tiny, D(".5"))], unit="seconds") == D(".0000005")
    for weight in (D("NaN"), float("inf"), -1):
        with pytest.raises(InvalidDurationError):
            d.weighted_duration([(window(), weight)])
    for weight in (True, "1", object()):
        with pytest.raises(TypeError):
            d.weighted_duration([(window(), weight)])
    with pytest.raises(ValueError):
        d.weighted_duration(spans, [1])
    with pytest.raises(ValueError):
        d.weighted_duration([], unit="financial-years")


@pytest.mark.parametrize("dated", [True, False])
def test_contractual_period_units_preserve_boundaries_and_partial_periods(dated):
    periods = [
        DateRange(date(2026, 1, 1), date(2026, 2, 1)),
        DateRange(date(2026, 2, 1), date(2026, 3, 1)),
    ]
    if dated:
        target = DateRange(date(2026, 1, 1), date(2026, 2, 15))
    else:
        periods = [window(0, 20), window(20, 30)]
        target = window(0, 25)
    assert d.contractual_period_count(target, periods) == D("1.5")
    assert d.duration(target, basis="contractual_periods", periods=periods) == D("1.5")
    assert d.contractual_period_count(target, periods, as_decimal=False) == 1.5
    with pytest.raises(InvalidDurationError, match="overlap"):
        d.contractual_period_count(target, [periods[0], periods[0], periods[1]])
    with pytest.raises(InvalidDurationError, match="entire target"):
        d.contractual_period_count(target, periods[:1])
    with pytest.raises(InvalidDurationError):
        d.contractual_period_count(target, [])
    with pytest.raises(InvalidDurationError):
        d.contractual_period_count(target, [DateRange.empty()])
    with pytest.raises(TypeError):
        d.duration(
            T, T + timedelta(days=1), basis="contractual_periods", periods=periods
        )


def test_generic_duration_dispatches_each_declared_basis_and_rejects_unrelated_options():
    calendar = SimpleNamespace(
        **{
            name: (lambda day: True)
            for name in (
                "is_business_day",
                "is_trading_day",
                "is_settlement_day",
                "is_delivery_day",
                "is_pricing_day",
            )
        }
    )
    for basis in (
        B.CALENDAR_DAYS,
        B.BUSINESS_DAYS,
        B.TRADING_DAYS,
        B.SETTLEMENT_DAYS,
        B.DELIVERY_DAYS,
        B.PRICING_DAYS,
    ):
        options = {} if basis == B.CALENDAR_DAYS else {"calendar": calendar}
        assert d.duration(DATES, basis=basis, **options) == 7
    assert d.duration(window(), basis=B.ELAPSED_TIME) == 24
    for basis in (B.TRADING_TIME, B.TRADING_HOURS):
        assert d.duration(window(), basis=basis, sessions=[window(1, 3)]) == 2
    with pytest.raises(TypeError):
        d.duration(window(), basis="elapsed_time", calendar=calendar)
    with pytest.raises(ValueError):
        d.duration(window(), basis="actual/360")


def test_incompatible_domains_and_naive_instants_cannot_be_silently_coerced():
    with pytest.raises(NaiveDatetimeError):
        d.elapsed_hours(T.replace(tzinfo=None), T)
    with pytest.raises(TypeError):
        d.elapsed_hours(1, 2)
    with pytest.raises(TypeError):
        d.elapsed_duration(object())
    with pytest.raises(IncompatibleIntervalError):
        d.elapsed_duration(IntervalSet([DATES]))
    with pytest.raises(TypeError):
        d.calendar_day_count(T)
    with pytest.raises(IncompatibleIntervalError):
        d.calendar_day_count(IntervalSet([window()]))
    with pytest.raises(TypeError):
        d.delivery_duration(window(), intervals="wrong")
    with pytest.raises(ValueError):
        d.elapsed_duration(T + timedelta(hours=1), T)

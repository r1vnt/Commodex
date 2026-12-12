"""Observed/nominal identity, publication pins, substitution and eligibility layers."""

from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from itertools import permutations

import pytest

from commodex.core.calendar import holidays as h
from commodex.core.calendar.business_days import add_business_days
from commodex.core.calendar.enums import CalendarStatus as S
from commodex.core.calendar.enums import CalendarType as C
from commodex.core.calendar.enums import VerificationStatus as V
from commodex.core.calendar.exceptions import (
    HolidayCollisionError,
    HolidayDataUnavailableError,
    UnconfirmedCalendarError,
)
from commodex.core.calendar.registry import CalendarRegistry
from commodex.core.calendar.sessions import (
    SessionCalendar,
    SessionOverride,
    SessionSchedule,
    SessionTemplate,
)
from commodex.core.calendar.trading_days import TradingDayPolicy, is_trading_day
from commodex.core.calendar.types import (
    CalendarProvenance,
    DateRange,
    Holiday,
    UTCTimestamp,
)

PUB = datetime(2026, 1, 1, tzinfo=UTC)
CHRISTMAS, BOXING = date(2027, 12, 25), date(2027, 12, 26)


def source():
    # Synthetic authority flags exercise trust validation; no real source is asserted.
    return CalendarProvenance(
        "Synthetic publication fixture",
        source_version="test-1",
        authority="fixture",
        published_at=UTCTimestamp(PUB),
        status=S.CONFIRMED,
        verification_status=V.OFFICIAL_REFERENCE_VERIFIED,
    )


def calendar(rules=(), **options):
    return h.HolidayCalendar(
        "HOLIDAY.TEST",
        tuple(rules),
        provenance=source(),
        trusted_authorities=("fixture",),
        confirmed_until=date(2028, 12, 31),
        **options,
    )


def christmas(overlap=False):
    return calendar(
        (
            h.HolidayRule(
                "christmas",
                "Christmas",
                month=12,
                day=25,
                observance="monday_if_weekend",
                provenance=source(),
            ),
            h.HolidayRule(
                "boxing",
                "Boxing",
                month=12,
                day=26,
                observance="monday_if_weekend",
                provenance=source(),
                allow_observed_overlap=overlap,
            ),
        )
    )


def notice(day, *, nominal=None, identifier="notice", **options):
    values = {
        "name": "Synthetic notice",
        "holiday_id": identifier,
        "nominal_date": nominal or day,
        "observed_date": day,
        "calendar_id": "HOLIDAY.TEST",
        "calendar_type": C.PUBLIC,
        "provenance": source(),
        "published_at": PUB,
        "status": S.CONFIRMED,
    }
    values.update(options)
    return Holiday(**values)


def test_requested_christmas_boxing_substitutes_are_distinct_and_stable():
    cal = christmas()
    for rules in permutations(cal.rules):
        records = h.get_holidays_between(
            replace(cal, rules=rules), CHRISTMAS, date(2027, 12, 30)
        )
        assert {(record.nominal_date, record.observed_date) for record in records} == {
            (CHRISTMAS, date(2027, 12, 27)),
            (BOXING, date(2027, 12, 28)),
        }
    assert h.is_nominal_holiday(cal, CHRISTMAS) and h.is_nominal_holiday(cal, BOXING)
    assert not h.is_observed_holiday(cal, CHRISTMAS)
    assert h.is_observed_holiday(cal, date(2027, 12, 27))
    assert h.is_substitute_holiday(cal, date(2027, 12, 28))
    assert not h.is_exceptional_holiday(cal, date(2027, 12, 27))
    assert h.count_observed_holidays(cal, CHRISTMAS, date(2027, 12, 29)) == 2
    assert h.count_holidays(cal, CHRISTMAS, date(2027, 12, 27), basis="nominal") == 2
    assert h.get_holiday_periods(cal, CHRISTMAS, date(2027, 12, 30)) == (
        DateRange(date(2027, 12, 27), date(2027, 12, 29)),
    )


def test_intentional_overlap_keeps_both_labels_but_counts_one_date():
    cal = christmas(overlap=True)
    records = h.get_holidays_for_date(cal, date(2027, 12, 27))
    assert {record.holiday_id for record in records} == {"boxing", "christmas"}
    assert h.count_holidays(cal, CHRISTMAS, date(2027, 12, 30)) == 1
    assert h.count_holidays(cal, CHRISTMAS, date(2027, 12, 30), basis="nominal") == 2


def test_overlap_permission_does_not_displace_a_distinct_label():
    rules = (
        h.HolidayRule(
            "a",
            "Allowed overlap",
            month=12,
            day=25,
            observance="monday_if_weekend",
            allow_observed_overlap=True,
            provenance=source(),
        ),
        h.HolidayRule(
            "z",
            "Distinct label",
            month=12,
            day=25,
            observance="monday_if_weekend",
            provenance=source(),
        ),
    )
    for ordering in permutations(rules):
        labels = h.get_holidays_for_date(calendar(ordering), date(2027, 12, 27))
        assert {record.holiday_id for record in labels} == {"a", "z"}


def test_weekday_substitution_and_available_workday_substitution_differ():
    occupied = (date(2027, 12, 27),)
    assert h.apply_substitution(
        CHRISTMAS, "following_weekday", occupied=occupied
    ) == date(2027, 12, 27)
    assert h.apply_substitution(
        CHRISTMAS, "next_available_working_day", occupied=occupied
    ) == date(2027, 12, 28)
    assert h.apply_substitution(CHRISTMAS, "preceding_weekday") == date(2027, 12, 24)
    assert h.apply_substitution(
        CHRISTMAS, "previous_available_working_day", occupied=(date(2027, 12, 24),)
    ) == date(2027, 12, 23)
    assert h.apply_substitution(CHRISTMAS, "friday_substitution") == date(2027, 12, 24)
    assert h.apply_substitution(BOXING, "monday_substitution") == date(2027, 12, 27)
    day = date(2027, 12, 22)
    assert h.apply_observance(
        day, "nearest", occupied=(day,), tie_break="preceding"
    ) == date(2027, 12, 21)
    assert h.apply_substitution(
        day, "custom", custom=lambda value, mask, blocked: value + timedelta(days=1)
    ) == date(2027, 12, 23)


def test_official_replacements_are_fixed_before_calculated_substitutes():
    fixed = notice(date(2027, 12, 27), nominal=BOXING, identifier="boxing")
    cal = replace(christmas(), notices=(fixed,))
    observed = {
        record.holiday_id: record.observed_date for record in h.get_holidays(cal, 2027)
    }
    assert observed == {"boxing": date(2027, 12, 27), "christmas": date(2027, 12, 28)}
    assert h.apply_substitution(
        BOXING, "official", official=fixed, calendar=cal, occupied=(date(2027, 12, 27),)
    ) == date(2027, 12, 27)
    with pytest.raises(HolidayDataUnavailableError):
        h.apply_substitution(
            BOXING,
            "official",
            official=fixed,
            calendar=cal,
            as_of=PUB - timedelta(days=1),
        )
    with pytest.raises(HolidayDataUnavailableError):
        h.apply_substitution(
            BOXING,
            "official",
            official=replace(fixed, status=S.PROJECTED),
            calendar=cal,
        )


def test_nominal_presence_respects_withdrawals_and_cross_year_multi_day_rules():
    rule = h.HolidayRule(
        "event",
        "Exceptional event",
        kind="one_off",
        dates=(date(2027, 3, 1),),
        provenance=source(),
    )
    cal = calendar((rule,))
    assert h.is_exceptional_holiday(cal, date(2027, 3, 1))
    withdrawn = notice(
        date(2027, 3, 1),
        identifier="event",
        status=S.WITHDRAWN,
        published_at=PUB + timedelta(days=1),
    )
    amended = replace(cal, notices=(withdrawn,))
    assert not h.is_nominal_holiday(amended, date(2027, 3, 1))
    assert h.is_nominal_holiday(amended, date(2027, 3, 1), as_of=PUB)
    multi = calendar(
        (
            h.HolidayRule(
                "multi", "Multi day", month=12, day=31, length=2, provenance=source()
            ),
        )
    )
    assert h.is_nominal_holiday(multi, date(2028, 1, 1))


def test_navigation_consecutive_runs_and_explicit_bounds():
    cal = christmas()
    assert h.next_holiday(cal, CHRISTMAS) == date(2027, 12, 27)
    assert h.previous_holiday(cal, date(2027, 12, 29)) == date(2027, 12, 28)
    assert (
        h.next_holiday(
            cal, date(2027, 12, 27), include_start=True, return_records=True
        )[0].nominal_date
        == CHRISTMAS
    )
    assert {
        record.observed_date
        for record in h.get_consecutive_holidays(cal, date(2027, 12, 28))
    } == {date(2027, 12, 27), date(2027, 12, 28)}
    assert h.get_consecutive_holidays(cal, date(2027, 12, 29)) == ()
    with pytest.raises(h.HolidaySearchError):
        h.next_holiday(calendar(), date(2027, 1, 1), max_search_days=3)
    with pytest.raises(h.HolidaySearchError):
        h.get_consecutive_holidays(cal, date(2027, 12, 27), max_search_days=1)
    clipped = replace(cal, valid_from=date(2027, 12, 27), valid_to=date(2027, 12, 28))
    with pytest.raises(HolidayDataUnavailableError):
        h.get_consecutive_holidays(clipped, date(2027, 12, 27))
    assert (
        len(
            h.get_consecutive_holidays(
                clipped, date(2027, 12, 27), clip_to_coverage=True
            )
        )
        == 2
    )


def test_business_arithmetic_uses_holidays_and_separate_working_declarations():
    cal = christmas()
    assert add_business_days(date(2027, 12, 24), 1, cal) == date(2027, 12, 29)
    assert h.holiday_affects_business_day(cal, date(2027, 12, 27))
    assert not h.holiday_affects_business_day(cal, CHRISTMAS)
    work = calendar(notices=(notice(CHRISTMAS, is_working_day=True),))
    effect = h.holiday_affects_business_day(work, CHRISTMAS, return_details=True)
    assert (
        not effect.before_eligible
        and effect.after_eligible
        and effect.affects_eligibility
    )
    assert work.is_business_day(CHRISTMAS) and not h.is_observed_holiday(
        work, CHRISTMAS
    )


def product(business=None, overrides=()):
    return SessionCalendar(
        "TRADING.TEST",
        "UTC",
        (
            SessionSchedule(
                (SessionTemplate("day", time(9), time(17)),), provenance=source()
            ),
        ),
        business_calendar=business,
        overrides=overrides,
    )


def test_public_holidays_do_not_automatically_close_product_trading():
    cal, day = christmas(), date(2027, 12, 27)
    baseline = product()
    assert not h.holiday_affects_trading_day(
        cal, day, trading_calendar=baseline, baseline_calendar=baseline
    )
    actual = product(cal)
    assert h.holiday_affects_trading_day(
        cal, day, trading_calendar=actual, baseline_calendar=baseline
    )
    partial = calendar(notices=(notice(day, is_half_day=True),))
    early = SessionOverride(
        "TRADING.TEST",
        day,
        close_at=UTCTimestamp(datetime(2027, 12, 27, 12, tzinfo=UTC)),
        provenance=source(),
    )
    assert not h.holiday_affects_trading_day(
        partial,
        day,
        trading_calendar=product(overrides=(early,)),
        baseline_calendar=baseline,
    )
    # A business reopening still does not invent a Saturday product session.
    working = calendar(notices=(notice(CHRISTMAS, is_working_day=True),))
    assert not is_trading_day(CHRISTMAS, product(working))


def test_session_and_registry_publication_cutoffs_include_holiday_dependencies():
    day = date(2027, 12, 27)
    later = notice(day, published_at=PUB + timedelta(days=2))
    cal = calendar(notices=(later,))
    assert is_trading_day(day, product(cal), as_of=PUB)
    assert not is_trading_day(day, product(cal), as_of=PUB + timedelta(days=3))
    registry = CalendarRegistry()
    registry.register_calendar(cal, version="1", published_at=PUB)
    assert registry.get_calendar(cal.calendar_id, as_of=PUB).is_business_day(day)
    assert not registry.get_calendar(
        cal.calendar_id, as_of=PUB + timedelta(days=3)
    ).is_business_day(day)
    pinned = cal._at(PUB)
    assert pinned.is_business_day(day)
    with pytest.raises(ValueError):
        h.get_holidays_for_date(pinned, day, as_of=PUB + timedelta(days=3))


def test_projected_holiday_closure_is_not_reported_as_confirmed_trading_data():
    raw = h.HolidayCalendar(
        "HOLIDAY.TEST", (h.HolidayRule("x", "Projected", month=12, day=27),)
    )
    actual = product(raw)
    day = date(2027, 12, 27)
    with pytest.raises(UnconfirmedCalendarError):
        is_trading_day(day, actual)
    result = is_trading_day(day, actual, policy=TradingDayPolicy(allow_projected=True))
    assert result.value is False and result.is_projected


def test_intentional_overlap_configuration_and_safe_serialisation():
    from commodex.core.calendar.config import parse_configuration

    payload = {
        "schema_version": "1.0",
        "calendar": {
            "id": "BUSINESS.TEST",
            "type": "business",
            "timezone": "UTC",
            "holidays": [
                {
                    "id": "x",
                    "name": "X",
                    "rule": "fixed_date",
                    "month": 12,
                    "day": 25,
                    "allow_observed_overlap": True,
                }
            ],
        },
    }
    assert parse_configuration(payload)
    from commodex.core.calendar.serialisation import dumps, loads

    effect = h.holiday_affects_business_day(
        christmas(), date(2027, 12, 27), return_details=True
    )
    assert loads(dumps(effect)) == effect


def test_invalid_substitution_outputs_and_policies_are_rejected():
    with pytest.raises(HolidayCollisionError):
        h.apply_substitution(CHRISTMAS, weekmask="0000000")
    with pytest.raises(HolidayCollisionError):
        h.apply_substitution(
            CHRISTMAS,
            "custom",
            custom=lambda day, mask, blocked: day + timedelta(days=367),
        )
    with pytest.raises(TypeError):
        h.apply_substitution(
            CHRISTMAS, "custom", custom=lambda *args: datetime(2027, 12, 27)
        )
    with pytest.raises(TypeError):
        h.HolidayRule("x", "X", month=1, day=1, allow_observed_overlap=1)
    with pytest.raises(ValueError):
        h.HolidayDayEffect(CHRISTMAS, True, True, True, (), "invalid", False)
    with pytest.raises(TypeError):
        h.HolidayDayEffect(CHRISTMAS, 1, False, True, (), "invalid", False)

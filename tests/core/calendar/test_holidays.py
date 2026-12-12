"""Holiday arithmetic, scope isolation and authoritative publication regression tests."""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime, timedelta
from itertools import permutations

import pytest

from commodex.core.calendar import holidays as h
from commodex.core.calendar.enums import CalendarStatus as S
from commodex.core.calendar.enums import CalendarType as C
from commodex.core.calendar.enums import HolidayType as T
from commodex.core.calendar.enums import VerificationStatus as V
from commodex.core.calendar.exceptions import (
    HolidayCollisionError,
    HolidayDataUnavailableError,
    InvalidHolidayRuleError,
)
from commodex.core.calendar.types import (
    CalendarProvenance,
    DateRange,
    Holiday,
    UTCTimestamp,
    WeekMask,
)

D = date
PUBLISHED = datetime(2026, 5, 16, tzinfo=UTC)
NEW_YEAR = D(2027, 1, 1)


def source(**kwargs):
    return CalendarProvenance(
        **dict(
            source="Official test schedule",
            source_version="2027-v1",
            authority="publisher",
            published_at=UTCTimestamp(PUBLISHED),
            verification_status=V.OFFICIAL_REFERENCE_VERIFIED,
            **kwargs,
        )
    )


def calendar(**kwargs):
    return h.HolidayCalendar("test", trusted_authorities=("publisher",), **kwargs)


def record(day=NEW_YEAR, **kwargs):
    defaults = {
        "name": "New Year",
        "holiday_id": "new_year",
        "nominal_date": day,
        "observed_date": day,
        "calendar_id": "test",
        "calendar_type": C.PUBLIC,
        "provenance": source(),
        "status": S.CONFIRMED,
        "published_at": PUBLISHED,
    }
    defaults.update(kwargs)
    return Holiday(**defaults)


def fixed(identifier="new_year", month=1, day=1, **kwargs):
    return h.HolidayRule(identifier, identifier, month=month, day=day, **kwargs)


@pytest.mark.parametrize(
    "year,expected",
    [
        (2024, D(2024, 3, 31)),
        (2025, D(2025, 4, 20)),
        (2027, D(2027, 3, 28)),
        (2000, D(2000, 4, 23)),
    ],
)
def test_gregorian_easter(year, expected):
    assert h.easter_date(year) == expected


@pytest.mark.parametrize("value", [True, 1582, 10000, 2027.0, None])
def test_easter_validation(value):
    with pytest.raises(ValueError):
        h.easter_date(value)


@pytest.mark.parametrize(
    "policy,day,expected",
    [
        ("none", D(2021, 12, 25), D(2021, 12, 25)),
        ("following", D(2021, 12, 25), D(2021, 12, 27)),
        ("preceding", D(2021, 12, 25), D(2021, 12, 24)),
        ("nearest", D(2021, 12, 25), D(2021, 12, 24)),
        ("nearest", D(2021, 12, 26), D(2021, 12, 27)),
        ("monday_if_weekend", D(2021, 12, 25), D(2021, 12, 27)),
        ("monday_if_weekend", D(2021, 12, 26), D(2021, 12, 27)),
        ("monday_if_weekend", D(2021, 12, 24), D(2021, 12, 24)),
        ("friday_if_saturday", D(2021, 12, 25), D(2021, 12, 24)),
        ("friday_if_saturday", D(2021, 12, 26), D(2021, 12, 26)),
        ("monday_if_sunday", D(2021, 12, 26), D(2021, 12, 27)),
        ("substitute_workday", D(2021, 12, 24), D(2021, 12, 24)),
    ],
)
def test_observance_policies(policy, day, expected):
    assert h.apply_observance(day, policy) == expected


def test_observance_custom_weeks_boundaries_and_validation():
    assert h.apply_observance(
        D(2027, 1, 1), "following", weekmask=WeekMask.SUN_THU
    ) == D(2027, 1, 3)
    assert h.apply_observance(
        D(2027, 1, 1),
        "custom",
        custom=lambda day, mask, blocked: day + timedelta(days=2),
    ) == D(2027, 1, 3)
    for kwargs in (
        {"observance": "custom"},
        {"observance": "following", "weekmask": "0000000"},
        {"observance": "preceding", "occupied": [D.min], "max_search_days": 1},
    ):
        with pytest.raises((InvalidHolidayRuleError, HolidayCollisionError)):
            h.apply_observance(D.min, **kwargs)
    with pytest.raises(TypeError):
        h.apply_observance(datetime(2027, 1, 1))
    with pytest.raises(ValueError):
        h.apply_observance(D.today(), max_search_days=0)
    with pytest.raises(HolidayCollisionError):
        h.apply_observance(D.max, "following", occupied=[D.max])
    with pytest.raises(TypeError):
        h.apply_observance(D(2027, 1, 1), "custom", custom=lambda *args: None)


def test_collision_permutation_invariance_and_fixed_reservations():
    christmas, boxing = (
        record(D(2021, 12, 25), holiday_id="christmas"),
        record(D(2021, 12, 26), holiday_id="boxing"),
    )
    ordinary = record(D(2021, 12, 27), holiday_id="other")
    policies = {"christmas": "monday_if_weekend", "boxing": "monday_if_weekend"}
    for order in permutations((christmas, boxing, ordinary)):
        result = h.resolve_holiday_collisions(order, observances=policies)
        assert [(v.holiday_id, v.date) for v in result] == [
            ("other", D(2021, 12, 27)),
            ("christmas", D(2021, 12, 28)),
            ("boxing", D(2021, 12, 29)),
        ]
        assert result[1].nominal_date == D(2021, 12, 25)
    substitutes = h.resolve_substitute_holidays((christmas, boxing))
    assert [r.date for r in substitutes] == [D(2021, 12, 27), D(2021, 12, 28)]
    assert h.resolve_holiday_collisions((record(is_working_day=True),))[
        0
    ].is_working_day
    exchange = record(D(2021, 12, 25), calendar_id="exchange", calendar_type=C.TRADING)
    assert (
        len({r.date for r in h.resolve_substitute_holidays((christmas, exchange))}) == 1
    )
    moved = record(D(2027, 1, 1), observed_date=D(2027, 1, 2))
    assert h.resolve_holiday_collisions((moved,))[0].date == D(2027, 1, 2)


@pytest.mark.parametrize(
    "kind",
    [
        "fixed",
        "conditional",
        "multi_day",
        "substitute",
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
        "one_off",
    ],
)
def test_all_institutional_kinds(kind):
    rule = fixed(kind=kind, length=2 if kind == "multi_day" else 1)
    result = h.generate_holidays(calendar(rules=[rule]), 2027)
    assert len(result) == rule.length
    assert result[0].is_working_day == (kind == "working_day")
    assert result[0].status == S.PROJECTED


@pytest.mark.parametrize(
    "rule,expected",
    [
        (
            h.HolidayRule(
                "mlk", "MLK", kind="nth_weekday", month=1, weekday=0, occurrence=3
            ),
            D(2027, 1, 18),
        ),
        (
            h.HolidayRule(
                "last", "Last Monday", kind="last_weekday", month=5, weekday=0
            ),
            D(2027, 5, 31),
        ),
        (
            h.HolidayRule(
                "last",
                "Last Monday",
                kind="nth_weekday",
                month=5,
                weekday=0,
                occurrence=-1,
            ),
            D(2027, 5, 31),
        ),
        (
            h.HolidayRule(
                "good_friday", "Good Friday", kind="easter_relative", easter_offset=-2
            ),
            D(2027, 3, 26),
        ),
        (
            h.HolidayRule("special", "One off", kind="one_off", dates=[D(2027, 6, 1)]),
            D(2027, 6, 1),
        ),
        (
            h.HolidayRule(
                "provider",
                "Provider",
                kind="lunar",
                provider=lambda year: [D(year, 2, 6)],
                provider_version="1",
                available_years=[2027],
            ),
            D(2027, 2, 6),
        ),
    ],
)
def test_date_patterns(rule, expected):
    assert [v.date for v in h.generate_holidays(calendar(rules=[rule]), 2027)] == [
        expected
    ]


def test_effective_years_regional_conditions_leap_years_and_cross_year():
    rules = [
        fixed("historical", start_year=2000, end_year=2010),
        fixed("regional", jurisdiction="other"),
        fixed("conditional", when_weekdays=[0]),
        fixed("leap", month=2, day=29),
        h.HolidayRule(
            "fifth",
            "Fifth Monday",
            kind="nth_weekday",
            month=2,
            weekday=0,
            occurrence=5,
        ),
    ]
    assert h.generate_holidays(calendar(rules=rules), 2027) == ()
    assert [r.holiday_id for r in h.generate_holidays(calendar(rules=rules), 2028)] == [
        "leap"
    ]
    new_year = fixed(observance="preceding")
    assert [r.date for r in h.generate_holidays(calendar(rules=[new_year]), 2021)] == [
        D(2021, 1, 1),
        D(2021, 12, 31),
    ]
    assert h.generate_holidays(calendar(rules=[fixed()]), 1583)
    assert h.generate_holidays(calendar(rules=[fixed()]), 9999)


@pytest.mark.parametrize(
    "kwargs,error",
    [
        ({"holiday_id": ""}, InvalidHolidayRuleError),
        ({"kind": "invented"}, InvalidHolidayRuleError),
        ({"start_year": 2028, "end_year": 2027}, ValueError),
        ({"length": 0}, ValueError),
        ({"when_weekdays": [7]}, ValueError),
        ({"available_years": [True]}, ValueError),
        ({"dates": [datetime(2027, 1, 1)], "month": None, "day": None}, TypeError),
        ({"month": None}, InvalidHolidayRuleError),
        ({"provider": lambda y: []}, InvalidHolidayRuleError),
        ({"month": None, "provider": lambda y: []}, InvalidHolidayRuleError),
        ({"month": None, "easter_offset": 367}, ValueError),
        ({"month": 13}, ValueError),
        (
            {"kind": "nth_weekday", "weekday": 0, "occurrence": 0, "day": None},
            InvalidHolidayRuleError,
        ),
        ({"kind": "nth_weekday", "weekday": 0}, InvalidHolidayRuleError),
        ({"observance": "custom"}, InvalidHolidayRuleError),
        ({"provenance": "bad"}, TypeError),
    ],
)
def test_rule_validation(kwargs, error):
    values = {"holiday_id": "x", "name": "X", "month": 1, "day": 1}
    values.update(kwargs)
    with pytest.raises(error):
        h.HolidayRule(**values)


def test_registry_is_immutable_and_rejects_duplicates():
    base = calendar()
    added = h.register_holiday_rule(base, fixed())
    assert not base.rules and len(added.rules) == 1
    with pytest.raises(FrozenInstanceError):
        added.calendar_id = "oops"
    with pytest.raises(InvalidHolidayRuleError):
        h.register_holiday_rule(added, fixed())
    with pytest.raises(TypeError):
        h.validate_holiday_rule(None)


@pytest.mark.parametrize(
    "kwargs,error",
    [
        ({"calendar_id": ""}, ValueError),
        ({"valid_from": D(2027, 2, 1), "valid_to": D(2027, 1, 1)}, ValueError),
        ({"confirmed_until": None, "provenance": "bad"}, TypeError),
        ({"notices": ["bad"]}, TypeError),
        ({"notices": [record(calendar_type=C.SETTLEMENT)]}, InvalidHolidayRuleError),
        ({"notices": [record(jurisdiction="GB")]}, InvalidHolidayRuleError),
    ],
)
def test_calendar_validation(kwargs, error):
    values = {"calendar_id": "test"}
    values.update(kwargs)
    with pytest.raises(error):
        h.HolidayCalendar(**values)


def test_provider_availability_errors_and_versions():
    rule = h.HolidayRule(
        "lunar", "Lunar", kind="lunar", dates=[D(2027, 2, 6)], available_years=[2027]
    )
    cal = calendar(rules=[rule])
    assert h.generate_holidays(cal, 2027)[0].date == D(2027, 2, 6)
    with pytest.raises(HolidayDataUnavailableError):
        h.generate_holidays(cal, 2028)
    report = h.holiday_coverage(cal, D(2027, 1, 1), D(2029, 1, 1))
    assert report.unavailable_years == (2028,) and not report.complete
    provider = h.HolidayRule(
        "provider",
        "Provider",
        provider=lambda year: [D(year - 1, 1, 1)],
        provider_version="1",
        available_years=[2027],
    )
    with pytest.raises(InvalidHolidayRuleError):
        h.generate_holidays(calendar(rules=[provider]), 2027)
    with pytest.raises(HolidayDataUnavailableError):
        h.generate_holidays(calendar(rules=[provider]), 2028)

    def broken(year):
        raise RuntimeError("provider defect")

    with pytest.raises(RuntimeError, match="provider defect"):
        h.generate_holidays(calendar(rules=[replace(provider, provider=broken)]), 2027)


def test_publication_snapshots_confirmation_and_revision():
    day = D(2027, 2, 6)
    rule = h.HolidayRule("new_year", "Projected lunar date", kind="lunar", dates=[day])
    notice = record(day, name="Confirmed lunar holiday")
    cal = calendar(
        rules=[rule],
        notices=[notice],
        provenance=source(),
        confirmed_until=D(2027, 12, 31),
    )
    before = PUBLISHED - timedelta(microseconds=1)
    assert h.get_holidays(cal, day, as_of=before)[0].status == S.PROJECTED
    assert (
        h.get_holidays(cal, day, as_of=PUBLISHED)[0].name == "Confirmed lunar holiday"
    )
    assert h.holiday_coverage(cal, D(2027, 1, 1), D(2028, 1, 1)).confirmed
    assert not h.holiday_coverage(
        cal, D(2027, 1, 1), D(2028, 1, 1), as_of=before
    ).confirmed
    revised = replace(
        notice,
        name="Amended",
        published_at=PUBLISHED + timedelta(days=1),
        status=S.REVISED,
    )
    amended = replace(cal, notices=[revised, notice])
    assert h.get_holidays(amended, day)[0].name == "Amended"
    assert (
        h.get_holidays(amended, day, as_of=UTCTimestamp(PUBLISHED))[0].name
        == notice.name
    )
    withdrawn = replace(
        notice, status=S.WITHDRAWN, published_at=PUBLISHED + timedelta(days=2)
    )
    assert h.get_holidays(replace(cal, notices=[notice, withdrawn]), day) == ()
    with pytest.raises(HolidayCollisionError):
        h.generate_holidays(
            replace(cal, notices=[notice, replace(notice, name="conflict")]), 2027
        )


@pytest.mark.parametrize(
    "provenance,published",
    [
        (CalendarProvenance("Unverified"), PUBLISHED),
        (replace(source(), authority="untrusted"), PUBLISHED),
        (replace(source(), source_version=None), PUBLISHED),
        (replace(source(), status=S.PROJECTED), PUBLISHED),
        (source(), None),
    ],
)
def test_unsupported_confirmation_is_not_trusted(provenance, published):
    notice = record(provenance=provenance, published_at=published)
    assert not h.generate_holidays(calendar(notices=[notice]), 2027)


def test_formula_confirmation_and_whole_schedule_are_distinct():
    cal = calendar(rules=[fixed(provenance=source())])
    assert h.get_holidays(cal, 2027, confirmed_only=True)[0].status == S.CONFIRMED
    assert not h.holiday_coverage(cal, D(2027, 1, 1), D(2028, 1, 1)).confirmed
    unknown = calendar(rules=[fixed()])
    assert not h.get_holidays(unknown, 2027, confirmed_only=True)
    assert (
        h.holiday_coverage(unknown, D(2027, 1, 1), D(2027, 1, 2)).projected_holidays
        == 1
    )


def test_query_names_working_days_half_days_and_business_integration():
    cal = calendar(
        rules=[fixed()], provenance=source(), confirmed_until=D(2027, 12, 31)
    )
    assert h.is_holiday(cal, D(2027, 1, 1))
    assert not h.is_holiday(cal, D(2027, 1, 2))
    assert h.get_holiday_names(cal, D(2027, 1, 1)) == ("new_year",)
    assert len(h.get_holidays(cal, DateRange(D(2027, 1, 1), D(2027, 1, 2)))) == 1
    assert not h.get_holidays(cal, D(2027, 1, 1), D(2027, 1, 1))
    with pytest.raises(ValueError):
        h.get_holidays(cal, D(2027, 1, 2), D(2027, 1, 1))
    business = cal.to_business_calendar(D(2027, 1, 1), D(2027, 2, 1))
    assert not business.is_business_day(D(2027, 1, 1))
    assert business.is_business_day(D(2027, 1, 4))
    opening = record(
        D(2027, 1, 2),
        holiday_id="working",
        is_working_day=True,
        holiday_type=T.WORKING_DAY,
    )
    reopened = replace(cal, notices=[opening])
    assert reopened.to_business_calendar(D(2027, 1, 1), D(2027, 2, 1)).is_business_day(
        D(2027, 1, 2)
    )
    assert not h.get_holiday_names(reopened, D(2027, 1, 2))
    assert not h.is_holiday(reopened, D(2027, 1, 2))
    half = replace(cal, notices=[record(is_half_day=True)])
    assert not h.is_holiday(half, D(2027, 1, 1))
    assert half.to_business_calendar(D(2027, 1, 1), D(2027, 2, 1)).is_business_day(
        D(2027, 1, 1)
    )
    unconfirmed = replace(cal, provenance=None)
    with pytest.raises(HolidayDataUnavailableError):
        unconfirmed.to_business_calendar(D(2027, 1, 1), D(2027, 2, 1))
    assert unconfirmed.to_business_calendar(
        D(2027, 1, 1), D(2027, 2, 1), require_confirmed=False
    )


def test_calendar_comparison_and_validity_coverage():
    left = calendar(rules=[fixed()], valid_from=D(2027, 1, 1), valid_to=D(2027, 12, 31))
    right = h.HolidayCalendar("banking", calendar_type=C.BANKING, rules=[fixed(day=2)])
    comparison = h.compare_holiday_calendars(left, right, D(2027, 1, 1), D(2028, 1, 1))
    assert comparison == {
        "left_only": {D(2027, 1, 1)},
        "right_only": {D(2027, 1, 2)},
        "common": set(),
    }
    assert not h.holiday_coverage(left, D(2026, 1, 1), D(2028, 1, 1)).complete
    assert not h.holiday_coverage(left, D(2027, 1, 1), D(2029, 1, 1)).complete
    assert h.holiday_coverage(left, D(2027, 1, 1), D(2027, 1, 1)).complete


def test_hong_kong_2027_reference_dates_are_not_automatic_confirmation():
    # HKO astronomical conversion table: first lunar month begins 6 February 2027.
    # https://www.hko.gov.hk/en/gts/time/calendar/text/files/T2027e.txt
    # Government notice published 15 May 2026 confirms 6, 8 and 9 February:
    # https://www.info.gov.hk/gia/general/202605/15/P2026051400300.htm
    # PUBLISHED uses the next UTC day as an availability upper bound, not a claimed
    # exact publication timestamp. This is a partial reference case, not a complete schedule.
    conversion = CalendarProvenance(
        "https://www.hko.gov.hk/en/gts/time/calendar/text/files/T2027e.txt",
        source_version="2027",
    )
    lunar = h.HolidayRule(
        "lny",
        "Lunar New Year",
        kind="lunar",
        dates=[D(2027, 2, 6)],
        provenance=conversion,
    )
    government = replace(
        source(),
        source="https://www.info.gov.hk/gia/general/202605/15/P2026051400300.htm",
        authority="HKSAR Government",
    )
    cal = h.HolidayCalendar(
        "HK-public",
        jurisdiction="HK",
        trusted_authorities=["HKSAR Government"],
        rules=[lunar],
    )
    assert h.get_holidays(cal, 2027)[0].status == S.PROJECTED
    published = tuple(
        record(
            day,
            holiday_id=identifier,
            calendar_id="HK-public",
            jurisdiction="HK",
            provenance=government,
        )
        for identifier, day in [
            ("lny", D(2027, 2, 6)),
            ("lny-third", D(2027, 2, 8)),
            ("lny-substitute", D(2027, 2, 9)),
        ]
    )
    confirmed = replace(cal, notices=published)
    assert [v.date for v in h.get_holidays(confirmed, 2027, confirmed_only=True)] == [
        D(2027, 2, 6),
        D(2027, 2, 8),
        D(2027, 2, 9),
    ]
    assert not h.holiday_coverage(confirmed, D(2027, 1, 1), D(2028, 1, 1)).confirmed


def test_boundaries_and_tabular_observance_coverage():
    cal = calendar()
    assert h.get_holidays(cal, D.max) == ()
    assert h.get_holidays(cal, D.min, D.min) == ()
    assert not h.holiday_coverage(cal, D.min, D.min).complete
    with pytest.raises(ValueError):
        cal.to_business_calendar(D.min, D.min)
    rule = h.HolidayRule(
        "lunar",
        "Lunar",
        kind="lunar",
        dates=[D(2027, 2, 6)],
        available_years=[2027],
        observance="following",
    )
    with pytest.raises(HolidayDataUnavailableError, match="boundary nominal years"):
        h.generate_holidays(calendar(rules=[rule]), 2027)
    bounded = replace(rule, start_year=2027, end_year=2027)
    assert h.get_holidays(calendar(rules=[bounded]), 2027)[0].date == D(2027, 2, 8)
    with pytest.raises(InvalidHolidayRuleError, match="scope"):
        h.apply_holiday_overrides([record(calendar_type=C.EXCHANGE)], cal)
    backdated = record(published_at=PUBLISHED - timedelta(days=1))
    assert not h.generate_holidays(calendar(notices=[backdated]), 2027)


def test_canonical_holiday_metadata_preserves_legacy_constructor():
    legacy = Holiday(D(2027, 1, 2), "Observed", "test", observed_for=D(2027, 1, 1))
    assert legacy.nominal_date == D(2027, 1, 1)
    assert legacy.observed_date == D(2027, 1, 2)
    assert legacy.holiday_id == "test:Observed:2027-01-01"
    assert legacy.status == S.PROJECTED
    assert Holiday(D(2027, 1, 1), "Unnamed calendar").holiday_id.startswith(
        "unassigned:"
    )
    assert record(published_at=UTCTimestamp(PUBLISHED)).published_at == PUBLISHED
    assert record(calendar_type=None).calendar_type is None
    with pytest.raises(ValueError, match="disagree"):
        Holiday(D(2027, 1, 1), "Conflict", observed_date=D(2027, 1, 2))
    with pytest.raises(ValueError, match="disagree"):
        Holiday(
            D(2027, 1, 1),
            "Conflict",
            observed_for=D(2027, 1, 2),
            nominal_date=D(2027, 1, 3),
        )
    for kwargs, error in [
        ({"is_half_day": 1}, TypeError),
        ({"is_working_day": 1}, TypeError),
        ({"provenance": ""}, TypeError),
        ({"holiday_id": ""}, ValueError),
        ({"published_at": datetime(2027, 1, 1)}, ValueError),
    ]:
        with pytest.raises(error):
            record(**kwargs)

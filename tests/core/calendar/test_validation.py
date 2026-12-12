"""Unit tests for universal calendar validation functions in commodex.core.calendar.validation."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime, time, timedelta

import pytest

import commodex.core.calendar.enums as ce
import commodex.core.calendar.exceptions as cx
import commodex.core.calendar.types as ct
import commodex.core.calendar.validation as cv


def _sample_exchange_calendar(
    *,
    calendar_id: str = "ICE_IFEU",
    status: ce.CalendarStatus = ce.CalendarStatus.CONFIRMED,
    verification: ce.VerificationStatus = ce.VerificationStatus.OFFICIAL_REFERENCE_VERIFIED,
    valid_to: date | None = None,
    holiday_rules: tuple[ct.HolidayRule, ...] = (),
    session_templates: tuple[ct.SessionTemplate, ...] = (),
    overrides: tuple[ct.CalendarOverride, ...] = (),
) -> ct.CalendarDefinition:
    return ct.CalendarDefinition(
        calendar_id=calendar_id,
        name="ICE Futures Europe",
        calendar_type=ce.CalendarType.TRADING,
        timezone="Europe/London",
        weekmask=ct.WeekMask.MON_FRI,
        holiday_rules=holiday_rules,
        session_templates=session_templates,
        overrides=overrides,
        valid_from=date(2010, 1, 1),
        valid_to=valid_to,
        version="2026.1",
        provenance=ct.CalendarProvenance(
            source="ICE Official Schedule",
            status=status,
            verification_status=verification,
            published_at=ct.UTCTimestamp.from_iso("2025-11-01T12:00:00Z"),
        ),
    )


def test_distinguishes_invalid_date_from_out_of_range_and_insufficient_calendar_coverage():
    cal = _sample_exchange_calendar(valid_to=date(2060, 12, 31))
    confirmed_horizon = ct.DateRange(date(2010, 1, 1), date(2028, 1, 1))

    # 1. Invalid Gregorian date -> InvalidDateError
    with pytest.raises(cx.InvalidDateError):
        cv.validate_date("2026-02-30", allow_iso=True)
    with pytest.raises(cx.InvalidDateError):
        cv.validate_date(datetime(2026, 1, 1, 0, 0))

    # 2. Valid Gregorian date inside confirmed coverage -> succeeds
    assert cv.validate_date(
        date(2026, 6, 15),
        calendar=cal,
        confirmed_range=confirmed_horizon,
        require_confirmed=True,
    ) == date(2026, 6, 15)

    # 3. 1 January 2045: valid Gregorian date, inside calendar valid_to, BUT outside confirmed coverage -> CalendarCoverageError!
    with pytest.raises(cx.CalendarCoverageError) as cov_err:
        cv.validate_date(
            date(2045, 1, 1),
            calendar=cal,
            confirmed_range=confirmed_horizon,
        )
    assert cov_err.value.calendar_id == "ICE_IFEU"
    assert cov_err.value.requested_date == date(2045, 1, 1)

    # 4. Date outside hard [valid_from, valid_to] -> DateOutOfRangeError
    with pytest.raises(cx.DateOutOfRangeError):
        cv.validate_date(date(2005, 1, 1), calendar=cal)

    # 5. Unconfirmed / projected calendar rejected under STRICT when require_confirmed=True, allowed under RESEARCH
    provisional_cal = _sample_exchange_calendar(status=ce.CalendarStatus.PROVISIONAL)
    with pytest.raises(cx.UnconfirmedCalendarError):
        cv.validate_date(
            date(2027, 3, 1),
            calendar=provisional_cal,
            policy="strict",
            require_confirmed=True,
        )
    assert cv.validate_date(
        date(2027, 3, 1),
        calendar=provisional_cal,
        policy="research",
        require_confirmed=True,
    ) == date(2027, 3, 1)


def test_validate_datetime_timezone_weekmask_ranges_intervals_and_durations():
    aware = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)
    assert cv.validate_datetime(aware) == aware
    assert cv.validate_datetime("2026-05-01T12:00:00Z", allow_iso=True) == aware

    with pytest.raises(cx.NaiveDatetimeError):
        cv.validate_datetime(datetime(2026, 5, 1, 12, 0), require_aware=True)
    with pytest.raises(cx.InvalidDateError):
        cv.validate_datetime(aware, require_aware=False)

    assert cv.validate_timezone("Europe/London").key == "Europe/London"
    assert cv.validate_timezone("Z").key == "UTC"
    with pytest.raises(cx.UnknownTimezoneError):
        cv.validate_timezone("Mars/Olympus_Mons")
    with pytest.raises(cx.TimezoneVersionMismatchError):
        cv.validate_timezone("UTC", required_tzdata_version="0000.99-nonexistent")

    assert cv.validate_weekmask("1111100") == ct.WeekMask.MON_FRI
    with pytest.raises(cx.NoBusinessDayError):
        cv.validate_weekmask("0000000")

    dr = cv.validate_date_range(
        start=date(2026, 1, 1), end=date(2026, 2, 1), allow_empty=False
    )
    assert dr.calendar_days() == 31
    with pytest.raises(cx.InvalidDateRangeError):
        cv.validate_date_range((date(2026, 1, 1), date(2026, 1, 1)), allow_empty=False)

    iv = cv.validate_interval((aware, aware + timedelta(hours=4)), allow_empty=False)
    assert iv.duration_hours() == 4.0
    with pytest.raises(cx.InvalidIntervalError):
        cv.validate_interval((aware, aware), allow_empty=False)

    assert cv.validate_duration(timedelta(hours=1), allow_zero=False) == timedelta(
        hours=1
    )
    with pytest.raises(cx.InvalidDurationError):
        cv.validate_duration(timedelta(seconds=-1))
    with pytest.raises(cx.InvalidDurationError):
        cv.validate_duration(timedelta(0), allow_zero=False)


def test_validate_sessions_holidays_offsets_and_tenors():
    s0 = ct.UTCTimestamp.from_iso("2026-06-01T08:00:00Z")
    s1 = ct.UTCTimestamp.from_iso("2026-06-01T12:00:00Z")
    s2 = ct.UTCTimestamp.from_iso("2026-06-01T13:00:00Z")
    s3 = ct.UTCTimestamp.from_iso("2026-06-01T17:00:00Z")

    sess = ct.TradingSession(
        trade_date=ct.TradeDate(date(2026, 6, 1), calendar_id="SHFE"),
        exchange_id="SHFE",
        intervals=(
            ct.SessionInterval(
                s0, s1, state=ce.SessionState.TRADING, segment="morning"
            ),
            ct.SessionInterval(
                s1, s2, state=ce.SessionState.BREAK, segment="lunch_break"
            ),
            ct.SessionInterval(
                s2, s3, state=ce.SessionState.TRADING, segment="afternoon"
            ),
        ),
        settlement_window=ct.TimeInterval(s2, s3),
    )
    assert cv.validate_session(sess) is sess

    # BREAK cannot open a session, CLOSED cannot appear as active segment, TradeDate calendar mismatch rejected
    bad_break = ct.TradingSession(
        trade_date=ct.TradeDate(date(2026, 6, 1), calendar_id="SHFE"),
        exchange_id="SHFE",
        intervals=(
            ct.SessionInterval(s0, s1, state=ce.SessionState.BREAK),
            ct.SessionInterval(s1, s2, state=ce.SessionState.TRADING),
        ),
    )
    with pytest.raises(cx.InvalidSessionError):
        cv.validate_session(bad_break)

    mismatch_td = ct.TradingSession(
        trade_date=ct.TradeDate(date(2026, 6, 1), calendar_id="LME"),
        exchange_id="SHFE",
        intervals=(ct.SessionInterval(s0, s1),),
    )
    with pytest.raises(cx.InvalidTradeDateError):
        cv.validate_session(mismatch_td)

    # Holiday & HolidayRule validation (including impossible Feb 30 / Apr 31)
    hol = ct.Holiday(
        date(2026, 11, 27),
        "Black Friday Early Close",
        is_half_day=True,
        early_close=time(13, 30),
    )
    assert cv.validate_holiday(hol) is hol
    with pytest.raises(cx.InvalidHolidayRuleError):
        cv.validate_holiday(
            ct.Holiday(
                date(2026, 11, 27),
                "Missing HalfDay Flag",
                is_half_day=False,
                early_close=time(13, 30),
            )
        )

    with pytest.raises(
        cx.InvalidHolidayRuleError, match="Impossible fixed calendar date"
    ):
        cv.validate_holiday_rule(ct.HolidayRule(name="Feb 30", month=2, day=30))
    with pytest.raises(
        cx.InvalidHolidayRuleError, match="Impossible fixed calendar date"
    ):
        cv.validate_holiday_rule(ct.HolidayRule(name="Apr 31", month=4, day=31))

    # Offset & Tenor validation
    assert cv.validate_offset(
        ct.BusinessDayOffset(-3), offset_type="business_days"
    ) == ct.BusinessDayOffset(-3)
    with pytest.raises(cx.DateOverflowError):
        cv.validate_offset(10_000_000)
    with pytest.raises(cx.InvalidOffsetError):
        cv.validate_offset(True)

    assert cv.validate_tenor(ct.YearMonth(2026, 9)).tenor_type is ce.TenorType.MONTHLY
    with pytest.raises(cx.InvalidTenorError):
        cv.validate_tenor(
            ct.ContractTenor(
                period=ct.YearMonth(2026, 9), tenor_type=ce.TenorType.QUARTERLY
            )
        )


def test_validate_calendar_definition_version_overrides_and_rule_graphs():
    # Reserved system ID & duplicate ID rejection
    reserved = _sample_exchange_calendar(calendar_id="SYSTEM:ALL_DAYS")
    with pytest.raises(cx.InvalidCalendarError, match="reserved"):
        cv.validate_calendar_definition(reserved)
    with pytest.raises(cx.DuplicateCalendarError):
        cv.validate_calendar_definition(
            _sample_exchange_calendar(), existing_ids={"ICE_IFEU"}
        )

    # Same-year holiday collision detection
    colliding = _sample_exchange_calendar(
        holiday_rules=(
            ct.HolidayRule(name="Rule A", month=1, day=1),
            ct.HolidayRule(name="Rule B", month=1, day=1),
        )
    )
    with pytest.raises(cx.HolidayCollisionError):
        cv.validate_calendar_definition(colliding, check_holiday_collisions_year=2026)

    # Overlapping session templates on shared weekdays
    overlapping_tmpls = _sample_exchange_calendar(
        session_templates=(
            ct.SessionTemplate("Morning", time(8, 0), time(13, 0)),
            ct.SessionTemplate("MiddayOverlap", time(12, 0), time(17, 0)),
        )
    )
    with pytest.raises(cx.SessionOverlapError):
        cv.validate_calendar_definition(overlapping_tmpls)

    # Contradictory overrides on the same effective date & revision
    ov_close = ct.CalendarOverride(
        date(2026, 9, 14),
        "Emergency Close",
        override_type=ce.OverrideType.CLOSURE,
        amendment_version="v2",
    )
    ov_open = ct.CalendarOverride(
        date(2026, 9, 14),
        "Reopen",
        override_type=ce.OverrideType.REOPENING,
        amendment_version="v2",
    )
    with pytest.raises(cx.ConflictingOverrideError):
        cv.validate_override(ov_open, existing_overrides=[ov_close])

    # Version mismatch
    with pytest.raises(cx.CalendarVersionMismatchError):
        cv.validate_calendar_version(
            "2026.1", expected_version="2026.2", calendar_id="ICE_IFEU"
        )

    # Rule graph topological sort, unresolved dependency, and cycle path reporting
    order = cv.validate_rule_graph(
        {
            "last_trade": ("first_delivery",),
            "option_expiry": ("last_trade",),
            "first_delivery": (),
        }
    )
    assert order == ("first_delivery", "last_trade", "option_expiry")

    with pytest.raises(cx.InvalidDateRuleError, match="unresolved"):
        cv.validate_rule_graph({"expiry": ("missing_anchor",)})

    with pytest.raises(cx.CircularDateRuleError) as cyc_err:
        cv.validate_rule_graph({"a": ("b",), "b": ("c",), "c": ("a",)})
    assert len(cyc_err.value.details["cycle"]) == 4


def test_validate_config_reference_data_and_batch_inputs():
    # JSON duplicate key & unknown key detection
    with pytest.raises(cx.ConfigurationSchemaError, match="Duplicate"):
        cv.validate_config('{"policy": "strict", "policy": "legacy"}')

    with pytest.raises(cx.ConfigurationSchemaError, match="Unknown"):
        cv.validate_config({"policy": "strict", "unexpected_field": 123})

    valid_cfg = cv.validate_config(
        {
            "default_timezone": "Europe/London",
            "policy": "strict",
            "missing_data_policy": "raise",
            "calendars": [{"calendar_id": "ICE_IFEU"}],
        }
    )
    assert valid_cfg["default_timezone"] == "Europe/London"

    # Reference data SHA-256 checksum & coverage validation
    records = [{"date": "2026-01-01", "name": "New Year's Day"}]
    digest = hashlib.sha256(
        json.dumps(records, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    ref_payload = {
        "schema_version": "1.0",
        "valid_from": "2020-01-01",
        "valid_to": "2027-12-31",
        "checksum": digest,
        "records": records,
    }
    assert (
        cv.validate_reference_data(
            ref_payload,
            required_coverage=ct.DateRange(date(2026, 1, 1), date(2027, 1, 1)),
        )["checksum"]
        == digest
    )

    with pytest.raises(cx.ReferenceDataIntegrityError, match="checksum mismatch"):
        cv.validate_reference_data({**ref_payload, "checksum": "0" * 64})

    with pytest.raises(cx.CalendarCoverageError):
        cv.validate_reference_data(
            ref_payload,
            required_coverage=ct.DateRange(date(2026, 1, 1), date(2045, 1, 2)),
        )

    # Batch input validation: 1-D homogeneity, missing-data policy, and dimensionality guards
    assert cv.validate_batch_input([date(2026, 1, 1), date(2026, 1, 2)]) == (
        date(2026, 1, 1),
        date(2026, 1, 2),
    )
    assert cv.validate_batch_input(
        [date(2026, 1, 1), None],
        missing_policy=ce.MissingDataPolicy.MASK,
    ) == (date(2026, 1, 1), None)

    with pytest.raises(cx.BatchInputError, match="Missing value"):
        cv.validate_batch_input([date(2026, 1, 1), None], missing_policy="raise")

    with pytest.raises(cx.BatchInputError, match="Mixed temporal element types"):
        cv.validate_batch_input(
            [date(2026, 1, 1), datetime(2026, 1, 2, 0, 0, tzinfo=UTC)]
        )

    with pytest.raises(cx.BatchInputError):
        cv.validate_batch_input("2026-01-01")
    with pytest.raises(cx.BatchInputError):
        cv.validate_batch_input([[date(2026, 1, 1)]], expected_ndim=1)

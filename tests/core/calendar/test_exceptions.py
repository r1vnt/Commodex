"""Unit tests for the CommodityCalendarError hierarchy and structured diagnostic metadata."""

from __future__ import annotations

import json
import pickle
from datetime import date, datetime

import pytest

import commodex.core.calendar.enums as ce
import commodex.core.calendar.exceptions as cx
import commodex.core.calendar.types as ct

EXPECTED_HIERARCHY: dict[
    type[cx.CommodityCalendarError], tuple[type[cx.CommodityCalendarError], ...]
] = {
    cx.CalendarDefinitionError: (
        cx.InvalidCalendarError,
        cx.UnknownCalendarError,
        cx.DuplicateCalendarError,
        cx.CalendarFrozenError,
        cx.CalendarVersionMismatchError,
    ),
    cx.DateCalculationError: (
        cx.InvalidDateError,
        cx.DateOutOfRangeError,
        cx.DateOverflowError,
        cx.InvalidDateRangeError,
        cx.InvalidOffsetError,
        cx.InvalidTenorError,
        cx.InvalidDateRuleError,
        cx.CircularDateRuleError,
        cx.DateRuleEvaluationError,
        cx.NoBusinessDayError,
    ),
    cx.TimezoneError: (
        cx.UnknownTimezoneError,
        cx.NaiveDatetimeError,
        cx.AmbiguousLocalTimeError,
        cx.NonexistentLocalTimeError,
        cx.TimezoneVersionMismatchError,
    ),
    cx.HolidayError: (
        cx.InvalidHolidayRuleError,
        cx.HolidayCollisionError,
        cx.HolidayDataUnavailableError,
        cx.UnsupportedHolidayRuleError,
    ),
    cx.SessionError: (
        cx.InvalidSessionError,
        cx.SessionOverlapError,
        cx.SessionNotFoundError,
        cx.InvalidSessionIntervalError,
        cx.InvalidTradeDateError,
        cx.SessionDataUnavailableError,
    ),
    cx.IntervalError: (
        cx.InvalidIntervalError,
        cx.IncompatibleIntervalError,
        cx.InvalidDurationError,
    ),
    cx.CalendarDataError: (
        cx.MissingReferenceDataError,
        cx.ReferenceDataIntegrityError,
        cx.CalendarCoverageError,
        cx.HistoricalDataUnavailableError,
        cx.UnconfirmedCalendarError,
        cx.ConflictingOverrideError,
    ),
    cx.CalendarConfigurationError: (
        cx.InvalidConfigurationError,
        cx.ConfigurationSchemaError,
        cx.ConfigurationTransactionError,
    ),
    cx.CalendarSerialisationError: (
        cx.InvalidSchemaVersionError,
        cx.InvalidCalendarPayloadError,
        cx.UnsupportedSerialisationError,
    ),
    cx.CalendarBackendError: (
        cx.BackendUnavailableError,
        cx.BackendCompatibilityError,
        cx.BackendDataError,
    ),
    cx.BatchCalendarError: (
        cx.BatchInputError,
        cx.BatchCalculationError,
    ),
    cx.PromptCodeError: (
        cx.InvalidPromptCodeError,
        cx.InvalidMonthCodeError,
        cx.InvalidYearCodeError,
        cx.AmbiguousPromptCodeError,
        cx.AmbiguousContractYearError,
        cx.UnsupportedNotationError,
        cx.MissingResolutionContextError,
    ),
    cx.TenorError: (
        cx.InvalidTenorError,
        cx.InvalidSeasonError,
        cx.InvalidVintageError,
        cx.InvalidWeekError,
        cx.IncompatibleTenorError,
        cx.TenorOverflowError,
        cx.UnresolvedRelativeTenorError,
    ),
    cx.ContractCycleError: (
        cx.InvalidCycleError,
        cx.UnknownCycleError,
        cx.InvalidListingRuleError,
        cx.ConflictingListingRuleError,
        cx.UnsupportedContractMonthError,
        cx.ContractNotListedError,
        cx.ListingDataUnavailableError,
        cx.ListingHorizonExceededError,
    ),
    cx.PromptDateError: (
        cx.InvalidPromptDateError,
        cx.PromptDateUnavailableError,
        cx.InvalidPromptHorizonError,
        cx.ConflictingPromptOverrideError,
    ),
    cx.ContractStripError: (
        cx.InvalidStripError,
        cx.DuplicateTenorError,
        cx.NonContiguousStripError,
        cx.IncompatibleStripComponentsError,
    ),
}


def test_complete_exception_tree_inheritance_and_count():
    expected_all = {cx.CommodityCalendarError}
    for parent, children in EXPECTED_HIERARCHY.items():
        assert issubclass(parent, cx.CommodityCalendarError)
        expected_all.add(parent)
        for child in children:
            assert issubclass(child, parent)
            assert issubclass(child, cx.CommodityCalendarError)
            expected_all.add(child)

    assert set(cx.ALL_CALENDAR_EXCEPTIONS) == expected_all
    assert len(cx.ALL_CALENDAR_EXCEPTIONS) == 96


def test_metadata_preservation_to_dict_and_pickle_roundtrip():
    root_cause = RuntimeError("upstream schedule parse failure")
    err = cx.DateRuleEvaluationError(
        "Failed to resolve Brent expiry rule",
        calendar_id=ct.CalendarID("ICE_IFEU"),
        requested_date=date(2026, 12, 31),
        calculation_rule=ce.BusinessDayConvention.PRECEDING,
        version=ct.CalendarVersion(
            calendar_id="ICE_IFEU",
            version_id="2026.2",
            effective_from=date(2026, 1, 1),
            effective_to=None,
            published_at=None,
            recorded_at=datetime(2026, 1, 1, tzinfo=datetime.now().astimezone().tzinfo),
            superseded_at=None,
            status=ce.CalendarStatus.CONFIRMED,
            content_hash="b" * 64,
        ),
        backend="official_schedules",
        cause=root_cause,
        details={"tenor": "2027-02"},
    )
    assert err.error_code == "DateRuleEvaluationError"
    assert err.calendar_id == "ICE_IFEU"
    assert err.requested_date == date(2026, 12, 31)
    assert err.calculation_rule is ce.BusinessDayConvention.PRECEDING
    assert err.version == "2026.2"
    assert err.backend == "official_schedules"
    assert err.underlying_exception is root_cause
    assert err.__cause__ is root_cause
    assert err.details["tenor"] == "2027-02"

    with pytest.raises(TypeError):
        err.details["extra"] = 1  # type: ignore[index]

    payload = err.to_dict()
    encoded = json.loads(json.dumps(payload))
    assert encoded == {
        "error_code": "DateRuleEvaluationError",
        "message": "Failed to resolve Brent expiry rule",
        "calendar_id": "ICE_IFEU",
        "requested_date": "2026-12-31",
        "calculation_rule": "preceding",
        "version": "2026.2",
        "backend": "official_schedules",
        "underlying_exception": {
            "type": "RuntimeError",
            "message": "upstream schedule parse failure",
        },
        "details": {"tenor": "2027-02"},
    }

    restored = pickle.loads(pickle.dumps(err))
    assert type(restored) is cx.DateRuleEvaluationError
    assert restored.calendar_id == "ICE_IFEU"
    assert restored.requested_date == date(2026, 12, 31)
    assert restored.version == "2026.2"
    assert restored.backend == "official_schedules"
    assert str(restored.underlying_exception) == "upstream schedule parse failure"
    assert dict(restored.details) == {"tenor": "2027-02"}


def test_types_raise_specific_domain_exceptions_with_metadata():
    with pytest.raises(cx.UnknownTimezoneError) as tz_exc:
        ct.LocalTimestamp(datetime(2026, 1, 1, 12, 0), "Not/A_Zone")
    assert tz_exc.value.details["timezone"] == "Not/A_Zone"
    assert tz_exc.value.underlying_exception is not None

    with pytest.raises(cx.NaiveDatetimeError) as naive_exc:
        ct.UTCTimestamp(datetime(2026, 1, 1, 12, 0))
    assert naive_exc.value.requested_date == datetime(2026, 1, 1, 12, 0)

    with pytest.raises(cx.NonexistentLocalTimeError):
        ct.LocalTimestamp(datetime(2026, 3, 29, 1, 30), "Europe/London").to_utc()

    with pytest.raises(cx.AmbiguousLocalTimeError):
        ct.LocalTimestamp(datetime(2026, 10, 25, 1, 30), "Europe/London").to_utc(
            ambiguous="raise"
        )

    with pytest.raises(cx.InvalidDateRangeError):
        ct.DateRange(date(2026, 2, 1), date(2026, 1, 1))

    with pytest.raises(cx.IncompatibleIntervalError):
        ct.IntervalSet(
            [
                ct.DateRange(date(2026, 1, 1), date(2026, 1, 2)),
                ct.TimeInterval(
                    ct.UTCTimestamp.from_iso("2026-01-01T00:00:00Z"),
                    ct.UTCTimestamp.from_iso("2026-01-02T00:00:00Z"),
                ),
            ]
        )

    with pytest.raises(cx.InvalidHolidayRuleError) as hr_exc:
        ct.HolidayRule(name="BrokenRule")
    assert hr_exc.value.calculation_rule == "BrokenRule"

    with pytest.raises(cx.InvalidDateRuleError) as dr_exc:
        ct.DateRule(name="BrokenAnchor", anchor="unknown_anchor")
    assert dr_exc.value.calculation_rule == "BrokenAnchor"

    cal = ct.CalendarDefinition(
        calendar_id="TEST_CAL",
        name="Test Calendar",
        calendar_type=ce.CalendarType.BUSINESS,
        timezone="UTC",
        weekmask=ct.WeekMask.MON_FRI,
        holiday_rules=(),
        session_templates=(),
        overrides=(),
        valid_from=date(2020, 1, 1),
        valid_to=date(2025, 12, 31),
        version="2025.1",
        provenance=ct.CalendarProvenance(source="Unit Test"),
    )
    with pytest.raises(cx.DateOutOfRangeError) as oor_exc:
        cal.is_business_day(date(2026, 1, 5))
    assert oor_exc.value.calendar_id == "TEST_CAL"
    assert oor_exc.value.requested_date == date(2026, 1, 5)
    assert oor_exc.value.version == "2025.1"

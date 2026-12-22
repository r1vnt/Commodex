from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.conventions.day_count import (
    DayCountContext,
    DayCountConvention,
    DayCountIssue,
    DayCountRegistry,
    DayCountValidationError,
    actual_days,
    check_calculator,
    validate_context,
    validate_definition,
    validate_options,
    validate_period,
    validate_registry,
)
from commodex.core.conventions.exceptions import InvalidDayCountError

CAL = BusinessDayCalendar()


def test_error_hierarchy():
    assert issubclass(DayCountValidationError, InvalidDayCountError)
    assert issubclass(DayCountValidationError, ValueError)


def test_validate_period():
    validate_period(date(2024, 1, 1), date(2023, 1, 1))  # reversed is allowed
    validate_period(datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 2, tzinfo=UTC))
    with pytest.raises(DayCountValidationError, match="both"):
        validate_period(date(2024, 1, 1), datetime(2024, 1, 2, tzinfo=UTC))
    with pytest.raises(DayCountValidationError, match="timezone-aware"):
        validate_period(datetime(2024, 1, 1), datetime(2024, 1, 2))
    with pytest.raises(DayCountValidationError, match="start"):
        validate_period("2024-01-01", date(2024, 1, 2))


def test_validate_options():
    assert validate_options("act/360").convention_id == "ACT/360"
    with pytest.raises(DayCountValidationError, match="Unexpected") as info:
        validate_options("ACT/360", {"frequency": 2})
    assert info.value.field == "frequency"
    with pytest.raises(DayCountValidationError, match="requires") as info:
        validate_options("BUS/252", {})
    assert info.value.field == "calendar"
    assert validate_options("BUS/252", {}, require_complete=False).convention_id == "BUS/252"
    validate_options("ACT/ACT ICMA", {"frequency": 2, "reference_start": date(2024, 1, 1)},
                     require_complete=False)
    with pytest.raises(DayCountValidationError, match="Unknown"):
        validate_options("NOT A CONVENTION")


def test_validate_context_ignores_runtime_fields():
    validate_context("ACT/360", DayCountContext(calendar=CAL))
    with pytest.raises(DayCountValidationError):
        validate_context("ACT/360", DayCountContext(frequency=4))
    with pytest.raises(TypeError):
        validate_context("ACT/360", {"frequency": 4})  # type: ignore[arg-type]


def test_validate_definition():
    validate_definition(DayCountConvention("OK", lambda s, e, *, basis=1: Decimal(0)))
    with pytest.raises(DayCountValidationError, match="positionally"):
        validate_definition(DayCountConvention("ONE", lambda s: Decimal(0)))
    with pytest.raises(DayCountValidationError, match="positional-only"):
        def three(start, end, basis, /):
            return Decimal(0)
        validate_definition(DayCountConvention("THREE", three))
    with pytest.raises(TypeError):
        validate_definition("ACT/360")  # type: ignore[arg-type]


def test_check_calculator_passes_builtins_and_reports_defects():
    assert check_calculator("ACT/365F") == ()
    assert check_calculator("BUS/252", calendar=CAL) == ()

    def broken(start, end):
        return Decimal(abs((end - start).days)) / 360  # loses the sign

    issues = check_calculator(DayCountConvention("BROKEN", broken, actual_days))
    assert issues and all(isinstance(i, DayCountIssue) for i in issues)
    assert {i.check for i in issues} == {"antisymmetric", "sign"}

    def floaty(start, end):
        return (end - start).days / 360

    assert {i.check for i in check_calculator(DayCountConvention("F", floaty))} == {"type"}

    def boom(start, end):
        raise RuntimeError("bad")

    assert {i.check for i in check_calculator(DayCountConvention("B", boom))} == {"error"}


def test_rejections_are_optional():
    feb = [(date(2024, 1, 31), date(2024, 2, 29))]
    assert [i.check for i in check_calculator("30E/360 ISDA", feb)] == ["rejected"]
    assert check_calculator("30E/360 ISDA", feb, report_rejections=False) == ()


def test_validate_registry():
    assert validate_registry() == ()
    registry = DayCountRegistry()
    registry.register(DayCountConvention("ABS", lambda s, e: Decimal(abs((e - s).days)), actual_days))
    problems = validate_registry(registry)
    assert problems and {p.convention_id for p in problems} == {"ABS"}

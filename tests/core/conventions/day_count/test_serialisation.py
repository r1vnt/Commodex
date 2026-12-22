import json
from datetime import UTC, date, datetime
from decimal import Decimal
from fractions import Fraction

import pytest

from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.conventions.day_count import (
    CountBasis,
    DayCountContext,
    DayCountConvention,
    DayCountRegistry,
    DayCountResult,
    DayCountSerialisationError,
    actual_360,
)
from commodex.core.conventions.day_count import serialisation as ser
from commodex.core.conventions.enums import IntervalBoundary
from commodex.core.conventions.exceptions import ConventionSerialisationError


def test_convention_round_trip_by_reference():
    registry = DayCountRegistry()
    act = registry.get("ACT/360")
    data = ser.to_dict(act)
    assert data == {"type": "day_count_convention", "schema_version": "1", "convention_id": "ACT/360"}
    assert ser.from_dict(data, registry=registry) is act

    custom = DayCountConvention("DESK/360", actual_360)
    with pytest.raises(DayCountSerialisationError, match="resolve"):
        ser.from_dict(ser.to_dict(custom), registry=registry)
    registry.register(custom)
    assert ser.from_json(ser.to_json(custom), registry=registry) is custom


def test_context_round_trip_is_lossless():
    ctx = DayCountContext(
        denominator=Decimal("365.25"),
        frequency=2,
        next_coupon_date=date(2024, 7, 1),
        reference_periods=((date(2024, 1, 1), date(2024, 7, 1)),),
        end_of_month=True,
        boundary=IntervalBoundary.CLOSED_OPEN if hasattr(IntervalBoundary, "CLOSED_OPEN")
        else list(IntervalBoundary)[0],
    )
    text = ser.to_json(ctx)
    assert json.loads(text)["denominator"] == {"decimal": "365.25"}
    assert ser.from_json(text) == ctx

    for denominator in (360, Fraction(1461, 4), 365.0, "ACT/365F"):
        restored = ser.context_from_dict(ser.context_to_dict(DayCountContext(denominator=denominator)))
        assert restored.denominator == denominator and type(restored.denominator) is type(denominator)

    assert ser.context_to_dict(DayCountContext()) == {"type": "day_count_context", "schema_version": "1"}


def test_runtime_context_fields_need_explicit_drop():
    ctx = DayCountContext(frequency=4, calendar=BusinessDayCalendar())
    with pytest.raises(DayCountSerialisationError, match="drop_runtime"):
        ser.to_dict(ctx)
    restored = ser.from_dict(ser.to_dict(ctx, drop_runtime=True))
    assert restored == DayCountContext(frequency=4)


def test_result_round_trip_keeps_dates_datetimes_and_decimals():
    result = DayCountResult(
        "ACT/360", date(2024, 1, 1), date(2024, 2, 1),
        actual_days=31, convention_days=31, year_fraction=Decimal(31) / 360,
    )
    data = ser.result_to_dict(result)
    assert data["start"] == {"date": "2024-01-01"} and isinstance(data["year_fraction"], str)
    assert ser.result_from_dict(data) == result

    timed = DayCountResult(
        "ELAPSED_HOURS", datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 1, 6, tzinfo=UTC),
        basis=CountBasis.ELAPSED_HOURS, elapsed_seconds=Decimal(21600), hours=Decimal(6),
        calendar_id="UTC", calendar_version="1",
    )
    restored = ser.from_json(ser.to_json(timed))
    assert restored == timed and isinstance(restored.start, datetime)


def test_rejects_bad_payloads():
    assert issubclass(DayCountSerialisationError, ConventionSerialisationError)
    good = ser.to_dict(DayCountContext(frequency=2))
    with pytest.raises(DayCountSerialisationError, match="schema_version"):
        ser.from_dict({**good, "schema_version": "99"})
    with pytest.raises(DayCountSerialisationError, match="Unknown fields"):
        ser.from_dict({**good, "colour": "red"})
    with pytest.raises(DayCountSerialisationError, match="payload type"):
        ser.from_dict({"type": "nope"})
    with pytest.raises(DayCountSerialisationError, match="integer"):
        ser.from_dict({**good, "frequency": "2"})
    with pytest.raises(DayCountSerialisationError, match="Invalid JSON"):
        ser.from_json("{")
    with pytest.raises(DayCountSerialisationError, match="timezone-aware"):
        ser.result_to_dict(DayCountResult("X", datetime(2024, 1, 1), datetime(2024, 1, 2)))
    with pytest.raises(DayCountSerialisationError, match="Unsupported"):
        ser.to_dict(object())  # type: ignore[arg-type]

"""Unit tests for universal calendar constants and prohibition of pseudo-constants."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, timedelta

import pytest

import commodex.core.calendar.constants as cc


def test_gregorian_time_duration_futures_quarter_and_weekday_constants():
    assert cc.MONTHS_PER_YEAR == 12
    assert cc.QUARTERS_PER_YEAR == 4
    assert cc.MONTHS_PER_QUARTER == 3
    assert cc.DAYS_PER_WEEK == 7
    assert cc.MONTH_NUMBERS == tuple(range(1, 13))
    assert len(cc.MONTH_NAMES) == 12 and len(cc.MONTH_ABBREVIATIONS) == 12

    # Sub-hour time & fixed elapsed SI durations
    assert cc.SECONDS_PER_MINUTE == 60
    assert cc.MINUTES_PER_HOUR == 60
    assert cc.SECONDS_PER_HOUR == 3_600
    assert cc.MICROSECONDS_PER_SECOND == 1_000_000
    assert cc.MICROSECONDS_PER_HOUR == 3_600_000_000
    assert cc.NANOSECONDS_PER_SECOND == 1_000_000_000
    assert cc.ONE_ELAPSED_HOUR == timedelta(seconds=cc.SECONDS_PER_HOUR)

    # Standard futures month codes bijection (F, G, H, J, K, M, N, Q, U, V, X, Z)
    assert cc.FUTURES_MONTH_CODES == (
        "F",
        "G",
        "H",
        "J",
        "K",
        "M",
        "N",
        "Q",
        "U",
        "V",
        "X",
        "Z",
    )
    for m in range(1, 13):
        code = cc.FUTURES_MONTH_TO_CODE[m]
        assert cc.FUTURES_CODE_TO_MONTH[code] == m

    # Quarters partition months 1..12 cleanly
    flattened = tuple(m for q in cc.QUARTER_NUMBERS for m in cc.QUARTER_TO_MONTHS[q])
    assert flattened == cc.MONTH_NUMBERS
    assert all(cc.MONTH_TO_QUARTER[m] == (m - 1) // 3 + 1 for m in cc.MONTH_NUMBERS)

    # ISO (1..7) <-> Python (0..6) weekday bijection
    for py_wd in range(7):
        iso_wd = cc.PYTHON_WEEKDAY_TO_ISO[py_wd]
        assert iso_wd == py_wd + 1
        assert cc.ISO_WEEKDAY_TO_PYTHON[iso_wd] == py_wd
        assert cc.WEEKDAY_TOKEN_TO_PYTHON[cc.ISO_WEEKDAY_NAMES[iso_wd].lower()] == py_wd
        assert (
            cc.WEEKDAY_TOKEN_TO_PYTHON[cc.ISO_WEEKDAY_ABBREVIATIONS[iso_wd].lower()]
            == py_wd
        )


def test_utc_iso_formats_weekmasks_bounds_schemas_and_immutability():
    assert cc.CANONICAL_UTC_NAME == "UTC"
    assert cc.UTC_TZ is UTC
    assert (
        cc.UNIX_EPOCH_UTC.strftime(cc.ISO_UTC_TIMESTAMP_SECONDS_FORMAT)
        == "1970-01-01T00:00:00Z"
    )
    assert cc.UNIX_EPOCH_DATE.strftime(cc.ISO_DATE_FORMAT) == "1970-01-01"
    assert len(cc.SUPPORTED_ISO8601_FORMATS) >= 8

    assert cc.WEEKMASK_MONDAY_FRIDAY == (True, True, True, True, True, False, False)
    assert cc.WEEKMASK_ALL_DAYS == (True, True, True, True, True, True, True)
    assert cc.WEEKMASK_MONDAY_FRIDAY_BITSTRING == "1111100"
    assert cc.WEEKMASK_ALL_DAYS_BITSTRING == "1111111"

    assert cc.MIN_SUPPORTED_DATE == date(1583, 1, 1)
    assert cc.MAX_SUPPORTED_DATE == date(9999, 12, 31)
    assert (
        cc.MIN_SUPPORTED_UTC_DATETIME
        < cc.UNIX_EPOCH_UTC
        < cc.MAX_SUPPORTED_UTC_DATETIME
    )
    assert cc.CALENDAR_SCHEMA_VERSION in cc.SUPPORTED_CALENDAR_SCHEMA_VERSIONS
    assert (
        cc.REFERENCE_DATA_SCHEMA_VERSION in cc.SUPPORTED_REFERENCE_DATA_SCHEMA_VERSIONS
    )
    assert cc.SYSTEM_CALENDAR_ALL_DAYS in cc.RESERVED_SYSTEM_CALENDAR_IDS

    # Every exported mapping or set in constants.py must be strictly immutable
    for name in cc.__all__:
        val = getattr(cc, name)
        assert not isinstance(val, (list, dict, set)), (
            f"{name} is mutable ({type(val).__name__})"
        )
        if isinstance(val, Mapping):
            with pytest.raises(TypeError):
                val["mutated"] = "bad"  # type: ignore[index]


def test_forbidden_calendar_and_dst_dependent_assumptions_are_absent():
    """Ensure constants.py never introduces misleading calendar- or DST-dependent pseudo-constants."""
    forbidden_substrings = (
        "HOURS_PER_DAY",
        "SECONDS_PER_DAY",
        "MINUTES_PER_DAY",
        "DAYS_PER_YEAR",
        "DAYS_PER_MONTH",
        "TRADING_DAYS_PER_YEAR",
        "BUSINESS_DAYS_PER_YEAR",
        "WEEKEND_DAYS",
        "GAS_DAY_START",
        "PEAKLOAD",
    )
    exported = set(dir(cc))
    for bad in forbidden_substrings:
        assert not any(bad in sym.upper() for sym in exported), (
            f"Forbidden assumption found matching {bad!r}"
        )

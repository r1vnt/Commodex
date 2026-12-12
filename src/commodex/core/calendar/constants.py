"""Universal calendar constants and genuinely fixed temporal conventions.

This module intentionally excludes calendar-, market-, DST-, and leap-year-dependent
quantities (such as elapsed hours per calendar day, days per year/month, trading days
per year, weekend day sets, gas-day start times, or power peakload windows) so fixed
elapsed-duration arithmetic and calendar-relative arithmetic remain strictly distinct.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta, timezone
from types import MappingProxyType
from typing import Final
from zoneinfo import ZoneInfo

# ---------------------------------------------------------------------------
# 1. Gregorian Calendar Structure
# ---------------------------------------------------------------------------

MONTHS_PER_YEAR: Final[int] = 12
QUARTERS_PER_YEAR: Final[int] = 4
MONTHS_PER_QUARTER: Final[int] = 3
DAYS_PER_WEEK: Final[int] = 7
GREGORIAN_REFORM_FIRST_FULL_YEAR: Final[int] = 1583
CIVIL_CALENDAR_SYSTEM: Final[str] = "proleptic_gregorian"
MIN_CIVIL_YEAR: Final[int] = 1
MAX_CIVIL_YEAR: Final[int] = 9999
MIN_CIVIL_DATE: Final[date] = date.min
MAX_CIVIL_DATE: Final[date] = date.max

MONTH_NUMBERS: Final[tuple[int, ...]] = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12)

MONTH_NAMES: Final[Mapping[int, str]] = MappingProxyType(
    {
        1: "January",
        2: "February",
        3: "March",
        4: "April",
        5: "May",
        6: "June",
        7: "July",
        8: "August",
        9: "September",
        10: "October",
        11: "November",
        12: "December",
    }
)

MONTH_ABBREVIATIONS: Final[Mapping[int, str]] = MappingProxyType(
    {
        1: "Jan",
        2: "Feb",
        3: "Mar",
        4: "Apr",
        5: "May",
        6: "Jun",
        7: "Jul",
        8: "Aug",
        9: "Sep",
        10: "Oct",
        11: "Nov",
        12: "Dec",
    }
)


# ---------------------------------------------------------------------------
# 2. Sub-Hour Time Subdivisions & Fixed Elapsed SI Durations
#    (Note: Calendar days do NOT have a fixed elapsed hour/second count due to DST.)
# ---------------------------------------------------------------------------

SECONDS_PER_MINUTE: Final[int] = 60
MINUTES_PER_HOUR: Final[int] = 60
MILLISECONDS_PER_SECOND: Final[int] = 1_000
MICROSECONDS_PER_MILLISECOND: Final[int] = 1_000
MICROSECONDS_PER_SECOND: Final[int] = 1_000_000
NANOSECONDS_PER_MICROSECOND: Final[int] = 1_000
NANOSECONDS_PER_SECOND: Final[int] = 1_000_000_000

SECONDS_PER_HOUR: Final[int] = SECONDS_PER_MINUTE * MINUTES_PER_HOUR
MICROSECONDS_PER_HOUR: Final[int] = SECONDS_PER_HOUR * MICROSECONDS_PER_SECOND

ZERO_TIMEDELTA: Final[timedelta] = timedelta(0)
ONE_MICROSECOND: Final[timedelta] = timedelta(microseconds=1)
ONE_SECOND: Final[timedelta] = timedelta(seconds=1)
ONE_MINUTE: Final[timedelta] = timedelta(minutes=1)
ONE_ELAPSED_HOUR: Final[timedelta] = timedelta(hours=1)


# ---------------------------------------------------------------------------
# 3. Standard Futures Delivery Month Codes (F, G, H, J, K, M, N, Q, U, V, X, Z)
# ---------------------------------------------------------------------------

FUTURES_MONTH_CODES: Final[tuple[str, ...]] = (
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

FUTURES_MONTH_TO_CODE: Final[Mapping[int, str]] = MappingProxyType(
    {
        1: "F",
        2: "G",
        3: "H",
        4: "J",
        5: "K",
        6: "M",
        7: "N",
        8: "Q",
        9: "U",
        10: "V",
        11: "X",
        12: "Z",
    }
)

FUTURES_CODE_TO_MONTH: Final[Mapping[str, int]] = MappingProxyType(
    {code: month for month, code in FUTURES_MONTH_TO_CODE.items()}
)


# ---------------------------------------------------------------------------
# 4. Calendar Quarters
# ---------------------------------------------------------------------------

QUARTER_NUMBERS: Final[tuple[int, int, int, int]] = (1, 2, 3, 4)

QUARTER_TO_MONTHS: Final[Mapping[int, tuple[int, int, int]]] = MappingProxyType(
    {
        1: (1, 2, 3),
        2: (4, 5, 6),
        3: (7, 8, 9),
        4: (10, 11, 12),
    }
)

MONTH_TO_QUARTER: Final[Mapping[int, int]] = MappingProxyType(
    {
        month: quarter
        for quarter, months in QUARTER_TO_MONTHS.items()
        for month in months
    }
)


# ---------------------------------------------------------------------------
# 5. ISO 8601 & Python Weekday Mappings (Mon..Sun; no hardcoded weekend set)
# ---------------------------------------------------------------------------

MONDAY: Final[int] = 0
TUESDAY: Final[int] = 1
WEDNESDAY: Final[int] = 2
THURSDAY: Final[int] = 3
FRIDAY: Final[int] = 4
SATURDAY: Final[int] = 5
SUNDAY: Final[int] = 6

ISO_MONDAY: Final[int] = 1
ISO_TUESDAY: Final[int] = 2
ISO_WEDNESDAY: Final[int] = 3
ISO_THURSDAY: Final[int] = 4
ISO_FRIDAY: Final[int] = 5
ISO_SATURDAY: Final[int] = 6
ISO_SUNDAY: Final[int] = 7

PYTHON_WEEKDAY_TO_ISO: Final[Mapping[int, int]] = MappingProxyType(
    {
        0: 1,
        1: 2,
        2: 3,
        3: 4,
        4: 5,
        5: 6,
        6: 7,
    }
)

ISO_WEEKDAY_TO_PYTHON: Final[Mapping[int, int]] = MappingProxyType(
    {
        1: 0,
        2: 1,
        3: 2,
        4: 3,
        5: 4,
        6: 5,
        7: 6,
    }
)

ISO_WEEKDAY_NAMES: Final[Mapping[int, str]] = MappingProxyType(
    {
        1: "Monday",
        2: "Tuesday",
        3: "Wednesday",
        4: "Thursday",
        5: "Friday",
        6: "Saturday",
        7: "Sunday",
    }
)

ISO_WEEKDAY_ABBREVIATIONS: Final[Mapping[int, str]] = MappingProxyType(
    {
        1: "Mon",
        2: "Tue",
        3: "Wed",
        4: "Thu",
        5: "Fri",
        6: "Sat",
        7: "Sun",
    }
)

WEEKDAY_TOKEN_TO_PYTHON: Final[Mapping[str, int]] = MappingProxyType(
    {
        "mon": 0,
        "monday": 0,
        "tue": 1,
        "tues": 1,
        "tuesday": 1,
        "wed": 2,
        "wednesday": 2,
        "thu": 3,
        "thur": 3,
        "thurs": 3,
        "thursday": 3,
        "fri": 4,
        "friday": 4,
        "sat": 5,
        "saturday": 5,
        "sun": 6,
        "sunday": 6,
    }
)


# ---------------------------------------------------------------------------
# 6. Canonical UTC Representations & Epoch Anchors
# ---------------------------------------------------------------------------

CANONICAL_UTC_NAME: Final[str] = "UTC"
UTC_TZ: Final[timezone] = UTC
UTC_ZONEINFO: Final[ZoneInfo] = ZoneInfo("UTC")
UTC_ALIASES: Final[frozenset[str]] = frozenset(
    {
        "UTC",
        "Z",
        "ETC/UTC",
        "ETC/ZULU",
        "UTC+00:00",
        "+00:00",
    }
)

UNIX_EPOCH_DATE: Final[date] = date(1970, 1, 1)
UNIX_EPOCH_UTC: Final[datetime] = datetime(1970, 1, 1, 0, 0, 0, tzinfo=UTC)


# ---------------------------------------------------------------------------
# 7. Supported ISO 8601 Date, Time, and Timestamp Formats
# ---------------------------------------------------------------------------

ISO_DATE_FORMAT: Final[str] = "%Y-%m-%d"
ISO_COMPACT_DATE_FORMAT: Final[str] = "%Y%m%d"
ISO_YEAR_MONTH_FORMAT: Final[str] = "%Y-%m"
ISO_TIME_MINUTES_FORMAT: Final[str] = "%H:%M"
ISO_TIME_SECONDS_FORMAT: Final[str] = "%H:%M:%S"
ISO_TIME_MICROSECONDS_FORMAT: Final[str] = "%H:%M:%S.%f"
ISO_UTC_TIMESTAMP_SECONDS_FORMAT: Final[str] = "%Y-%m-%dT%H:%M:%SZ"
ISO_UTC_TIMESTAMP_MICROSECONDS_FORMAT: Final[str] = "%Y-%m-%dT%H:%M:%S.%fZ"
ISO_OFFSET_TIMESTAMP_SECONDS_FORMAT: Final[str] = "%Y-%m-%dT%H:%M:%S%z"
ISO_OFFSET_TIMESTAMP_MICROSECONDS_FORMAT: Final[str] = "%Y-%m-%dT%H:%M:%S.%f%z"

SUPPORTED_ISO8601_FORMATS: Final[tuple[str, ...]] = (
    ISO_DATE_FORMAT,
    ISO_COMPACT_DATE_FORMAT,
    ISO_YEAR_MONTH_FORMAT,
    ISO_TIME_MINUTES_FORMAT,
    ISO_TIME_SECONDS_FORMAT,
    ISO_TIME_MICROSECONDS_FORMAT,
    ISO_UTC_TIMESTAMP_SECONDS_FORMAT,
    ISO_UTC_TIMESTAMP_MICROSECONDS_FORMAT,
    ISO_OFFSET_TIMESTAMP_SECONDS_FORMAT,
    ISO_OFFSET_TIMESTAMP_MICROSECONDS_FORMAT,
)


# ---------------------------------------------------------------------------
# 8. Default Weekmasks (Explicit Presets, Not Universal Weekend Assumptions)
# ---------------------------------------------------------------------------

WEEKMASK_MONDAY_FRIDAY: Final[tuple[bool, bool, bool, bool, bool, bool, bool]] = (
    True,
    True,
    True,
    True,
    True,
    False,
    False,
)
WEEKMASK_ALL_DAYS: Final[tuple[bool, bool, bool, bool, bool, bool, bool]] = (
    True,
    True,
    True,
    True,
    True,
    True,
    True,
)
WEEKMASK_MONDAY_FRIDAY_BITSTRING: Final[str] = "1111100"
WEEKMASK_ALL_DAYS_BITSTRING: Final[str] = "1111111"


# ---------------------------------------------------------------------------
# 9. Numerical & Horizon Bounds
# ---------------------------------------------------------------------------

# Legacy default calendar-data validation bounds. These are not a civil-date
# cutover, nor evidence of historical/future market schedule availability.
MIN_SUPPORTED_YEAR: Final[int] = GREGORIAN_REFORM_FIRST_FULL_YEAR
MAX_SUPPORTED_YEAR: Final[int] = 9999

MIN_SUPPORTED_DATE: Final[date] = date(MIN_SUPPORTED_YEAR, 1, 1)
MAX_SUPPORTED_DATE: Final[date] = date(MAX_SUPPORTED_YEAR, 12, 31)

MIN_SUPPORTED_UTC_DATETIME: Final[datetime] = datetime(
    MIN_SUPPORTED_YEAR,
    1,
    1,
    0,
    0,
    0,
    tzinfo=UTC,
)
MAX_SUPPORTED_UTC_DATETIME: Final[datetime] = datetime(
    MAX_SUPPORTED_YEAR,
    12,
    31,
    23,
    59,
    59,
    999999,
    tzinfo=UTC,
)

MAX_CALENDAR_OFFSET_DAYS: Final[int] = 365_250
MAX_BUSINESS_DAY_SEARCH_DAYS: Final[int] = 366


# ---------------------------------------------------------------------------
# 10. Serialisation & Reference-Data Schema Versions
# ---------------------------------------------------------------------------

CALENDAR_SCHEMA_VERSION: Final[int] = 1
SUPPORTED_CALENDAR_SCHEMA_VERSIONS: Final[frozenset[int]] = frozenset({1})

REFERENCE_DATA_SCHEMA_VERSION: Final[str] = "1.0"
SUPPORTED_REFERENCE_DATA_SCHEMA_VERSIONS: Final[frozenset[str]] = frozenset({"1.0"})

CALENDAR_HASH_ALGORITHM: Final[str] = "sha256"


# ---------------------------------------------------------------------------
# 11. Reserved System Calendar Identifiers
# ---------------------------------------------------------------------------

SYSTEM_CALENDAR_ALL_DAYS: Final[str] = "SYSTEM:ALL_DAYS"
SYSTEM_CALENDAR_MON_FRI: Final[str] = "SYSTEM:MON_FRI"
SYSTEM_CALENDAR_UTC_CONTINUOUS: Final[str] = "SYSTEM:UTC_CONTINUOUS"
SYSTEM_CALENDAR_UNADJUSTED: Final[str] = "SYSTEM:UNADJUSTED"

RESERVED_SYSTEM_CALENDAR_IDS: Final[frozenset[str]] = frozenset(
    {
        SYSTEM_CALENDAR_ALL_DAYS,
        SYSTEM_CALENDAR_MON_FRI,
        SYSTEM_CALENDAR_UTC_CONTINUOUS,
        SYSTEM_CALENDAR_UNADJUSTED,
    }
)


__all__ = (
    "CALENDAR_HASH_ALGORITHM",
    "CALENDAR_SCHEMA_VERSION",
    "CANONICAL_UTC_NAME",
    "CIVIL_CALENDAR_SYSTEM",
    "DAYS_PER_WEEK",
    "FRIDAY",
    "FUTURES_CODE_TO_MONTH",
    "FUTURES_MONTH_CODES",
    "FUTURES_MONTH_TO_CODE",
    "GREGORIAN_REFORM_FIRST_FULL_YEAR",
    "ISO_COMPACT_DATE_FORMAT",
    "ISO_DATE_FORMAT",
    "ISO_FRIDAY",
    "ISO_MONDAY",
    "ISO_OFFSET_TIMESTAMP_MICROSECONDS_FORMAT",
    "ISO_OFFSET_TIMESTAMP_SECONDS_FORMAT",
    "ISO_SATURDAY",
    "ISO_SUNDAY",
    "ISO_THURSDAY",
    "ISO_TIME_MICROSECONDS_FORMAT",
    "ISO_TIME_MINUTES_FORMAT",
    "ISO_TIME_SECONDS_FORMAT",
    "ISO_TUESDAY",
    "ISO_UTC_TIMESTAMP_MICROSECONDS_FORMAT",
    "ISO_UTC_TIMESTAMP_SECONDS_FORMAT",
    "ISO_WEDNESDAY",
    "ISO_WEEKDAY_ABBREVIATIONS",
    "ISO_WEEKDAY_NAMES",
    "ISO_WEEKDAY_TO_PYTHON",
    "ISO_YEAR_MONTH_FORMAT",
    "MAX_BUSINESS_DAY_SEARCH_DAYS",
    "MAX_CALENDAR_OFFSET_DAYS",
    "MAX_CIVIL_DATE",
    "MAX_CIVIL_YEAR",
    "MAX_SUPPORTED_DATE",
    "MAX_SUPPORTED_UTC_DATETIME",
    "MAX_SUPPORTED_YEAR",
    "MICROSECONDS_PER_HOUR",
    "MICROSECONDS_PER_MILLISECOND",
    "MICROSECONDS_PER_SECOND",
    "MILLISECONDS_PER_SECOND",
    "MINUTES_PER_HOUR",
    "MIN_CIVIL_DATE",
    "MIN_CIVIL_YEAR",
    "MIN_SUPPORTED_DATE",
    "MIN_SUPPORTED_UTC_DATETIME",
    "MIN_SUPPORTED_YEAR",
    "MONDAY",
    "MONTHS_PER_QUARTER",
    "MONTHS_PER_YEAR",
    "MONTH_ABBREVIATIONS",
    "MONTH_NAMES",
    "MONTH_NUMBERS",
    "MONTH_TO_QUARTER",
    "NANOSECONDS_PER_MICROSECOND",
    "NANOSECONDS_PER_SECOND",
    "ONE_ELAPSED_HOUR",
    "ONE_MICROSECOND",
    "ONE_MINUTE",
    "ONE_SECOND",
    "PYTHON_WEEKDAY_TO_ISO",
    "QUARTERS_PER_YEAR",
    "QUARTER_NUMBERS",
    "QUARTER_TO_MONTHS",
    "REFERENCE_DATA_SCHEMA_VERSION",
    "RESERVED_SYSTEM_CALENDAR_IDS",
    "SATURDAY",
    "SECONDS_PER_HOUR",
    "SECONDS_PER_MINUTE",
    "SUNDAY",
    "SUPPORTED_CALENDAR_SCHEMA_VERSIONS",
    "SUPPORTED_ISO8601_FORMATS",
    "SUPPORTED_REFERENCE_DATA_SCHEMA_VERSIONS",
    "SYSTEM_CALENDAR_ALL_DAYS",
    "SYSTEM_CALENDAR_MON_FRI",
    "SYSTEM_CALENDAR_UNADJUSTED",
    "SYSTEM_CALENDAR_UTC_CONTINUOUS",
    "THURSDAY",
    "TUESDAY",
    "UNIX_EPOCH_DATE",
    "UNIX_EPOCH_UTC",
    "UTC_ALIASES",
    "UTC_TZ",
    "UTC_ZONEINFO",
    "WEDNESDAY",
    "WEEKDAY_TOKEN_TO_PYTHON",
    "WEEKMASK_ALL_DAYS",
    "WEEKMASK_ALL_DAYS_BITSTRING",
    "WEEKMASK_MONDAY_FRIDAY",
    "WEEKMASK_MONDAY_FRIDAY_BITSTRING",
    "ZERO_TIMEDELTA",
)

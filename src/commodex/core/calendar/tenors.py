"""Universal commodity contract tenor representations and calendar arithmetic engine.

Canonical tenor objects are notation-independent and preserve strict semantic
distinctions: absolute vs. relative tenors, contractual delivery periods vs.
prompt dates vs. listing eligibility, and fixed elapsed durations vs.
calendar-relative index arithmetic.
"""

from __future__ import annotations

import itertools
from calendar import monthrange
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from typing import Any

from .enums import TenorType
from .exceptions import (
    DuplicateTenorError,
    IncompatibleStripComponentsError,
    IncompatibleTenorError,
    InvalidSeasonError,
    InvalidStripError,
    InvalidTenorError,
    InvalidVintageError,
    InvalidWeekError,
    NonContiguousStripError,
    TenorOverflowError,
    UnresolvedRelativeTenorError,
)
from .prompts.enums import (
    AnchorType,
    FuturesMonthCode,
    LMEPromptType,
    TenorClassification,
    YearLabelPolicy,
)
from .timezones import get_timezone, localise
from .types import (
    CalendarProvenance,
    ContractTenor,
    DateRange,
    DeliveryPeriod,
    IntervalSet,
    TimeInterval,
    UTCTimestamp,
    YearMonth,
    YearQuarter,
    YearSeason,
)


def _exact_date(value: Any, label: str = "date") -> date:
    if type(value) is not date:
        raise InvalidTenorError(
            f"{label} must be an exact datetime.date, got {type(value).__name__}."
        )
    return value


def _exact_int(value: Any, label: str = "value") -> int:
    if type(value) is not int:
        raise InvalidTenorError(
            f"{label} must be an exact int, got {type(value).__name__}."
        )
    return value


def _nonempty_str(value: Any, label: str = "value") -> str:
    if type(value) is not str or not value.strip():
        raise InvalidTenorError(f"{label} must be a non-empty string.")
    return value.strip()


def _check_year(year: Any, label: str = "year") -> int:
    y = _exact_int(year, label)
    if not (1 <= y <= 9999):
        raise TenorOverflowError(f"{label} must lie in 1..9999, got {y}.")
    return y


def _iso_weeks_in_year(year: int) -> int:
    return date(year, 12, 28).isocalendar().week


# ---------------------------------------------------------------------------
# 1. Configurable Season Definitions
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SeasonDefinition:
    """Configurable seasonal contract period definition without universal date assumptions."""

    season_id: str
    name: str
    start_month: int
    start_day: int
    end_month: int
    end_day: int
    crosses_year_boundary: bool
    year_label_policy: YearLabelPolicy = YearLabelPolicy.START_YEAR
    calendar_id: str | None = None
    commodity_id: str | None = None
    effective_from: date = date(1900, 1, 1)
    effective_to: date | None = None
    provenance: CalendarProvenance | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "season_id", _nonempty_str(self.season_id, "season_id").upper()
        )
        object.__setattr__(self, "name", _nonempty_str(self.name, "name"))
        sm = _exact_int(self.start_month, "start_month")
        sd = _exact_int(self.start_day, "start_day")
        em = _exact_int(self.end_month, "end_month")
        ed = _exact_int(self.end_day, "end_day")
        if not (1 <= sm <= 12) or not (1 <= em <= 12):
            raise InvalidSeasonError(
                "Season start_month and end_month must lie in 1..12."
            )
        if not (1 <= sd <= monthrange(2024, sm)[1]) or not (
            1 <= ed <= monthrange(2024, em)[1]
        ):
            raise InvalidSeasonError(
                "Season start_day/end_day invalid for the specified month."
            )
        if type(self.crosses_year_boundary) is not bool:
            raise InvalidSeasonError("crosses_year_boundary must be a bool.")
        implied_cross = (em, ed) < (sm, sd)
        if self.crosses_year_boundary != implied_cross:
            raise InvalidSeasonError(
                f"crosses_year_boundary={self.crosses_year_boundary} disagrees with dates "
                f"{sm:02d}-{sd:02d}..{em:02d}-{ed:02d}."
            )
        object.__setattr__(
            self, "year_label_policy", YearLabelPolicy.from_wire(self.year_label_policy)
        )
        if self.calendar_id is not None:
            object.__setattr__(
                self, "calendar_id", _nonempty_str(self.calendar_id, "calendar_id")
            )
        if self.commodity_id is not None:
            object.__setattr__(
                self, "commodity_id", _nonempty_str(self.commodity_id, "commodity_id")
            )
        _exact_date(self.effective_from, "effective_from")
        if self.effective_to is not None:
            _exact_date(self.effective_to, "effective_to")
            if self.effective_to <= self.effective_from:
                raise InvalidSeasonError(
                    "SeasonDefinition effective_to must follow effective_from."
                )
        if self.provenance is not None and not isinstance(
            self.provenance, CalendarProvenance
        ):
            raise InvalidSeasonError(
                "SeasonDefinition.provenance must be CalendarProvenance or None."
            )

    def contains_month(self, month: int) -> bool:
        """Return ``True`` if calendar month (1..12) lies inside this season definition."""
        m = _exact_int(month, "month")
        if not (1 <= m <= 12):
            raise InvalidSeasonError("month must lie in 1..12.")
        if not self.crosses_year_boundary:
            return self.start_month <= m <= self.end_month
        return m >= self.start_month or m <= self.end_month

    def bounds_for_label_year(self, label_year: int) -> DateRange:
        y = _check_year(label_year, "label_year")
        if not self.crosses_year_boundary:
            start_y, end_y = y, y
        elif self.year_label_policy == YearLabelPolicy.END_YEAR:
            start_y, end_y = y - 1, y
        else:
            start_y, end_y = y, y + 1
        if not (1 <= start_y <= 9999 and 1 <= end_y <= 9999):
            raise TenorOverflowError("Season bounds exceed Gregorian year 1..9999.")
        sd = min(self.start_day, monthrange(start_y, self.start_month)[1])
        ed = min(self.end_day, monthrange(end_y, self.end_month)[1])
        start_d = date(start_y, self.start_month, sd)
        end_inclusive = date(end_y, self.end_month, ed)
        if end_inclusive == date.max:
            raise TenorOverflowError("Cannot form half-open upper bound past date.max.")
        return DateRange(start_d, end_inclusive + timedelta(days=1))


EUROPEAN_GAS_SUMMER = SeasonDefinition(
    season_id="EU_GAS_SUMMER",
    name="Summer",
    start_month=4,
    start_day=1,
    end_month=9,
    end_day=30,
    crosses_year_boundary=False,
    year_label_policy=YearLabelPolicy.START_YEAR,
    commodity_id="NATURAL_GAS",
)

EUROPEAN_GAS_WINTER = SeasonDefinition(
    season_id="EU_GAS_WINTER",
    name="Winter",
    start_month=10,
    start_day=1,
    end_month=3,
    end_day=31,
    crosses_year_boundary=True,
    year_label_policy=YearLabelPolicy.START_YEAR,
    commodity_id="NATURAL_GAS",
)

NORTH_AMERICAN_INJECTION = SeasonDefinition(
    season_id="NA_GAS_INJECTION",
    name="Injection",
    start_month=4,
    start_day=1,
    end_month=10,
    end_day=31,
    crosses_year_boundary=False,
    year_label_policy=YearLabelPolicy.START_YEAR,
    commodity_id="NATURAL_GAS",
)

NORTH_AMERICAN_WITHDRAWAL = SeasonDefinition(
    season_id="NA_GAS_WITHDRAWAL",
    name="Withdrawal",
    start_month=11,
    start_day=1,
    end_month=3,
    end_day=31,
    crosses_year_boundary=True,
    year_label_policy=YearLabelPolicy.START_YEAR,
    commodity_id="NATURAL_GAS",
)

DEFAULT_SEASON_DEFINITIONS: dict[str, SeasonDefinition] = {
    "SUM": EUROPEAN_GAS_SUMMER,
    "SUMMER": EUROPEAN_GAS_SUMMER,
    "EU_GAS_SUMMER": EUROPEAN_GAS_SUMMER,
    "WIN": EUROPEAN_GAS_WINTER,
    "WINTER": EUROPEAN_GAS_WINTER,
    "EU_GAS_WINTER": EUROPEAN_GAS_WINTER,
    "INJ": NORTH_AMERICAN_INJECTION,
    "INJECTION": NORTH_AMERICAN_INJECTION,
    "NA_GAS_INJECTION": NORTH_AMERICAN_INJECTION,
    "WD": NORTH_AMERICAN_WITHDRAWAL,
    "WITHDRAWAL": NORTH_AMERICAN_WITHDRAWAL,
    "NA_GAS_WITHDRAWAL": NORTH_AMERICAN_WITHDRAWAL,
}


# ---------------------------------------------------------------------------
# 2. Canonical Absolute & Operational Tenor Classes
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, order=True)
class YearHalf:
    """Absolute Gregorian half-year ``(year, half)`` where ``half in {1, 2}``."""

    year: int
    half: int

    def __post_init__(self) -> None:
        _check_year(self.year, "YearHalf.year")
        h = _exact_int(self.half, "YearHalf.half")
        if h not in (1, 2):
            raise InvalidTenorError(f"YearHalf.half must be 1 or 2, got {h}.")

    @property
    def quarters(self) -> tuple[YearQuarter, YearQuarter]:
        first_q = 1 if self.half == 1 else 3
        return (YearQuarter(self.year, first_q), YearQuarter(self.year, first_q + 1))

    @property
    def months(self) -> tuple[YearMonth, ...]:
        start_m = 1 if self.half == 1 else 7
        return tuple(YearMonth(self.year, start_m + i) for i in range(6))

    def offset(self, half_years: int) -> YearHalf:
        delta = _exact_int(half_years, "half_years")
        total = ((self.year - 1) * 2 + (self.half - 1)) + delta
        new_year_zero, zero_h = divmod(total, 2)
        new_year = new_year_zero + 1
        if not (1 <= new_year <= 9999):
            raise TenorOverflowError(f"YearHalf offset {half_years} overflows 1..9999.")
        return YearHalf(new_year, zero_h + 1)

    def to_date_range(self) -> DateRange:
        m = self.months
        return DateRange(m[0].start_date, m[-1].end_date_exclusive)

    def __str__(self) -> str:
        return f"H{self.half}-{self.year:04d}"


@dataclass(frozen=True, slots=True, order=True)
class CalendarYear:
    """Absolute Gregorian calendar year ``CAL YYYY``."""

    year: int

    def __post_init__(self) -> None:
        _check_year(self.year, "CalendarYear.year")

    @property
    def halves(self) -> tuple[YearHalf, YearHalf]:
        return (YearHalf(self.year, 1), YearHalf(self.year, 2))

    @property
    def quarters(self) -> tuple[YearQuarter, YearQuarter, YearQuarter, YearQuarter]:
        return tuple(YearQuarter(self.year, q) for q in (1, 2, 3, 4))  # type: ignore[return-value]

    @property
    def months(self) -> tuple[YearMonth, ...]:
        return tuple(YearMonth(self.year, m) for m in range(1, 13))

    def offset(self, years: int) -> CalendarYear:
        delta = _exact_int(years, "years")
        return CalendarYear(_check_year(self.year + delta, "CalendarYear.year"))

    def to_date_range(self) -> DateRange:
        if self.year == 9999:
            return DateRange(date(9999, 1, 1), date(9999, 12, 31))
        return DateRange(date(self.year, 1, 1), date(self.year + 1, 1, 1))

    def __str__(self) -> str:
        return f"CAL{self.year:04d}"


@dataclass(frozen=True, slots=True, order=True)
class MultiYear:
    """Contiguous span of full calendar years ``start_year..end_year`` inclusive."""

    start_year: int
    end_year: int

    def __post_init__(self) -> None:
        sy = _check_year(self.start_year, "MultiYear.start_year")
        ey = _check_year(self.end_year, "MultiYear.end_year")
        if sy > ey:
            raise InvalidTenorError(f"MultiYear start_year ({sy}) > end_year ({ey}).")

    @property
    def years(self) -> tuple[CalendarYear, ...]:
        return tuple(CalendarYear(y) for y in range(self.start_year, self.end_year + 1))

    def to_date_range(self) -> DateRange:
        end_exclusive = (
            date(9999, 12, 31)
            if self.end_year == 9999
            else date(self.end_year + 1, 1, 1)
        )
        return DateRange(date(self.start_year, 1, 1), end_exclusive)

    def __str__(self) -> str:
        return f"CAL{self.start_year:04d}-{self.end_year:04d}"


@dataclass(frozen=True, slots=True, order=True)
class BimonthlyTenor:
    """Two-month calendar tenor ``period in 1..6`` (Jan-Feb, Mar-Apr, ..., Nov-Dec)."""

    year: int
    period: int

    def __post_init__(self) -> None:
        _check_year(self.year, "BimonthlyTenor.year")
        p = _exact_int(self.period, "BimonthlyTenor.period")
        if not 1 <= p <= 6:
            raise InvalidTenorError(f"BimonthlyTenor.period must lie in 1..6, got {p}.")

    @property
    def months(self) -> tuple[YearMonth, YearMonth]:
        first = (self.period - 1) * 2 + 1
        return (YearMonth(self.year, first), YearMonth(self.year, first + 1))

    def offset(self, steps: int) -> BimonthlyTenor:
        delta = _exact_int(steps, "steps")
        total = ((self.year - 1) * 6 + (self.period - 1)) + delta
        new_year_zero, zero_p = divmod(total, 6)
        return BimonthlyTenor(_check_year(new_year_zero + 1), zero_p + 1)

    def to_date_range(self) -> DateRange:
        m1, m2 = self.months
        return DateRange(m1.start_date, m2.end_date_exclusive)


@dataclass(frozen=True, slots=True, order=True)
class FourMonthlyTenor:
    """Four-month calendar tenor ``period in 1..3`` (Jan-Apr, May-Aug, Sep-Dec)."""

    year: int
    period: int

    def __post_init__(self) -> None:
        _check_year(self.year, "FourMonthlyTenor.year")
        p = _exact_int(self.period, "FourMonthlyTenor.period")
        if not 1 <= p <= 3:
            raise InvalidTenorError(
                f"FourMonthlyTenor.period must lie in 1..3, got {p}."
            )

    @property
    def months(self) -> tuple[YearMonth, ...]:
        first = (self.period - 1) * 4 + 1
        return tuple(YearMonth(self.year, first + i) for i in range(4))

    def offset(self, steps: int) -> FourMonthlyTenor:
        delta = _exact_int(steps, "steps")
        total = ((self.year - 1) * 3 + (self.period - 1)) + delta
        new_year_zero, zero_p = divmod(total, 3)
        return FourMonthlyTenor(_check_year(new_year_zero + 1), zero_p + 1)

    def to_date_range(self) -> DateRange:
        ms = self.months
        return DateRange(ms[0].start_date, ms[-1].end_date_exclusive)


@dataclass(frozen=True, slots=True, order=True)
class ISOWeek:
    """Absolute ISO 8601 week ``(year, week)`` covering Monday..Sunday half-open."""

    year: int
    week: int

    def __post_init__(self) -> None:
        y = _check_year(self.year, "ISOWeek.year")
        w = _exact_int(self.week, "ISOWeek.week")
        max_w = _iso_weeks_in_year(y)
        if not (1 <= w <= max_w):
            raise InvalidWeekError(
                f"ISO week {w} is invalid for year {y} (max {max_w})."
            )

    @property
    def start_date(self) -> date:
        return date.fromisocalendar(self.year, self.week, 1)

    @property
    def end_date_exclusive(self) -> date:
        start = self.start_date
        if start.toordinal() + 7 > date.max.toordinal():
            raise TenorOverflowError("ISOWeek end overflows date.max.")
        return start + timedelta(days=7)

    @classmethod
    def from_date(cls, d: date) -> ISOWeek:
        iso = _exact_date(d).isocalendar()
        return cls(iso.year, iso.week)

    def offset(self, weeks: int) -> ISOWeek:
        delta = _exact_int(weeks, "weeks")
        ordinal = self.start_date.toordinal() + 7 * delta
        if not (date.min.toordinal() <= ordinal <= date.max.toordinal()):
            raise TenorOverflowError(
                f"ISOWeek offset {weeks} overflows Gregorian bounds."
            )
        return ISOWeek.from_date(date.fromordinal(ordinal))

    def to_date_range(self) -> DateRange:
        return DateRange(self.start_date, self.end_date_exclusive)

    def __str__(self) -> str:
        return f"{self.year:04d}-W{self.week:02d}"


@dataclass(frozen=True, slots=True)
class Season:
    """Absolute seasonal commodity contract period backed by a :class:`SeasonDefinition`."""

    year: int
    season: str = "SUMMER"
    definition: SeasonDefinition | None = None

    def __post_init__(self) -> None:
        _check_year(self.year, "Season.year")
        key = _nonempty_str(self.season, "Season.season").upper()
        if self.definition is None:
            defn = DEFAULT_SEASON_DEFINITIONS.get(key)
            if defn is None:
                raise InvalidSeasonError(
                    f"Unknown season {self.season!r} without explicit SeasonDefinition."
                )
            object.__setattr__(self, "definition", defn)
            object.__setattr__(self, "season", defn.name.upper())
        else:
            if not isinstance(self.definition, SeasonDefinition):
                raise InvalidSeasonError(
                    "Season.definition must be a SeasonDefinition."
                )
            object.__setattr__(self, "season", key)

    @classmethod
    def from_year_season(cls, ys: YearSeason) -> Season:
        if not isinstance(ys, YearSeason):
            raise TypeError("Expected YearSeason.")
        defn = SeasonDefinition(
            season_id=f"CUSTOM_{ys.season.upper()}_{ys.start_month:02d}_{ys.end_month:02d}",
            name=ys.season,
            start_month=ys.start_month,
            start_day=1,
            end_month=ys.end_month,
            end_day=monthrange(2025, ys.end_month)[1],
            crosses_year_boundary=ys.end_month < ys.start_month,
            year_label_policy=YearLabelPolicy.START_YEAR,
        )
        return cls(year=ys.year, season=ys.season.upper(), definition=defn)

    @property
    def months(self) -> tuple[YearMonth, ...]:
        span = self.to_date_range()
        out = []
        cur = YearMonth(span.start.year, span.start.month)
        while cur.start_date < span.end:
            out.append(cur)
            cur = cur.offset(1)
        return tuple(out)

    def offset(self, seasons: int) -> Season:
        delta = _exact_int(seasons, "seasons")
        return Season(
            year=_check_year(self.year + delta),
            season=self.season,
            definition=self.definition,
        )

    def to_date_range(self) -> DateRange:
        assert self.definition is not None
        return self.definition.bounds_for_label_year(self.year)

    def __str__(self) -> str:
        prefix = (
            "SUM"
            if "SUMMER" in self.season
            else "WIN"
            if "WINTER" in self.season
            else self.season[:3]
        )
        return f"{prefix}{self.year:04d}"


@dataclass(frozen=True, slots=True, order=True)
class _AnnualPeriodBase:
    """Shared implementation for domain-configured annual commodity periods."""

    year: int
    start_month: int = 10
    start_day: int = 1
    end_month: int = 9
    end_day: int = 30
    year_label_policy: YearLabelPolicy = YearLabelPolicy.START_YEAR
    scheme: str | None = None
    commodity_id: str | None = None

    def __post_init__(self) -> None:
        _check_year(self.year, f"{type(self).__name__}.year")
        sm = _exact_int(self.start_month, "start_month")
        sd = _exact_int(self.start_day, "start_day")
        em = _exact_int(self.end_month, "end_month")
        ed = _exact_int(self.end_day, "end_day")
        if not (1 <= sm <= 12) or not (1 <= em <= 12):
            raise InvalidTenorError(
                "Annual start_month and end_month must lie in 1..12."
            )
        if not (1 <= sd <= monthrange(2024, sm)[1]) or not (
            1 <= ed <= monthrange(2024, em)[1]
        ):
            raise InvalidTenorError(
                "Annual start_day/end_day invalid for the specified month."
            )
        object.__setattr__(
            self, "year_label_policy", YearLabelPolicy.from_wire(self.year_label_policy)
        )
        if self.scheme is not None:
            object.__setattr__(self, "scheme", _nonempty_str(self.scheme, "scheme"))
        if self.commodity_id is not None:
            object.__setattr__(
                self, "commodity_id", _nonempty_str(self.commodity_id, "commodity_id")
            )

    def to_date_range(self) -> DateRange:
        crosses = (self.end_month, self.end_day) < (self.start_month, self.start_day)
        if not crosses:
            sy = ey = self.year
        elif self.year_label_policy == YearLabelPolicy.END_YEAR:
            sy, ey = self.year - 1, self.year
        else:
            sy, ey = self.year, self.year + 1
        if not (1 <= sy <= 9999 and 1 <= ey <= 9999):
            raise TenorOverflowError(
                "Annual period exceeds Gregorian year bounds 1..9999."
            )
        start_d = date(
            sy,
            self.start_month,
            min(self.start_day, monthrange(sy, self.start_month)[1]),
        )
        end_d = date(
            ey, self.end_month, min(self.end_day, monthrange(ey, self.end_month)[1])
        )
        if end_d == date.max:
            raise TenorOverflowError("Annual period overflows date.max.")
        return DateRange(start_d, end_d + timedelta(days=1))

    def offset(self, years: int):
        delta = _exact_int(years, "years")
        return replace(self, year=_check_year(self.year + delta))


@dataclass(frozen=True, slots=True, order=True)
class GasYear(_AnnualPeriodBase):
    """Commodity gas year (e.g. Oct 1 - Sep 30 ``GY2027/28``)."""

    start_month: int = 10
    start_day: int = 1
    end_month: int = 9
    end_day: int = 30
    commodity_id: str | None = "NATURAL_GAS"

    def __str__(self) -> str:
        return f"GY{self.year:04d}/{(self.year + 1) % 100:02d}"


@dataclass(frozen=True, slots=True, order=True)
class CropYear(_AnnualPeriodBase):
    """Product-specific agricultural crop year."""

    start_month: int = 9
    start_day: int = 1
    end_month: int = 8
    end_day: int = 31


@dataclass(frozen=True, slots=True, order=True)
class MarketingYear(_AnnualPeriodBase):
    """Commodity-specific official marketing year."""

    start_month: int = 9
    start_day: int = 1
    end_month: int = 8
    end_day: int = 31


@dataclass(frozen=True, slots=True, order=True)
class FinancialYear(_AnnualPeriodBase):
    """Configurable corporate or regulatory financial year."""

    start_month: int = 4
    start_day: int = 1
    end_month: int = 3
    end_day: int = 31


@dataclass(frozen=True, slots=True, order=True)
class ComplianceYear(_AnnualPeriodBase):
    """Environmental compliance or surrender year (e.g. Jan-Dec or Apr-Mar)."""

    start_month: int = 1
    start_day: int = 1
    end_month: int = 12
    end_day: int = 31


@dataclass(frozen=True, slots=True, order=True)
class WaterYear(_AnnualPeriodBase):
    """Hydrological water year (commonly Oct 1 - Sep 30)."""

    start_month: int = 10
    start_day: int = 1
    end_month: int = 9
    end_day: int = 30


@dataclass(frozen=True, slots=True, order=True)
class VintageYear:
    """Environmental instrument production/certification vintage year."""

    year: int
    scheme: str | None = None
    product_id: str | None = None

    def __post_init__(self) -> None:
        if type(self.year) is not int or not (1900 <= self.year <= 9999):
            raise InvalidVintageError(
                f"Vintage year must lie in 1900..9999, got {self.year!r}."
            )
        if self.scheme is not None:
            object.__setattr__(self, "scheme", _nonempty_str(self.scheme, "scheme"))
        if self.product_id is not None:
            object.__setattr__(
                self, "product_id", _nonempty_str(self.product_id, "product_id")
            )

    def offset(self, years: int) -> VintageYear:
        delta = _exact_int(years, "years")
        return replace(self, year=self.year + delta)

    def to_date_range(self) -> DateRange:
        end_d = date(9999, 12, 31) if self.year == 9999 else date(self.year + 1, 1, 1)
        return DateRange(date(self.year, 1, 1), end_d)

    def __str__(self) -> str:
        return f"Vintage{self.year:04d}"


@dataclass(frozen=True, slots=True, order=True)
class DailyTenor:
    """Single civil delivery or assessment day ``[value, value + 1 day)``."""

    value: date
    label: str | None = None

    def __post_init__(self) -> None:
        _exact_date(self.value, "DailyTenor.value")
        if self.label is not None:
            object.__setattr__(
                self, "label", _nonempty_str(self.label, "DailyTenor.label")
            )

    def offset(self, days: int) -> DailyTenor:
        delta = _exact_int(days, "days")
        ord_v = self.value.toordinal() + delta
        if not (date.min.toordinal() <= ord_v <= date.max.toordinal()):
            raise TenorOverflowError("DailyTenor offset overflows date.min..date.max.")
        return DailyTenor(date.fromordinal(ord_v))

    def to_date_range(self) -> DateRange:
        if self.value == date.max:
            raise TenorOverflowError(
                "DailyTenor on date.max cannot form half-open DateRange."
            )
        return DateRange(self.value, self.value + timedelta(days=1))

    def __str__(self) -> str:
        return self.value.isoformat()


@dataclass(frozen=True, slots=True, order=True)
class WeekendTenor:
    """Weekend delivery block (default Saturday..Monday half-open; configurable end)."""

    start_date: date
    end_date_exclusive: date | None = None

    def __post_init__(self) -> None:
        _exact_date(self.start_date, "WeekendTenor.start_date")
        if self.end_date_exclusive is None:
            if self.start_date.toordinal() + 2 > date.max.toordinal():
                raise TenorOverflowError("WeekendTenor overflows date.max.")
            object.__setattr__(
                self, "end_date_exclusive", self.start_date + timedelta(days=2)
            )
        else:
            _exact_date(self.end_date_exclusive, "WeekendTenor.end_date_exclusive")
            if self.end_date_exclusive <= self.start_date:
                raise InvalidTenorError(
                    "WeekendTenor end_date_exclusive must follow start_date."
                )

    def to_date_range(self) -> DateRange:
        assert self.end_date_exclusive is not None
        return DateRange(self.start_date, self.end_date_exclusive)


@dataclass(frozen=True, slots=True, order=True)
class FortnightlyTenor:
    """Explicit 14-calendar-day delivery period ``[start_date, start_date + 14d)``."""

    start_date: date

    def __post_init__(self) -> None:
        _exact_date(self.start_date, "FortnightlyTenor.start_date")
        if self.start_date.toordinal() + 14 > date.max.toordinal():
            raise TenorOverflowError("FortnightlyTenor overflows date.max.")

    def offset(self, fortnights: int) -> FortnightlyTenor:
        delta = _exact_int(fortnights, "fortnights")
        ord_v = self.start_date.toordinal() + 14 * delta
        if not (date.min.toordinal() <= ord_v <= date.max.toordinal() - 14):
            raise TenorOverflowError("FortnightlyTenor offset overflows bounds.")
        return FortnightlyTenor(date.fromordinal(ord_v))

    def to_date_range(self) -> DateRange:
        return DateRange(self.start_date, self.start_date + timedelta(days=14))


@dataclass(frozen=True, slots=True, order=True)
class IntradayTenor:
    """Sub-daily delivery interval (hourly, half-hourly, quarter-hourly, or intraday window)."""

    start: UTCTimestamp
    end: UTCTimestamp
    classification: TenorClassification = TenorClassification.INTRADAY
    block_index: int | None = None
    timezone: str = "UTC"

    def __post_init__(self) -> None:
        s = (
            self.start
            if isinstance(self.start, UTCTimestamp)
            else UTCTimestamp(self.start)
        )
        e = self.end if isinstance(self.end, UTCTimestamp) else UTCTimestamp(self.end)
        if s >= e:
            raise InvalidTenorError("IntradayTenor requires start < end.")
        object.__setattr__(self, "start", s)
        object.__setattr__(self, "end", e)
        kind = TenorClassification.from_wire(self.classification)
        if kind not in {
            TenorClassification.INTRADAY,
            TenorClassification.HOURLY,
            TenorClassification.HALF_HOURLY,
            TenorClassification.QUARTER_HOURLY,
        }:
            raise InvalidTenorError(
                f"Unsupported IntradayTenor classification {kind!r}."
            )
        object.__setattr__(self, "classification", kind)
        if self.block_index is not None and (
            _exact_int(self.block_index, "block_index") < 1
        ):
            raise InvalidTenorError("block_index must be >= 1.")
        get_timezone(_nonempty_str(self.timezone, "timezone"))

    @classmethod
    def hour_block(cls, day: date, hour: int, *, tz: str = "UTC") -> IntradayTenor:
        d = _exact_date(day, "day")
        h = _exact_int(hour, "hour")
        if not (1 <= h <= 24):
            raise InvalidTenorError(f"Power hour block must lie in 1..24, got {h}.")
        start_local = datetime.combine(d, time(h - 1, 0))
        end_local = (
            datetime.combine(d + timedelta(days=1), time(0, 0))
            if h == 24
            else datetime.combine(d, time(h, 0))
        )
        s_utc = localise(
            start_local, tz, ambiguous="earlier", nonexistent="shift_forward"
        )
        e_utc = localise(end_local, tz, ambiguous="later", nonexistent="shift_forward")
        return cls(
            s_utc,
            e_utc,
            classification=TenorClassification.HOURLY,
            block_index=h,
            timezone=tz,
        )

    def to_time_interval(self) -> TimeInterval:
        return TimeInterval(self.start, self.end)

    def to_date_range(self) -> DateRange:
        zone = get_timezone(self.timezone)
        s_d = self.start.value.astimezone(zone).date()
        e_d = (self.end.value - timedelta(microseconds=1)).astimezone(zone).date()
        return DateRange.from_inclusive(s_d, max(s_d, e_d))


@dataclass(frozen=True, slots=True)
class DeliveryTenor:
    """Absolute physical delivery interval wrapper compatible with :class:`DeliveryPeriod`."""

    period: DeliveryPeriod | DateRange | TimeInterval
    commodity: str | None = None
    delivery_location: str | None = None
    timezone: str = "UTC"

    def __post_init__(self) -> None:
        if isinstance(self.period, DeliveryPeriod):
            return
        if (
            not isinstance(self.period, (DateRange, TimeInterval))
            or self.period.is_empty()
        ):
            raise InvalidTenorError(
                "DeliveryTenor requires a non-empty DeliveryPeriod, DateRange, or TimeInterval."
            )
        get_timezone(_nonempty_str(self.timezone, "timezone"))

    def to_date_range(self) -> DateRange:
        iv = (
            self.period.interval
            if isinstance(self.period, DeliveryPeriod)
            else self.period
        )
        if isinstance(iv, DateRange):
            return iv
        zone = get_timezone(self.timezone)
        s_d = iv.start.value.astimezone(zone).date()
        e_d = (iv.end.value - timedelta(microseconds=1)).astimezone(zone).date()
        return DateRange.from_inclusive(s_d, max(s_d, e_d))


@dataclass(frozen=True, slots=True)
class PromptDateTenor:
    """Explicit or resolved prompt-date tenor (e.g. LME exact prompt or resolved rolling 3M)."""

    prompt_date: date
    prompt_type: LMEPromptType = LMEPromptType.EXACT_DATE
    product_id: str | None = None
    is_rolling: bool = False
    rolling_code: str | None = None
    reference_date: date | None = None
    calendar_id: str | None = None
    as_of: UTCTimestamp | None = None
    provenance: CalendarProvenance | None = None

    def __post_init__(self) -> None:
        _exact_date(self.prompt_date, "PromptDateTenor.prompt_date")
        object.__setattr__(
            self, "prompt_type", LMEPromptType.from_wire(self.prompt_type)
        )
        if type(self.is_rolling) is not bool:
            raise InvalidTenorError("is_rolling must be bool.")
        if self.reference_date is not None:
            _exact_date(self.reference_date, "reference_date")
        if self.is_rolling and self.reference_date is None:
            raise InvalidTenorError(
                "Resolved rolling prompt tenors must preserve reference_date."
            )
        if self.as_of is not None and not isinstance(self.as_of, UTCTimestamp):
            object.__setattr__(self, "as_of", UTCTimestamp(self.as_of))

    def fixed_identity(self) -> PromptDateTenor:
        """Return an immutable exact-date contract prompt identity decoupled from rolling labels."""
        return PromptDateTenor(
            prompt_date=self.prompt_date,
            prompt_type=LMEPromptType.EXACT_DATE,
            product_id=self.product_id,
            is_rolling=False,
            rolling_code=None,
            reference_date=None,
            calendar_id=self.calendar_id,
            as_of=self.as_of,
            provenance=self.provenance,
        )

    def to_date_range(self) -> DateRange:
        if self.prompt_date == date.max:
            raise TenorOverflowError("PromptDateTenor on date.max overflows.")
        return DateRange(self.prompt_date, self.prompt_date + timedelta(days=1))

    def __str__(self) -> str:
        return self.prompt_date.isoformat()


@dataclass(frozen=True, slots=True, order=True)
class CustomTenor:
    """Arbitrary contractual half-open delivery window ``[start, end)``."""

    start: date
    end: date
    label: str | None = None

    def __post_init__(self) -> None:
        s = _exact_date(self.start, "CustomTenor.start")
        e = _exact_date(self.end, "CustomTenor.end")
        if s >= e:
            raise InvalidTenorError(
                f"CustomTenor requires start < end, got [{s}, {e})."
            )
        if self.label is not None:
            object.__setattr__(
                self, "label", _nonempty_str(self.label, "CustomTenor.label")
            )

    def to_date_range(self) -> DateRange:
        return DateRange(self.start, self.end)


@dataclass(frozen=True, slots=True)
class EventLinkedTenor:
    """Tenor anchored to an auction, tender, or physical procurement event."""

    event_id: str
    event_date: date | None = None
    delivery_window: DateRange | None = None
    product_id: str | None = None
    calendar_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_id", _nonempty_str(self.event_id, "event_id"))
        if self.event_date is not None:
            _exact_date(self.event_date, "event_date")
        if self.delivery_window is not None and not isinstance(
            self.delivery_window, DateRange
        ):
            raise InvalidTenorError("delivery_window must be a DateRange or None.")

    def to_date_range(self) -> DateRange:
        if self.delivery_window is not None:
            return self.delivery_window
        if self.event_date is not None:
            return DateRange(self.event_date, self.event_date + timedelta(days=1))
        raise UnresolvedRelativeTenorError(
            f"EventLinkedTenor {self.event_id!r} has neither event_date nor delivery_window."
        )


# ---------------------------------------------------------------------------
# 3. Relative Tenors & Multi-Period Contract Strips
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RelativeTenor:
    """Unresolved relative tenor requiring an explicit resolution context."""

    tenor_type: TenorType | TenorClassification
    offset: int
    anchor_type: AnchorType = AnchorType.CALENDAR_DATE
    calendar_id: str | None = None
    product_id: str | None = None
    notation_profile: str | None = None
    symbol: str | None = None

    is_relative: bool = field(default=True, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        tt = self.tenor_type
        if isinstance(tt, (TenorType, TenorClassification)):
            pass
        elif isinstance(tt, str):
            try:
                tt = TenorType.from_wire(tt)
            except ValueError:
                tt = TenorClassification.from_wire(tt)
        else:
            raise InvalidTenorError(
                f"Expected TenorType or TenorClassification, got {type(tt).__name__}."
            )
        object.__setattr__(self, "tenor_type", tt)
        _exact_int(self.offset, "RelativeTenor.offset")
        object.__setattr__(self, "anchor_type", AnchorType.from_wire(self.anchor_type))
        if self.calendar_id is not None:
            object.__setattr__(
                self, "calendar_id", _nonempty_str(self.calendar_id, "calendar_id")
            )
        if self.product_id is not None:
            object.__setattr__(
                self, "product_id", _nonempty_str(self.product_id, "product_id")
            )
        if self.notation_profile is not None:
            object.__setattr__(
                self,
                "notation_profile",
                _nonempty_str(self.notation_profile, "notation_profile"),
            )
        if self.symbol is not None:
            object.__setattr__(
                self, "symbol", _nonempty_str(self.symbol, "symbol").upper()
            )

    def to_date_range(self) -> DateRange:
        raise UnresolvedRelativeTenorError(
            f"RelativeTenor {self.symbol or self!r} cannot produce a DateRange without resolution context."
        )


ABSOLUTE_TENOR_TYPES = (
    YearMonth,
    YearQuarter,
    YearHalf,
    CalendarYear,
    MultiYear,
    BimonthlyTenor,
    FourMonthlyTenor,
    ISOWeek,
    YearSeason,
    Season,
    GasYear,
    CropYear,
    MarketingYear,
    FinancialYear,
    ComplianceYear,
    WaterYear,
    VintageYear,
    DailyTenor,
    WeekendTenor,
    FortnightlyTenor,
    IntradayTenor,
    DeliveryTenor,
    PromptDateTenor,
    CustomTenor,
    EventLinkedTenor,
    ContractTenor,
)


def is_relative_tenor(tenor: Any) -> bool:
    """Return ``True`` when ``tenor`` is an unresolved :class:`RelativeTenor`."""
    return isinstance(tenor, RelativeTenor) or bool(
        getattr(tenor, "is_relative", False)
    )


def _ensure_resolved(tenor: Any) -> Any:
    if is_relative_tenor(tenor):
        raise UnresolvedRelativeTenorError(
            f"Relative tenor {tenor!r} must be resolved with an explicit context first."
        )
    return tenor


def tenor_classification(tenor: Any) -> TenorClassification:
    """Return canonical :class:`TenorClassification` for any supported tenor object."""
    if isinstance(tenor, RelativeTenor):
        return TenorClassification.RELATIVE
    if isinstance(tenor, ContractStrip):
        return TenorClassification.CONTRACT_STRIP
    if isinstance(tenor, IntradayTenor):
        return tenor.classification
    if isinstance(tenor, YearMonth):
        return TenorClassification.MONTHLY
    if isinstance(tenor, YearQuarter):
        return TenorClassification.QUARTERLY
    if isinstance(tenor, YearHalf):
        return TenorClassification.HALF_YEARLY
    if isinstance(tenor, CalendarYear):
        return TenorClassification.CALENDAR_YEAR
    if isinstance(tenor, MultiYear):
        return TenorClassification.MULTI_YEAR
    if isinstance(tenor, BimonthlyTenor):
        return TenorClassification.BIMONTHLY
    if isinstance(tenor, FourMonthlyTenor):
        return TenorClassification.FOUR_MONTHLY
    if isinstance(tenor, ISOWeek):
        return TenorClassification.WEEKLY
    if isinstance(tenor, (Season, YearSeason)):
        return TenorClassification.SEASONAL
    if isinstance(tenor, GasYear):
        return TenorClassification.GAS_YEAR
    if isinstance(tenor, CropYear):
        return TenorClassification.CROP_YEAR
    if isinstance(tenor, MarketingYear):
        return TenorClassification.MARKETING_YEAR
    if isinstance(tenor, FinancialYear):
        return TenorClassification.FINANCIAL_YEAR
    if isinstance(tenor, ComplianceYear):
        return TenorClassification.COMPLIANCE_YEAR
    if isinstance(tenor, WaterYear):
        return TenorClassification.COMPLIANCE_YEAR
    if isinstance(tenor, VintageYear):
        return TenorClassification.VINTAGE
    if isinstance(tenor, DailyTenor):
        return TenorClassification.DAILY
    if isinstance(tenor, WeekendTenor):
        return TenorClassification.WEEKEND
    if isinstance(tenor, FortnightlyTenor):
        return TenorClassification.FORTNIGHTLY
    if isinstance(tenor, PromptDateTenor):
        return TenorClassification.IRREGULAR_PROMPT
    if isinstance(tenor, (CustomTenor, DeliveryTenor)):
        return TenorClassification.CUSTOM_PERIOD
    if isinstance(tenor, EventLinkedTenor):
        return TenorClassification.EVENT_LINKED
    if isinstance(tenor, ContractTenor):
        return tenor_classification(tenor.period)
    if type(tenor) is date:
        return TenorClassification.DAILY
    if isinstance(tenor, DateRange):
        return TenorClassification.CUSTOM_PERIOD
    raise InvalidTenorError(f"Unsupported tenor object {type(tenor).__name__}.")


def tenor_to_date_range(tenor: Any) -> DateRange:
    """Project any absolute tenor to its half-open Gregorian :class:`DateRange`."""
    _ensure_resolved(tenor)
    if isinstance(tenor, DateRange):
        return tenor
    if type(tenor) is date:
        return DateRange(tenor, tenor + timedelta(days=1))
    if isinstance(tenor, ContractTenor):
        return tenor.to_date_range()
    if hasattr(tenor, "to_date_range"):
        return tenor.to_date_range()
    raise InvalidTenorError(f"Cannot convert {type(tenor).__name__} to DateRange.")


def _sort_key(tenor: Any) -> tuple[date, date, str]:
    dr = tenor_to_date_range(tenor)
    return (dr.start, dr.end, type(tenor).__name__)


@dataclass(frozen=True, slots=True)
class ContractStrip:
    """Multi-period commodity contract strip preserving individual vs. synthetic origin."""

    strip_id: str | None
    component_tenors: tuple[Any, ...]
    start: date
    end: date
    is_contiguous: bool
    is_standardised: bool
    product_id: str | None = None
    is_independently_listed: bool = False
    provenance: CalendarProvenance | None = None

    def __post_init__(self) -> None:
        if self.strip_id is not None:
            object.__setattr__(
                self, "strip_id", _nonempty_str(self.strip_id, "strip_id")
            )
        comps = tuple(self.component_tenors)
        if not comps:
            raise InvalidStripError(
                "ContractStrip requires at least one component tenor."
            )
        if any(is_relative_tenor(item) for item in comps):
            raise UnresolvedRelativeTenorError(
                "ContractStrip components must be absolute resolved tenors."
            )
        ranges = [tenor_to_date_range(item) for item in comps]
        if len(set(ranges)) != len(ranges):
            raise DuplicateTenorError(
                "ContractStrip contains duplicate component periods."
            )
        paired = sorted(zip(comps, ranges), key=lambda p: (p[1].start, p[1].end))
        ordered_comps = tuple(c for c, _ in paired)
        ordered_ranges = [r for _, r in paired]
        for prev, curr in itertools.pairwise(ordered_ranges):
            if prev.end > curr.start:
                raise InvalidStripError(
                    "ContractStrip component tenors cannot overlap."
                )
        computed_contiguous = all(
            a.end == b.start for a, b in itertools.pairwise(ordered_ranges)
        )
        object.__setattr__(self, "component_tenors", ordered_comps)
        _exact_date(self.start, "ContractStrip.start")
        _exact_date(self.end, "ContractStrip.end")
        if self.start != ordered_ranges[0].start or self.end != ordered_ranges[-1].end:
            raise InvalidStripError(
                "ContractStrip [start, end) must match component envelope bounds."
            )
        if type(self.is_contiguous) is not bool:
            raise InvalidStripError("is_contiguous must be bool.")
        if self.is_contiguous and not computed_contiguous:
            raise NonContiguousStripError(
                "ContractStrip marked contiguous contains gaps between components."
            )
        object.__setattr__(self, "is_contiguous", computed_contiguous)
        if (
            type(self.is_standardised) is not bool
            or type(self.is_independently_listed) is not bool
        ):
            raise InvalidStripError(
                "is_standardised and is_independently_listed must be bool."
            )
        if self.product_id is not None:
            object.__setattr__(
                self, "product_id", _nonempty_str(self.product_id, "product_id")
            )
        if self.provenance is not None and not isinstance(
            self.provenance, CalendarProvenance
        ):
            raise InvalidStripError(
                "ContractStrip.provenance must be CalendarProvenance or None."
            )

    def to_date_range(self) -> DateRange:
        return DateRange(self.start, self.end)

    def to_interval_set(self) -> IntervalSet:
        return IntervalSet(tenor_to_date_range(c) for c in self.component_tenors)


# ---------------------------------------------------------------------------
# 4. Contract Strip Composition, Decomposition & Validation
# ---------------------------------------------------------------------------


def validate_strip_components(
    components: Sequence[Any],
    *,
    require_homogeneous: bool = False,
    require_contiguous: bool = False,
) -> tuple[Any, ...]:
    items = tuple(components)
    if not items:
        raise InvalidStripError("Strip components must not be empty.")
    if any(is_relative_tenor(item) for item in items):
        raise UnresolvedRelativeTenorError(
            "All strip components must be absolute tenors."
        )
    if require_homogeneous:
        kinds = {tenor_classification(item) for item in items}
        if len(kinds) > 1:
            raise IncompatibleStripComponentsError(
                f"Mixed tenor types in strip: {sorted(k.value for k in kinds)}."
            )
    ranges = [tenor_to_date_range(item) for item in items]
    if len(set(ranges)) != len(ranges):
        raise DuplicateTenorError("Strip contains duplicate periods.")
    ordered = sorted(zip(items, ranges), key=lambda pair: (pair[1].start, pair[1].end))
    for (_, ra), (_, rb) in itertools.pairwise(ordered):
        if ra.end > rb.start:
            raise InvalidStripError("Strip component periods overlap.")
        if require_contiguous and ra.end != rb.start:
            raise NonContiguousStripError(f"Gap detected between {ra} and {rb}.")
    return tuple(c for c, _ in ordered)


def validate_strip_contiguity(strip: ContractStrip | Sequence[Any]) -> bool:
    comps = strip.component_tenors if isinstance(strip, ContractStrip) else tuple(strip)
    validate_strip_components(comps, require_contiguous=True)
    return True


def generate_contract_strip(
    components: Sequence[Any],
    *,
    strip_id: str | None = None,
    require_contiguous: bool = False,
    require_homogeneous: bool = False,
    is_standardised: bool = False,
    is_independently_listed: bool = False,
    product_id: str | None = None,
    provenance: CalendarProvenance | None = None,
) -> ContractStrip:
    ordered = validate_strip_components(
        components,
        require_homogeneous=require_homogeneous,
        require_contiguous=require_contiguous,
    )
    first = tenor_to_date_range(ordered[0]).start
    last = tenor_to_date_range(ordered[-1]).end
    ranges = [tenor_to_date_range(c) for c in ordered]
    contiguous = all(a.end == b.start for a, b in itertools.pairwise(ranges))
    return ContractStrip(
        strip_id=strip_id,
        component_tenors=ordered,
        start=first,
        end=last,
        is_contiguous=contiguous,
        is_standardised=is_standardised,
        product_id=product_id,
        is_independently_listed=is_independently_listed,
        provenance=provenance,
    )


def expand_strip(
    strip: ContractStrip
    | CalendarYear
    | YearQuarter
    | YearHalf
    | Season
    | YearSeason
    | MultiYear
    | BimonthlyTenor
    | FourMonthlyTenor,
    *,
    granularity: str | TenorClassification = "monthly",
) -> tuple[Any, ...]:
    """Expand a strip or composite period into underlying component tenors at ``granularity``."""
    target = (
        TenorClassification.from_wire(granularity)
        if isinstance(granularity, (str, TenorClassification))
        else granularity
    )
    if isinstance(strip, ContractStrip):
        if target in {
            TenorClassification.CONTRACT_STRIP,
            tenor_classification(strip.component_tenors[0]),
        }:
            return strip.component_tenors
        expanded = []
        for comp in strip.component_tenors:
            expanded.extend(expand_strip(comp, granularity=target))
        return tuple(expanded)
    if isinstance(strip, MultiYear):
        years = strip.years
        if target == TenorClassification.CALENDAR_YEAR:
            return years
        out = []
        for y in years:
            out.extend(expand_strip(y, granularity=target))
        return tuple(out)
    if isinstance(strip, CalendarYear):
        if target == TenorClassification.HALF_YEARLY:
            return strip.halves
        if target == TenorClassification.QUARTERLY:
            return strip.quarters
        if target == TenorClassification.MONTHLY:
            return strip.months
        if target == TenorClassification.DAILY:
            return tuple(DailyTenor(d) for d in strip.to_date_range().iter_dates())
    if isinstance(strip, YearHalf):
        if target == TenorClassification.QUARTERLY:
            return strip.quarters
        if target == TenorClassification.MONTHLY:
            return strip.months
    if isinstance(strip, YearQuarter) and target == TenorClassification.MONTHLY:
        return strip.months
    if isinstance(
        strip,
        (
            Season,
            YearSeason,
            GasYear,
            CropYear,
            MarketingYear,
            FinancialYear,
            ComplianceYear,
            WaterYear,
        ),
    ):
        span = strip.to_date_range()
        if target == TenorClassification.MONTHLY:
            out = []
            cur = YearMonth(span.start.year, span.start.month)
            while cur.start_date < span.end:
                out.append(cur)
                if cur == YearMonth(9999, 12):
                    break
                cur = cur.offset(1)
            return tuple(out)
        if target == TenorClassification.QUARTERLY:
            out = []
            cur_q = YearMonth(span.start.year, span.start.month).quarter
            while cur_q.to_date_range().start < span.end:
                out.append(cur_q)
                cur_q = cur_q.offset(1)
            return tuple(out)
    if (
        isinstance(strip, (BimonthlyTenor, FourMonthlyTenor))
        and target == TenorClassification.MONTHLY
    ):
        return strip.months
    if target == TenorClassification.DAILY:
        dr = tenor_to_date_range(strip)
        return tuple(DailyTenor(d) for d in dr.iter_dates())
    raise IncompatibleStripComponentsError(
        f"Cannot expand {type(strip).__name__} to {target.value}."
    )


def decompose_strip(
    strip: Any, *, granularity: str | TenorClassification = "monthly"
) -> tuple[Any, ...]:
    """Alias for :func:`expand_strip` decomposition of composite periods."""
    return expand_strip(strip, granularity=granularity)


def expand_tenor(
    tenor: Any, *, granularity: str | TenorClassification = "monthly"
) -> tuple[Any, ...]:
    """Expand any compound tenor or strip into component periods."""
    return expand_strip(tenor, granularity=granularity)


def combine_strips(
    *strips: ContractStrip,
    require_contiguous: bool = False,
    strip_id: str | None = None,
) -> ContractStrip:
    if not strips:
        raise InvalidStripError("combine_strips requires at least one ContractStrip.")
    merged = []
    seen = set()
    product_ids = {s.product_id for s in strips if s.product_id is not None}
    if len(product_ids) > 1:
        raise IncompatibleStripComponentsError(
            "Cannot combine strips belonging to different products."
        )
    for s in strips:
        for c in s.component_tenors:
            key = tenor_to_date_range(c)
            if key not in seen:
                seen.add(key)
                merged.append(c)
    return generate_contract_strip(
        merged,
        strip_id=strip_id,
        require_contiguous=require_contiguous,
        product_id=next(iter(product_ids), None),
    )


def strip_contains(strip: ContractStrip, item: Any) -> bool:
    if is_relative_tenor(item):
        raise UnresolvedRelativeTenorError(
            "Relative tenors cannot test strip containment."
        )
    return (
        strip.to_date_range().contains(tenor_to_date_range(item))
        if strip.is_contiguous
        else strip.to_interval_set().contains(tenor_to_date_range(item))
    )


def strip_overlaps(lhs: ContractStrip, rhs: ContractStrip) -> bool:
    return lhs.to_interval_set().overlaps(rhs.to_interval_set())


def strip_intersection(lhs: ContractStrip, rhs: ContractStrip) -> IntervalSet:
    return lhs.to_interval_set().intersection(rhs.to_interval_set())


def strip_difference(lhs: ContractStrip, rhs: ContractStrip) -> IntervalSet:
    return lhs.to_interval_set().difference(rhs.to_interval_set())


def get_strip_component_count(strip: ContractStrip) -> int:
    if not isinstance(strip, ContractStrip):
        raise InvalidStripError("Expected ContractStrip.")
    return len(strip.component_tenors)


# ---------------------------------------------------------------------------
# 5. Tenor Arithmetic, Distance, Comparison & Range Algebra (Section 5)
# ---------------------------------------------------------------------------


def validate_tenor(tenor: Any) -> bool:
    """Validate that ``tenor`` is a valid Commodex tenor instance."""
    if not isinstance(tenor, (*ABSOLUTE_TENOR_TYPES, RelativeTenor, ContractStrip)):
        raise InvalidTenorError(
            f"Invalid or unsupported tenor object {type(tenor).__name__}."
        )
    return True


def date_to_month_tenor(value: date) -> YearMonth:
    return YearMonth.from_date(_exact_date(value))


def date_to_quarter_tenor(value: date) -> YearQuarter:
    return YearMonth.from_date(_exact_date(value)).quarter


def date_to_year_tenor(value: date) -> CalendarYear:
    return CalendarYear(_exact_date(value).year)


def offset_months(
    tenor: YearMonth | YearQuarter | YearHalf | CalendarYear | DailyTenor | date,
    months: int,
) -> Any:
    """Shift using exact integer month-index ``I(y,m) = 12(y-1) + (m-1)`` on monthly tenors."""
    delta = _exact_int(months, "months")
    _ensure_resolved(tenor)
    if isinstance(tenor, YearMonth):
        return tenor.offset(delta)
    if isinstance(tenor, DailyTenor):
        from .calendar_days import add_months

        return DailyTenor(add_months(tenor.value, delta))
    if type(tenor) is date:
        from .calendar_days import add_months

        return DailyTenor(add_months(tenor, delta))
    if isinstance(tenor, YearQuarter):
        if delta % 3 == 0:
            return tenor.offset(delta // 3)
        return YearMonth(tenor.year, (tenor.quarter - 1) * 3 + 1).offset(delta)
    if isinstance(tenor, YearHalf):
        if delta % 6 == 0:
            return tenor.offset(delta // 6)
        return YearMonth(tenor.year, 1 if tenor.half == 1 else 7).offset(delta)
    if isinstance(tenor, CalendarYear):
        if delta % 12 == 0:
            return tenor.offset(delta // 12)
        return YearMonth(tenor.year, 1).offset(delta)
    raise IncompatibleTenorError(
        f"offset_months does not support {type(tenor).__name__}."
    )


def offset_quarters(
    tenor: YearQuarter | YearMonth | YearHalf | CalendarYear, quarters: int
) -> Any:
    delta = _exact_int(quarters, "quarters")
    _ensure_resolved(tenor)
    if isinstance(tenor, YearQuarter):
        return tenor.offset(delta)
    if isinstance(tenor, YearMonth):
        return tenor.offset(delta * 3)
    if isinstance(tenor, YearHalf):
        return YearQuarter(tenor.year, 1 if tenor.half == 1 else 3).offset(delta)
    if isinstance(tenor, CalendarYear):
        return YearQuarter(tenor.year, 1).offset(delta)
    raise IncompatibleTenorError(
        f"offset_quarters does not support {type(tenor).__name__}."
    )


def offset_half_years(
    tenor: YearHalf | CalendarYear | YearQuarter | YearMonth, half_years: int
) -> Any:
    delta = _exact_int(half_years, "half_years")
    _ensure_resolved(tenor)
    if isinstance(tenor, YearHalf):
        return tenor.offset(delta)
    if isinstance(tenor, YearQuarter):
        return tenor.offset(delta * 2)
    if isinstance(tenor, YearMonth):
        return tenor.offset(delta * 6)
    if isinstance(tenor, CalendarYear):
        return YearHalf(tenor.year, 1).offset(delta)
    raise IncompatibleTenorError(
        f"offset_half_years does not support {type(tenor).__name__}."
    )


def offset_years(tenor: Any, years: int) -> Any:
    delta = _exact_int(years, "years")
    _ensure_resolved(tenor)
    if isinstance(tenor, (CalendarYear, Season, _AnnualPeriodBase, VintageYear)):
        return tenor.offset(delta)
    if isinstance(tenor, YearSeason):
        return YearSeason(
            year=_check_year(tenor.year + delta),
            season=tenor.season,
            start_month=tenor.start_month,
            end_month=tenor.end_month,
        )
    if isinstance(tenor, YearMonth):
        return tenor.offset(delta * 12)
    if isinstance(tenor, YearQuarter):
        return tenor.offset(delta * 4)
    if isinstance(tenor, YearHalf):
        return tenor.offset(delta * 2)
    if isinstance(tenor, (DailyTenor, date)):
        from .calendar_days import add_years

        d = tenor.value if isinstance(tenor, DailyTenor) else tenor
        return DailyTenor(add_years(d, delta, leap_day_policy="clamp"))
    raise IncompatibleTenorError(
        f"offset_years does not support {type(tenor).__name__}."
    )


def offset_weeks(tenor: ISOWeek | DailyTenor | WeekendTenor | date, weeks: int) -> Any:
    delta = _exact_int(weeks, "weeks")
    _ensure_resolved(tenor)
    if isinstance(tenor, ISOWeek):
        return tenor.offset(delta)
    if isinstance(tenor, DailyTenor):
        return tenor.offset(7 * delta)
    if isinstance(tenor, WeekendTenor):
        return WeekendTenor(DailyTenor(tenor.start_date).offset(7 * delta).value)
    if type(tenor) is date:
        return DailyTenor(tenor).offset(7 * delta)
    raise IncompatibleTenorError(
        f"offset_weeks does not support {type(tenor).__name__}."
    )


def offset_days(tenor: DailyTenor | PromptDateTenor | date, days: int) -> Any:
    delta = _exact_int(days, "days")
    _ensure_resolved(tenor)
    if isinstance(tenor, DailyTenor):
        return tenor.offset(delta)
    if isinstance(tenor, PromptDateTenor):
        new_d = DailyTenor(tenor.prompt_date).offset(delta).value
        return replace(tenor, prompt_date=new_d, is_rolling=False, rolling_code=None)
    if type(tenor) is date:
        return DailyTenor(tenor).offset(delta)
    raise IncompatibleTenorError(
        f"offset_days does not support {type(tenor).__name__}."
    )


def offset_tenor(tenor: Any, steps: int) -> Any:
    """Shift an absolute tenor by ``steps`` of its native period unit."""
    n = _exact_int(steps, "steps")
    _ensure_resolved(tenor)
    if isinstance(tenor, YearMonth):
        return tenor.offset(n)
    if isinstance(tenor, YearQuarter):
        return tenor.offset(n)
    if isinstance(tenor, YearHalf):
        return tenor.offset(n)
    if isinstance(
        tenor,
        (
            CalendarYear,
            Season,
            _AnnualPeriodBase,
            VintageYear,
            ISOWeek,
            BimonthlyTenor,
            FourMonthlyTenor,
            DailyTenor,
            FortnightlyTenor,
        ),
    ):
        return tenor.offset(n)
    if isinstance(tenor, YearSeason):
        return offset_years(tenor, n)
    if isinstance(tenor, WeekendTenor):
        return offset_weeks(tenor, n)
    if type(tenor) is date:
        return DailyTenor(tenor).offset(n)
    raise IncompatibleTenorError(
        f"offset_tenor is undefined for {type(tenor).__name__}."
    )


def next_tenor(tenor: Any, steps: int = 1) -> Any:
    return offset_tenor(tenor, steps)


def previous_tenor(tenor: Any, steps: int = 1) -> Any:
    return offset_tenor(tenor, -_exact_int(steps, "steps"))


def months_between_tenors(start: YearMonth, end: YearMonth) -> int:
    """Exact signed calendar month index distance ``I(end) - I(start)``."""
    _ensure_resolved(start)
    _ensure_resolved(end)
    if not isinstance(start, YearMonth) or not isinstance(end, YearMonth):
        raise IncompatibleTenorError("months_between_tenors requires YearMonth tenors.")
    return end.month_index - start.month_index


def tenor_distance(start: Any, end: Any) -> int:
    """Signed step distance from ``start`` to ``end`` in matching native tenor units."""
    _ensure_resolved(start)
    _ensure_resolved(end)
    if type(start) is not type(end):
        raise IncompatibleTenorError(
            f"Cannot measure distance between {type(start).__name__} and {type(end).__name__}."
        )
    if isinstance(start, YearMonth):
        return end.month_index - start.month_index
    if isinstance(start, YearQuarter):
        return ((end.year - 1) * 4 + end.quarter) - (
            (start.year - 1) * 4 + start.quarter
        )
    if isinstance(start, YearHalf):
        return ((end.year - 1) * 2 + end.half) - ((start.year - 1) * 2 + start.half)
    if isinstance(start, (CalendarYear, VintageYear)):
        return end.year - start.year
    if isinstance(start, (Season, _AnnualPeriodBase)):
        if isinstance(start, Season) and start.definition != end.definition:
            raise IncompatibleTenorError(
                "Cannot measure distance across different SeasonDefinitions."
            )
        return end.year - start.year
    if isinstance(start, DailyTenor):
        return end.value.toordinal() - start.value.toordinal()
    if isinstance(start, ISOWeek):
        days = end.start_date.toordinal() - start.start_date.toordinal()
        return days // 7
    raise IncompatibleTenorError(
        f"tenor_distance is not defined for {type(start).__name__}."
    )


def compare_tenors(lhs: Any, rhs: Any) -> int:
    """Three-way chronological comparison (``-1``, ``0``, ``1``) across compatible tenors."""
    kl, kr = _sort_key(lhs), _sort_key(rhs)
    if kl[:2] < kr[:2]:
        return -1
    if kl[:2] > kr[:2]:
        return 1
    return 0


def tenor_contains(container: Any, member: Any) -> bool:
    if isinstance(container, ContractStrip):
        return strip_contains(container, member)
    return tenor_to_date_range(container).contains(tenor_to_date_range(member))


def tenor_overlaps(lhs: Any, rhs: Any) -> bool:
    if isinstance(lhs, ContractStrip) and isinstance(rhs, ContractStrip):
        return strip_overlaps(lhs, rhs)
    return tenor_to_date_range(lhs).overlaps(tenor_to_date_range(rhs))


def tenor_intersection(lhs: Any, rhs: Any) -> DateRange:
    return tenor_to_date_range(lhs).intersection(tenor_to_date_range(rhs))


def normalise_tenor(
    value: Any, *, profile: str | None = None, context: Any = None
) -> Any:
    """Convert raw dates, pairs, YearSeason, or strings to canonical tenor objects."""
    if isinstance(value, str):
        return parse_tenor(value, profile=profile, context=context)
    if type(value) is date:
        return DailyTenor(value)
    if isinstance(value, YearSeason):
        return Season.from_year_season(value)
    if (
        isinstance(value, tuple)
        and len(value) == 2
        and all(type(x) is int for x in value)
    ):
        return YearMonth(value[0], value[1])
    validate_tenor(value)
    return value


def parse_tenor(
    text: str,
    *,
    profile: str | None = None,
    context: Any = None,
    reference_date: date | None = None,
    as_of: datetime | UTCTimestamp | None = None,
    resolve: bool = False,
) -> Any:
    """Parse any tenor string using :mod:`commodex.core.calendar.prompt_codes`."""
    from .prompt_codes import parse_prompt_code

    res = parse_prompt_code(
        text,
        profile=profile,
        context=context,
        reference_date=reference_date,
        as_of=as_of,
        resolve=resolve,
        return_result=True,
    )
    return res.tenor


def format_tenor(
    tenor: Any, *, profile: str | None = None, style: str | None = None
) -> str:
    """Format a canonical tenor object using :mod:`commodex.core.calendar.prompt_codes`."""
    from .prompt_codes import format_prompt_code

    return format_prompt_code(tenor, profile=profile, style=style)


def resolve_tenor(
    tenor: Any,
    *,
    context: Any = None,
    reference_date: date | None = None,
    as_of: datetime | UTCTimestamp | None = None,
) -> Any:
    """Resolve a :class:`RelativeTenor` or return an already absolute tenor unchanged."""
    if not is_relative_tenor(tenor):
        return tenor
    from .prompt_codes import resolve_prompt_code

    return resolve_prompt_code(
        tenor, context=context, reference_date=reference_date, as_of=as_of
    )


__all__ = (
    "ABSOLUTE_TENOR_TYPES",
    "DEFAULT_SEASON_DEFINITIONS",
    "EUROPEAN_GAS_SUMMER",
    "EUROPEAN_GAS_WINTER",
    "NORTH_AMERICAN_INJECTION",
    "NORTH_AMERICAN_WITHDRAWAL",
    "AnchorType",
    "BimonthlyTenor",
    "CalendarYear",
    "ComplianceYear",
    "ContractStrip",
    "CropYear",
    "CustomTenor",
    "DailyTenor",
    "DeliveryTenor",
    "EventLinkedTenor",
    "FinancialYear",
    "FortnightlyTenor",
    "FourMonthlyTenor",
    "FuturesMonthCode",
    "GasYear",
    "ISOWeek",
    "IntradayTenor",
    "LMEPromptType",
    "MarketingYear",
    "MultiYear",
    "PromptDateTenor",
    "RelativeTenor",
    "Season",
    "SeasonDefinition",
    "TenorClassification",
    "VintageYear",
    "WaterYear",
    "WeekendTenor",
    "YearHalf",
    "YearLabelPolicy",
    "YearMonth",
    "YearQuarter",
    "YearSeason",
    "combine_strips",
    "compare_tenors",
    "date_to_month_tenor",
    "date_to_quarter_tenor",
    "date_to_year_tenor",
    "decompose_strip",
    "expand_strip",
    "expand_tenor",
    "format_tenor",
    "generate_contract_strip",
    "get_strip_component_count",
    "is_relative_tenor",
    "months_between_tenors",
    "next_tenor",
    "normalise_tenor",
    "offset_days",
    "offset_half_years",
    "offset_months",
    "offset_quarters",
    "offset_tenor",
    "offset_weeks",
    "offset_years",
    "parse_tenor",
    "previous_tenor",
    "resolve_tenor",
    "strip_contains",
    "strip_difference",
    "strip_intersection",
    "strip_overlaps",
    "tenor_classification",
    "tenor_contains",
    "tenor_distance",
    "tenor_intersection",
    "tenor_overlaps",
    "tenor_to_date_range",
    "validate_strip_components",
    "validate_strip_contiguity",
    "validate_tenor",
)

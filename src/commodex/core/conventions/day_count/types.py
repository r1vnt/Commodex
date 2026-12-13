"""Definitions, inputs and results for the public day-count API."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ...calendar.periods.types import DeliveryProfile, PricingPeriodContext
from ..enums import IntervalBoundary
from .actual import _Number, actual_days
from .enums import CountBasis


@dataclass(frozen=True, slots=True)
class DayCountConvention:
    """A fraction calculator and its signed numerator, defaulting to actual days."""

    convention_id: str
    year_fraction: Callable[..., Decimal]
    day_count: Callable[..., int] = actual_days

    def __post_init__(self):
        if not isinstance(self.convention_id, str) or not self.convention_id.strip():
            raise ValueError("Expected a non-empty convention_id")
        if not callable(self.year_fraction) or not callable(self.day_count):
            raise TypeError("Expected callable day-count calculators")


@dataclass(frozen=True, slots=True, kw_only=True)
class DayCountContext:
    """Reusable contractual inputs. Omitted fields retain each calculator's defaults."""

    denominator: _Number | None = None
    frequency: int | None = None
    next_coupon_date: date | None = None
    reference_start: date | None = None
    reference_end: date | None = None
    reference_periods: tuple[tuple[date, date], ...] | None = None
    end_of_month: bool | None = None
    maturity_date: date | None = None
    is_maturity: bool | None = None
    boundary: IntervalBoundary | str | None = None
    calendar: object | None = None
    profile: DeliveryProfile | None = None
    pricing_context: PricingPeriodContext | None = None


@dataclass(frozen=True, slots=True)
class DayCountResult:
    """Financial counts or physical exposure. Hours are eligible elapsed hours."""

    convention_id: str
    start: date | datetime
    end: date | datetime
    basis: CountBasis | None = None
    actual_days: int | None = None
    convention_days: int | None = None
    eligible_days: int | None = None
    elapsed_seconds: Decimal | None = None
    hours: Decimal | None = None
    year_fraction: Decimal | None = None
    weighted_exposure: Decimal | None = None
    calendar_id: str | None = None
    calendar_version: str | None = None

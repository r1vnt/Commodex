"""Cash collateral remuneration and day-count accrual conventions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ..day_count import DayCountConvention, year_fraction
from ..day_count.registry import DEFAULT_REGISTRY
from .enums import MarginType, NegativeRatePolicy, RemunerationCompounding

__all__ = [
    "CashCollateralRemunerationRule",
    "CollateralRemunerationConvention",
]

_BPS_DIVISOR = Decimal("10000")


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, (int, str)):
        result = Decimal(value)
    else:
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


@dataclass(frozen=True, slots=True)
class CashCollateralRemunerationRule:
    """Interest remuneration and day-count convention for cash collateral in one currency."""

    currency: str
    reference_rate_id: str
    spread_bps: Decimal = Decimal("0")
    day_count_convention: DayCountConvention | str = "ACT/360"
    compounding: RemunerationCompounding = RemunerationCompounding.SIMPLE
    negative_rate_policy: NegativeRatePolicy = NegativeRatePolicy.PASS_THROUGH
    rate_floor: Decimal | None = None
    payment_frequency: str = "monthly"
    calendar_id: str | None = None
    margin_types: tuple[MarginType, ...] = (
        MarginType.VARIATION_MARGIN,
        MarginType.INITIAL_MARGIN,
    )
    notes: str = ""

    def __post_init__(self) -> None:
        spread = _decimal(self.spread_bps, "spread_bps")
        if not isinstance(self.day_count_convention, DayCountConvention):
            dc_id = _text(self.day_count_convention, "day_count_convention")
            object.__setattr__(self, "day_count_convention", dc_id)

        comp = RemunerationCompounding(self.compounding)
        neg = NegativeRatePolicy(self.negative_rate_policy)
        floor = _decimal(self.rate_floor, "rate_floor") if self.rate_floor is not None else None
        if neg is NegativeRatePolicy.CUSTOM_FLOOR and floor is None:
            raise ValueError("rate_floor is required when negative_rate_policy is CUSTOM_FLOOR")
        if neg is NegativeRatePolicy.FLOOR_AT_ZERO and floor is None:
            floor = Decimal("0")

        mtypes = tuple(MarginType(m) for m in self.margin_types)
        if not mtypes:
            raise ValueError("margin_types must be non-empty")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "currency", _text(self.currency, "currency").upper())
        object.__setattr__(
            self, "reference_rate_id", _text(self.reference_rate_id, "reference_rate_id")
        )
        object.__setattr__(self, "spread_bps", spread)
        object.__setattr__(self, "compounding", comp)
        object.__setattr__(self, "negative_rate_policy", neg)
        object.__setattr__(self, "rate_floor", floor)
        object.__setattr__(
            self, "payment_frequency", _text(self.payment_frequency, "payment_frequency")
        )
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(self, "margin_types", mtypes)

    @property
    def day_count_id(self) -> str:
        """Canonical day-count identifier string."""
        if isinstance(self.day_count_convention, DayCountConvention):
            return str(self.day_count_convention.convention_id)
        return self.day_count_convention

    def effective_rate(self, benchmark_rate: Decimal | int | str) -> Decimal:
        """Compute effective remuneration rate after applying ``spread_bps`` and rate floor."""
        rate = _decimal(benchmark_rate, "benchmark_rate") + (self.spread_bps / _BPS_DIVISOR)
        if self.negative_rate_policy is NegativeRatePolicy.FLOOR_AT_ZERO:
            return max(Decimal("0"), rate)
        if self.negative_rate_policy is NegativeRatePolicy.CUSTOM_FLOOR:
            assert self.rate_floor is not None
            return max(self.rate_floor, rate)
        return rate

    def resolve_day_count(self) -> DayCountConvention:
        """Resolve ``day_count_convention`` into a :class:`DayCountConvention` instance."""
        if isinstance(self.day_count_convention, DayCountConvention):
            return self.day_count_convention
        return DEFAULT_REGISTRY.get(self.day_count_convention)

    def simple_interest_accrual(
        self,
        principal: Decimal | int | str,
        benchmark_rate: Decimal | int | str,
        start_date: date,
        end_date: date,
    ) -> Decimal:
        """Compute simple cash-collateral interest accrual over ``[start_date, end_date)``."""
        p = _decimal(principal, "principal")
        if p < 0:
            raise ValueError("principal must be non-negative")
        start = _exact_date(start_date, "start_date")
        end = _exact_date(end_date, "end_date")
        if end < start:
            raise ValueError("end_date must be >= start_date")
        dc = self.resolve_day_count()
        yf = year_fraction(start, end, dc)
        return p * self.effective_rate(benchmark_rate) * yf


@dataclass(frozen=True, slots=True)
class CollateralRemunerationConvention:
    """Collection of per-currency cash collateral remuneration rules."""

    rules: tuple[CashCollateralRemunerationRule, ...] = ()
    remuneration_enabled: bool = True
    notes: str = ""

    def __post_init__(self) -> None:
        rules = tuple(self.rules)
        if any(not isinstance(r, CashCollateralRemunerationRule) for r in rules):
            raise TypeError("rules must contain CashCollateralRemunerationRule instances")
        if type(self.remuneration_enabled) is not bool:
            raise TypeError("remuneration_enabled must be bool")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "rules", rules)

    def rule_for_currency(self, currency: str) -> CashCollateralRemunerationRule | None:
        """Return the remuneration rule for ``currency``, if configured."""
        target = _text(currency, "currency").upper()
        for rule in self.rules:
            if rule.currency == target:
                return rule
        return None

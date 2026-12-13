"""Index-linked and lagged-index pricing specifications."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.units.registry import parse_unit
from ..identifiers import _text
from .enums import WindowOffsetUnit
from .pricing_period import PricingPeriodSpecification

__all__ = [
    "IndexLinkedPriceSpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be an exact Decimal or int, not {type(value).__name__}")
    dec = Decimal(value)
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


@dataclass(frozen=True, slots=True)
class IndexLinkedPriceSpecification:
    """Declarative index-linked (or lagged-index) contractual pricing specification."""

    index_id: str
    multiplier: Decimal = Decimal("1")
    lag_periods: int = 0
    lag_unit: WindowOffsetUnit | str = WindowOffsetUnit.MONTHS
    additive_offset: Decimal = Decimal("0")
    base_index_level: Decimal | None = None
    pricing_period: PricingPeriodSpecification | None = None
    currency: str | None = None
    quotation_unit: str | None = None
    index_provider_id: str | None = None
    reset_frequency: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "index_id", _text(self.index_id, "index_id"))
        mult = _exact_decimal(self.multiplier, "multiplier")
        if mult == 0:
            raise ValueError("multiplier cannot be zero")
        object.__setattr__(self, "multiplier", mult)
        if isinstance(self.lag_periods, bool) or not isinstance(self.lag_periods, int):
            raise TypeError("lag_periods must be an integer")
        if self.lag_periods < 0:
            raise ValueError("lag_periods cannot be negative")
        object.__setattr__(self, "lag_unit", WindowOffsetUnit(self.lag_unit))
        object.__setattr__(self, "additive_offset", _exact_decimal(self.additive_offset, "additive_offset"))
        if self.base_index_level is not None:
            base = _exact_decimal(self.base_index_level, "base_index_level")
            if base <= 0:
                raise ValueError("base_index_level must be strictly positive")
            object.__setattr__(self, "base_index_level", base)
        if self.pricing_period is not None and not isinstance(self.pricing_period, PricingPeriodSpecification):
            raise TypeError("pricing_period must be a PricingPeriodSpecification")
        ccy = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", ccy.upper() if ccy is not None else None)
        unit = _opt_text(self.quotation_unit, "quotation_unit")
        if unit is not None:
            parse_unit(unit)
        object.__setattr__(self, "quotation_unit", unit)
        object.__setattr__(self, "index_provider_id", _opt_text(self.index_provider_id, "index_provider_id"))
        object.__setattr__(self, "reset_frequency", _opt_text(self.reset_frequency, "reset_frequency"))

    @property
    def is_lagged(self) -> bool:
        return self.lag_periods > 0

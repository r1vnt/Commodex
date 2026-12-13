"""Benchmark-plus-differential pricing specifications."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.units.registry import parse_unit
from ..identifiers import _text
from .enums import DifferentialCategory, DifferentialMode, PricingSpecificationScope
from .pricing_period import PricingPeriodSpecification

__all__ = [
    "DifferentialComponentSpecification",
    "DifferentialPriceSpecification",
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
class DifferentialComponentSpecification:
    """Declarative specification of a single contractual price differential component."""

    name: str
    category: DifferentialCategory | str = DifferentialCategory.LOCATION
    mode: DifferentialMode | str = DifferentialMode.ADDITIVE
    value: Decimal | None = None
    currency: str | None = None
    unit: str | None = None
    reference_id: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _text(self.name, "name"))
        object.__setattr__(self, "category", DifferentialCategory(self.category))
        object.__setattr__(self, "mode", DifferentialMode(self.mode))
        if self.value is not None:
            object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        ccy = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", ccy.upper() if ccy is not None else None)
        unit = _opt_text(self.unit, "unit")
        if unit is not None:
            parse_unit(unit)
        object.__setattr__(self, "unit", unit)
        object.__setattr__(self, "reference_id", _opt_text(self.reference_id, "reference_id"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True)
class DifferentialPriceSpecification:
    """Declarative benchmark-plus-differential pricing specification."""

    benchmark_id: str
    adjustments: tuple[DifferentialComponentSpecification, ...]
    pricing_period: PricingPeriodSpecification | None = None
    currency: str | None = None
    quotation_unit: str | None = None
    scope: PricingSpecificationScope | str = PricingSpecificationScope.PRODUCT

    def __post_init__(self) -> None:
        object.__setattr__(self, "benchmark_id", _text(self.benchmark_id, "benchmark_id"))
        items = tuple(self.adjustments)
        if not items:
            raise ValueError("DifferentialPriceSpecification requires at least one adjustment")
        if any(not isinstance(item, DifferentialComponentSpecification) for item in items):
            raise TypeError("adjustments must contain DifferentialComponentSpecification instances")
        if len({item.name for item in items}) != len(items):
            raise ValueError("Differential adjustment names must be unique")
        object.__setattr__(self, "adjustments", items)
        if self.pricing_period is not None and not isinstance(self.pricing_period, PricingPeriodSpecification):
            raise TypeError("pricing_period must be a PricingPeriodSpecification")
        ccy = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", ccy.upper() if ccy is not None else None)
        unit = _opt_text(self.quotation_unit, "quotation_unit")
        if unit is not None:
            parse_unit(unit)
        object.__setattr__(self, "quotation_unit", unit)
        object.__setattr__(self, "scope", PricingSpecificationScope(self.scope))

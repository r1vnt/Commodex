"""Floating benchmark-referenced pricing specifications."""

from __future__ import annotations

from dataclasses import dataclass

from ....core.units.registry import parse_unit
from ..identifiers import _text
from .enums import ObservationSelection
from .pricing_period import PricingPeriodSpecification

__all__ = [
    "FloatingPriceSpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True)
class FloatingPriceSpecification:
    """Declarative floating-price specification linked to an external benchmark and fixing period."""

    benchmark_id: str
    fixing_period: PricingPeriodSpecification
    currency: str | None = None
    quotation_unit: str | None = None
    observation_selection: ObservationSelection | str = ObservationSelection.SETTLEMENT
    benchmark_provider_id: str | None = None
    publication_calendar_id: str | None = None
    publication_lag_days: int = 0
    allow_negative_price: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "benchmark_id", _text(self.benchmark_id, "benchmark_id"))
        if not isinstance(self.fixing_period, PricingPeriodSpecification):
            raise TypeError("fixing_period must be a PricingPeriodSpecification")
        ccy = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", ccy.upper() if ccy is not None else None)
        unit = _opt_text(self.quotation_unit, "quotation_unit")
        if unit is not None:
            parse_unit(unit)
        object.__setattr__(self, "quotation_unit", unit)
        object.__setattr__(self, "observation_selection", ObservationSelection(self.observation_selection))
        object.__setattr__(self, "benchmark_provider_id", _opt_text(self.benchmark_provider_id, "benchmark_provider_id"))
        object.__setattr__(self, "publication_calendar_id", _opt_text(self.publication_calendar_id, "publication_calendar_id"))
        if isinstance(self.publication_lag_days, bool) or not isinstance(self.publication_lag_days, int):
            raise TypeError("publication_lag_days must be an integer")
        if self.publication_lag_days < 0:
            raise ValueError("publication_lag_days cannot be negative")
        if type(self.allow_negative_price) is not bool:
            raise TypeError("allow_negative_price must be bool")

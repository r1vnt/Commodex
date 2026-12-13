"""Provisional pricing specifications separating preliminary and final pricing references."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..identifiers import _text
from .enums import WindowOffsetUnit
from .pricing_period import PricingPeriodSpecification

__all__ = [
    "ProvisionalPriceSpecification",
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
class ProvisionalPriceSpecification:
    """Declarative provisional pricing specification (preliminary & final references + true-up)."""

    preliminary_reference_id: str
    final_reference_id: str
    preliminary_pricing_period: PricingPeriodSpecification | None = None
    final_pricing_period: PricingPeriodSpecification | None = None
    provisional_percentage: Decimal = Decimal("1")
    true_up_lag_value: int | None = None
    true_up_lag_unit: WindowOffsetUnit | str = WindowOffsetUnit.BUSINESS_DAYS
    true_up_calendar_id: str | None = None
    allow_multiple_revisions: bool = False
    requires_final_assay: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "preliminary_reference_id",
            _text(self.preliminary_reference_id, "preliminary_reference_id"),
        )
        object.__setattr__(
            self,
            "final_reference_id",
            _text(self.final_reference_id, "final_reference_id"),
        )
        if self.preliminary_pricing_period is not None and not isinstance(
            self.preliminary_pricing_period, PricingPeriodSpecification
        ):
            raise TypeError("preliminary_pricing_period must be a PricingPeriodSpecification")
        if self.final_pricing_period is not None and not isinstance(
            self.final_pricing_period, PricingPeriodSpecification
        ):
            raise TypeError("final_pricing_period must be a PricingPeriodSpecification")
        pct = _exact_decimal(self.provisional_percentage, "provisional_percentage")
        if pct <= 0 or pct > 1:
            raise ValueError("provisional_percentage must be in (0, 1]")
        object.__setattr__(self, "provisional_percentage", pct)
        if self.true_up_lag_value is not None:
            if isinstance(self.true_up_lag_value, bool) or not isinstance(self.true_up_lag_value, int):
                raise TypeError("true_up_lag_value must be an integer")
            if self.true_up_lag_value < 0:
                raise ValueError("true_up_lag_value cannot be negative")
        object.__setattr__(self, "true_up_lag_unit", WindowOffsetUnit(self.true_up_lag_unit))
        object.__setattr__(self, "true_up_calendar_id", _opt_text(self.true_up_calendar_id, "true_up_calendar_id"))
        if type(self.allow_multiple_revisions) is not bool:
            raise TypeError("allow_multiple_revisions must be bool")
        if type(self.requires_final_assay) is not bool:
            raise TypeError("requires_final_assay must be bool")

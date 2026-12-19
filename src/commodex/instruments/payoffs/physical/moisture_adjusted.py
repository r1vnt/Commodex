"""Moisture-adjusted (wet-to-dry weight) physical commodity payoff (Section 18.1 & 18.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import resolve_linear_input
from ..primitives.types import _exact_decimal
from .base import BasePhysicalPayoff

__all__ = ("MoistureAdjustedPhysicalPayoff",)


@dataclass(frozen=True, kw_only=True)
class MoistureAdjustedPhysicalPayoff(BasePhysicalPayoff):
    """Converts wet mass ``W_wet`` to dry mass ``W_dry = W_wet * (1 - m)`` (coal, concentrates, grains)."""

    wet_quantity_key: str
    moisture_fraction_key: str
    contract_price: Decimal | None = None
    price_key: str | None = None
    max_moisture_fraction: Decimal | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "wet_quantity_key", _text(self.wet_quantity_key, "wet_quantity_key"))
        object.__setattr__(self, "moisture_fraction_key", _text(self.moisture_fraction_key, "moisture_fraction_key"))
        object.__setattr__(self, "quantity_key", self.wet_quantity_key)
        super().__post_init__()
        if self.contract_price is not None:
            object.__setattr__(self, "contract_price", _exact_decimal(self.contract_price, "contract_price"))
        if self.price_key is not None:
            object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        if self.contract_price is None and self.price_key is None:
            raise ValueError("MoistureAdjustedPhysicalPayoff requires contract_price or price_key")
        if self.max_moisture_fraction is not None:
            mm = _exact_decimal(self.max_moisture_fraction, "max_moisture_fraction")
            if mm < Decimal("0") or mm >= Decimal("1"):
                raise ValueError("max_moisture_fraction must lie in [0, 1)")
            object.__setattr__(self, "max_moisture_fraction", mm)

    def _resolve_quantity(self, context: Any) -> tuple[Decimal | None, tuple[str, ...]]:
        wet, ok_w = resolve_linear_input(context, self.wet_quantity_key)
        moist, ok_m = resolve_linear_input(context, self.moisture_fraction_key)
        missing: list[str] = []
        if not ok_w or wet is None:
            missing.append(self.wet_quantity_key)
        if not ok_m or moist is None:
            missing.append(self.moisture_fraction_key)
        if missing or wet is None or moist is None:
            return None, tuple(missing)
        if wet < Decimal("0"):
            raise ValueError(f"wet quantity cannot be negative (got {wet})")
        if moist < Decimal("0") or moist >= Decimal("1"):
            raise ValueError(f"moisture_fraction must lie in [0, 1) (got {moist})")
        if self.max_moisture_fraction is not None and moist > self.max_moisture_fraction:
            raise ValueError(
                f"Observed moisture {moist} exceeds contractual maximum {self.max_moisture_fraction}"
            )
        return wet * (Decimal("1") - moist), ()

    def _resolve_unit_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...], tuple[str, ...]]:
        p, ok = resolve_linear_input(context, self.price_key, static_value=self.contract_price, is_parameter=True)
        if not ok or p is None:
            return None, (self.price_key or "contract_price",), ()
        return p, (), ("quantity_basis=dry_moisture_adjusted",)

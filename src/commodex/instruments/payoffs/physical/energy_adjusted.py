"""Energy-adjusted (calorific value / thermal content) physical commodity payoff (Section 18.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import resolve_linear_input
from ..primitives.types import _exact_decimal
from .base import BasePhysicalPayoff

__all__ = ("EnergyAdjustedPhysicalPayoff",)


@dataclass(frozen=True, kw_only=True)
class EnergyAdjustedPhysicalPayoff(BasePhysicalPayoff):
    """Adjusts physical settlement for calorific value: either ``E = Q_mass * CV`` or ``P * (CV / CV_basis)``."""

    mass_or_volume_key: str
    calorific_value_key: str
    basis_calorific_value: Decimal | None = None
    contract_price: Decimal | None = None
    price_key: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "mass_or_volume_key", _text(self.mass_or_volume_key, "mass_or_volume_key"))
        object.__setattr__(self, "calorific_value_key", _text(self.calorific_value_key, "calorific_value_key"))
        object.__setattr__(self, "quantity_key", self.mass_or_volume_key)
        super().__post_init__()
        if self.basis_calorific_value is not None:
            bcv = _exact_decimal(self.basis_calorific_value, "basis_calorific_value")
            if bcv <= Decimal("0"):
                raise ValueError("basis_calorific_value must be > 0")
            object.__setattr__(self, "basis_calorific_value", bcv)
        if self.contract_price is not None:
            object.__setattr__(self, "contract_price", _exact_decimal(self.contract_price, "contract_price"))
        if self.price_key is not None:
            object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        if self.contract_price is None and self.price_key is None:
            raise ValueError("EnergyAdjustedPhysicalPayoff requires contract_price or price_key")

    def _resolve_quantity(self, context: Any) -> tuple[Decimal | None, tuple[str, ...]]:
        mv, ok_mv = resolve_linear_input(context, self.mass_or_volume_key)
        cv, ok_cv = resolve_linear_input(context, self.calorific_value_key)
        missing: list[str] = []
        if not ok_mv or mv is None:
            missing.append(self.mass_or_volume_key)
        if not ok_cv or cv is None:
            missing.append(self.calorific_value_key)
        if missing or mv is None or cv is None:
            return None, tuple(missing)
        if mv < Decimal("0") or cv <= Decimal("0"):
            raise ValueError(f"mass/volume ({mv}) must be >= 0 and calorific value ({cv}) must be > 0")
        if self.basis_calorific_value is None:
            # Direct energy quantity E = Q_mass * CV (e.g. LNG m3 * MMBtu/m3 -> MMBtu)
            return mv * cv, ()
        # Mass stays in mass units; price is scaled by CV / CV_basis in _resolve_unit_price
        return mv, ()

    def _resolve_unit_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...], tuple[str, ...]]:
        p, ok_p = resolve_linear_input(context, self.price_key, static_value=self.contract_price, is_parameter=True)
        cv, ok_cv = resolve_linear_input(context, self.calorific_value_key)
        missing: list[str] = []
        if not ok_p or p is None:
            missing.append(self.price_key or "contract_price")
        if not ok_cv or cv is None:
            missing.append(self.calorific_value_key)
        if missing or p is None or cv is None:
            return None, tuple(missing), ()
        if self.basis_calorific_value is not None:
            adj_p = p * (cv / self.basis_calorific_value)
            return adj_p, (), ("energy_mode=pro_rata_price", f"calorific_value={format(cv.normalize(), 'f')}")
        return p, (), ("energy_mode=energy_quantity", f"calorific_value={format(cv.normalize(), 'f')}")

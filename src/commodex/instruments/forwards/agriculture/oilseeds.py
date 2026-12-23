"""Oilseed forwards: oil content premiums, origin, quality and future harvest delivery."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...cashflows.money import _exact_decimal
from ...spot.agriculture.oilseeds import Oilseed
from ..commodity import is_mass, positive
from ..exceptions import ForwardValidationError
from .common import AgriculturalForward

__all__ = ["OilContentTerms", "Oilseed", "OilseedForward"]


@dataclass(frozen=True, slots=True, kw_only=True)
class OilContentTerms:
    """Each point of oil above (below) ``basis_pct`` adds (removes) ``factor`` of the price.

    ``factor`` is a fraction of the price per percentage point, for example
    1.5 for a 1.5% price change per point. ``cap_pct`` limits the credited
    oil content.
    """

    basis_pct: Decimal
    factor: Decimal
    cap_pct: Decimal | None = None

    def __post_init__(self):
        object.__setattr__(self, "basis_pct", positive(self.basis_pct, "oil basis"))
        object.__setattr__(self, "factor", positive(self.factor, "oil factor"))
        if self.cap_pct is not None:
            object.__setattr__(self, "cap_pct", positive(self.cap_pct, "oil cap"))
            if self.cap_pct <= self.basis_pct:
                raise ForwardValidationError("The oil cap must exceed the basis")


@dataclass(frozen=True, slots=True, kw_only=True)
class OilseedForward(AgriculturalForward):
    seed: Oilseed
    oil: OilContentTerms | None = None

    def __post_init__(self):
        AgriculturalForward.__post_init__(self)
        object.__setattr__(self, "seed", Oilseed(self.seed))
        self.require_quantity_unit(is_mass, "a mass")
        self.require_price_basis("kg")
        if self.oil is not None and not isinstance(self.oil, OilContentTerms):
            raise ForwardValidationError("Expected oil content terms")

    def oil_adjustment(self, price, oil_pct) -> Decimal:
        """The signed per-unit price adjustment for a measured oil content."""
        if self.oil is None:
            raise ForwardValidationError("No oil content terms are agreed")
        oil = _exact_decimal(oil_pct, "oil content")
        if self.oil.cap_pct is not None:
            oil = min(oil, self.oil.cap_pct)
        return _exact_decimal(price, "price") * (oil - self.oil.basis_pct) * self.oil.factor / 100

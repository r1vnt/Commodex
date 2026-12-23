"""Minor metal forwards: purity, physical form and lot specifications.

Minor metals (cobalt, indium, gallium, germanium, bismuth, antimony...)
trade in small lots of a stated form (ingot, powder, granules, cathode) and
minimum purity. A :class:`LotSpecification` fixes the lot size, its
tolerance and packaging; each delivered lot is checked against it.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ..commodity import fraction
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .common import MetalDeliveryTerms, MetalForward

__all__ = ["LotSpecification", "MinorMetalForward"]


@dataclass(frozen=True, slots=True, kw_only=True)
class LotSpecification:
    lot_size: QuantityAmount
    tolerance: Decimal = Decimal(0)
    packaging: str | None = None

    def __post_init__(self):
        if not isinstance(self.lot_size, QuantityAmount) or self.lot_size.magnitude <= 0:
            raise ForwardValidationError("A lot size is a positive quantity")
        object.__setattr__(self, "tolerance", fraction(self.tolerance, "lot tolerance"))
        if self.packaging is not None:
            _text(self.packaging, "packaging")

    def breach(self, lot: QuantityAmount) -> str | None:
        size = lot.to(self.lot_size.unit).magnitude
        low = self.lot_size.magnitude * (1 - self.tolerance)
        high = self.lot_size.magnitude * (1 + self.tolerance)
        if not low <= size <= high:
            return f"lot of {size} {self.lot_size.unit} is outside {low}-{high}"
        return None


@dataclass(frozen=True, slots=True, kw_only=True)
class MinorMetalForward(MetalForward):
    metal: str
    form: str
    minimum_purity: Decimal
    lot: LotSpecification
    delivery: MetalDeliveryTerms | None = None

    def __post_init__(self):
        MetalForward.__post_init__(self)
        object.__setattr__(self, "metal", _text(self.metal, "metal"))
        object.__setattr__(self, "form", _text(self.form, "physical form"))
        purity = fraction(self.minimum_purity, "minimum purity")
        if purity == 0:
            raise ForwardValidationError("A minimum purity must be positive")
        object.__setattr__(self, "minimum_purity", purity)
        if not isinstance(self.lot, LotSpecification):
            raise ForwardValidationError("Expected a lot specification")
        if self.delivery is not None and not isinstance(self.delivery, MetalDeliveryTerms):
            raise ForwardValidationError("Expected metal delivery terms")

    def lot_problems(self, lot: QuantityAmount, *, purity, form: str) -> tuple[str, ...]:
        problems = []
        if (breach := self.lot.breach(lot)) is not None:
            problems.append(breach)
        if _exact_decimal(purity, "purity") < self.minimum_purity:
            problems.append(f"purity {purity} is below {self.minimum_purity}")
        if form != self.form:
            problems.append(f"form {form} is not {self.form}")
        return tuple(problems)

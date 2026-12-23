"""Pulp and paper forwards: future pulp, paper and packaging deliveries.

Market pulp is invoiced in air-dry tonnes: the dry fibre mass restated at a
contractual dryness (conventionally 90%). Paper and board are specified by
grammage; a delivered reel outside the agreed grammage range is reported.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ...spot.industrial.pulp_and_paper import PaperProduct
from ..commodity import fraction, is_mass
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .common import IndustrialForward

__all__ = ["PaperProduct", "PulpAndPaperForward"]


@dataclass(frozen=True, slots=True, kw_only=True)
class PulpAndPaperForward(IndustrialForward):
    product: PaperProduct
    grade: str
    air_dry_dryness: Decimal = Decimal("0.9")
    grammage_range: tuple[Decimal, Decimal] | None = None

    def __post_init__(self):
        IndustrialForward.__post_init__(self)
        object.__setattr__(self, "product", PaperProduct(self.product))
        object.__setattr__(self, "grade", _text(self.grade, "grade"))
        dryness = fraction(self.air_dry_dryness, "air-dry dryness")
        if dryness == 0:
            raise ForwardValidationError("Air-dry dryness must be positive")
        object.__setattr__(self, "air_dry_dryness", dryness)
        if self.grammage_range is not None:
            if self.product is PaperProduct.PULP:
                raise ForwardValidationError("Grammage applies to paper and packaging, not pulp")
            low, high = (_exact_decimal(v, "grammage") for v in self.grammage_range)
            if low <= 0 or low > high:
                raise ForwardValidationError("A grammage range needs a positive minimum no greater than its maximum")
            object.__setattr__(self, "grammage_range", (low, high))
        self.require_quantity_unit(is_mass, "a mass")

    def air_dry_tonnes(self, gross: QuantityAmount, *, moisture) -> QuantityAmount:
        """Gross mass x (1 - moisture) / air-dry dryness, in tonnes."""
        if self.product is not PaperProduct.PULP:
            raise ForwardValidationError("Air-dry tonnes apply to pulp")
        dry = 1 - fraction(moisture, "moisture")
        return gross.to("tonne").scaled(dry / self.air_dry_dryness)

    def grammage_problem(self, measured) -> str | None:
        if self.grammage_range is None:
            return None
        value = _exact_decimal(measured, "grammage")
        low, high = self.grammage_range
        return None if low <= value <= high else f"grammage {value} g/m^2 is outside {low}-{high}"

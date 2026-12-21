"""Pulp grade, moisture basis, paper grammage and packaging terms."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ....core.units.assays.agriculture.forestry import PaperAssay, PulpLumberAssay
from ..exceptions import SpotValidationError
from .common import IndustrialSpot


class PaperProduct(StrEnum):
    PULP = "pulp"
    PAPER = "paper"
    PACKAGING = "packaging"


@dataclass(frozen=True, slots=True, kw_only=True)
class PulpAndPaperSpot(IndustrialSpot):
    product: PaperProduct
    assay: PaperAssay | PulpLumberAssay | None = None

    def __post_init__(self):
        IndustrialSpot.__post_init__(self)
        object.__setattr__(self, "product", PaperProduct(self.product))
        if self.assay is None:
            return
        if self.product == PaperProduct.PULP:
            if not isinstance(self.assay, PulpLumberAssay) or self.assay.product_type != "pulp":
                raise SpotValidationError("Expected a pulp assay")
            if self.terms.moisture_fraction not in (None, Decimal(str(self.assay.moisture_pct)) / 100):
                raise SpotValidationError("Conflicting pulp moisture")
        elif not isinstance(self.assay, PaperAssay):
            raise SpotValidationError("Expected paper or packaging specifications")

    def air_dry_mass(self, mass):
        if self.product != PaperProduct.PULP:
            raise SpotValidationError("Air-dry pulp basis requires a pulp contract")
        return self.require_assay().mass_to_admt(mass)

    def sheet_mass(self, area):
        if self.product == PaperProduct.PULP:
            raise SpotValidationError("Paper area requires a paper product")
        return self.require_assay().area_to_mass(area)

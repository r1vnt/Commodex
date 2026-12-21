"""Commercial recovery of supplied feed, with a single explicit yield model."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ....core.units.assays.agriculture.forestry import PaperAssay
from ....core.units.assays.base import scale_mass
from ....core.units.assays.industrial.polymers import RecycledPolymerAssay
from ...cashflows.money import _exact_decimal
from ..exceptions import MissingSpotInputError, SpotValidationError
from .common import IndustrialSpot


class RecycledMaterial(StrEnum):
    RECOVERED_PAPER = "recovered_paper"
    RECYCLED_PLASTIC = "recycled_plastic"
    INDUSTRIAL_RECYCLABLE = "industrial_recyclable"


@dataclass(frozen=True, slots=True, kw_only=True)
class RecycledMaterialSpot(IndustrialSpot):
    product: RecycledMaterial
    assay: PaperAssay | RecycledPolymerAssay | None = None
    recovery_fraction: Decimal | None = None

    def __post_init__(self):
        IndustrialSpot.__post_init__(self)
        object.__setattr__(self, "product", RecycledMaterial(self.product))
        expected = {RecycledMaterial.RECOVERED_PAPER: PaperAssay,
                    RecycledMaterial.RECYCLED_PLASTIC: RecycledPolymerAssay}
        if self.assay is not None and not isinstance(self.assay, expected.get(self.product, ())):
            raise SpotValidationError("Assay does not match the recovered material")
        if self.recovery_fraction is not None:
            value = _exact_decimal(self.recovery_fraction, "recovery fraction")
            if self.assay is not None or not 0 <= value <= 1:
                raise SpotValidationError("Supply a single recovery model with yields between zero and one")
            object.__setattr__(self, "recovery_fraction", value)

    def recovered_mass(self, feed):
        if isinstance(self.assay, PaperAssay):
            return self.assay.recovered_fibre_mass(feed)
        if isinstance(self.assay, RecycledPolymerAssay):
            return self.assay.pellet_mass(feed)
        if self.recovery_fraction is None:
            raise MissingSpotInputError("No recovery yield supplied")
        return scale_mass(feed, self.recovery_fraction)

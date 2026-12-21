"""Petrochemical feedstocks and products at declared measurement conditions."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ....core.units.assays.industrial.petrochemicals import PetrochemAssay
from ..exceptions import SpotValidationError
from .common import IndustrialSpot


class PetrochemicalType(StrEnum):
    OLEFIN = "olefin"
    AROMATIC = "aromatic"
    FEEDSTOCK = "feedstock"


@dataclass(frozen=True, slots=True, kw_only=True)
class PetrochemicalSpot(IndustrialSpot):
    product: PetrochemicalType
    assay: PetrochemAssay | None = None

    def __post_init__(self):
        IndustrialSpot.__post_init__(self)
        object.__setattr__(self, "product", PetrochemicalType(self.product))
        if self.assay is not None:
            if not isinstance(self.assay, PetrochemAssay):
                raise TypeError("Expected a petrochemical assay")
            if self.terms.purity_fraction not in (None, Decimal(str(self.assay.purity_pct)) / 100):
                raise SpotValidationError("Conflicting petrochemical purity")

    def observed_mass(self, volume, *, observed_temperature):
        return self.require_assay().observed_volume_to_mass(volume, observed_temperature)

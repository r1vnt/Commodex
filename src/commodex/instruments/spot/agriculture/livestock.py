"""Independent observed live and carcass weights. Dressing yields are explicit inputs."""

from dataclasses import dataclass

from ....core.units.assays.agriculture.livestock import LivestockDairyAssay
from ...specifications.identifiers import _text
from ..exceptions import MissingSpotInputError, SpotValidationError
from ..quantities import QuantityObservation
from .common import AgriculturalSpot, check_weight


@dataclass(frozen=True, slots=True, kw_only=True)
class LivestockSpot(AgriculturalSpot):
    species: str
    headcount: int
    live_weight: QuantityObservation | None = None
    carcass_weight: QuantityObservation | None = None
    quality_types = ()

    def __post_init__(self):
        AgriculturalSpot.__post_init__(self)
        object.__setattr__(self, "species", _text(self.species, "species"))
        if type(self.headcount) is not int or self.headcount <= 0:
            raise SpotValidationError("Headcount must be a positive integer")
        check_weight(self.live_weight)
        check_weight(self.carcass_weight)

    def carcass_equivalent(self, assay: LivestockDairyAssay):
        if not isinstance(assay, LivestockDairyAssay) or assay.category != self.species.lower():
            raise SpotValidationError("Dressing assay does not match the livestock species")
        if self.live_weight is None or assay.dressing_pct is None:
            raise MissingSpotInputError("Live weight and dressing percentage are required")
        return assay.live_to_carcass_mass(self.live_weight.quantity)

"""Seafood size and preservation specifications with separately evidenced weight."""

from dataclasses import dataclass

from ....core.units.assays.agriculture.seafood import SeafoodAssay
from ...specifications.identifiers import _text
from ..exceptions import MissingSpotInputError
from ..quantities import QuantityObservation
from .common import AgriculturalSpot, check_weight


@dataclass(frozen=True, slots=True, kw_only=True)
class SeafoodSpot(AgriculturalSpot):
    species: str
    size_grade: str
    preservation: str
    weight: QuantityObservation | None = None
    quality_types = ()

    def __post_init__(self):
        AgriculturalSpot.__post_init__(self)
        for name in ("species", "size_grade", "preservation"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        check_weight(self.weight)

    def net_from_glazed(self, assay: SeafoodAssay):
        if self.weight is None:
            raise MissingSpotInputError("Missing glazed weight")
        return assay.glazed_to_net_mass(self.weight.quantity)

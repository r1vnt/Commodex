"""Fibre strength and staple quality with separate observed and contractual regain."""

from dataclasses import dataclass

from ....core.units.assays.agriculture.fibres import CottonQualitySpec
from ..exceptions import MissingSpotInputError
from .common import AgriculturalSpot


@dataclass(frozen=True, slots=True, kw_only=True)
class CottonSpot(AgriculturalSpot):
    quality_types = (CottonQualitySpec,)

    def invoice_weight(self, mass, *, standard_regain_pct, target_unit):
        if self.quality is None:
            raise MissingSpotInputError("Cotton quality evidence is required")
        return self.quality.conditioned_invoice_mass(
            mass, standard_regain_pct=standard_regain_pct, target_unit=target_unit,
        )

"""Externally graded cargo, pipeline and tank-delivered crude."""

from dataclasses import dataclass

from ...specifications.quality.quality_differentials import QualityDifferential
from ..exceptions import MissingSpotInputError, SpotValidationError
from ..pricing import quality_adjustment
from .cargo import CargoTerms
from .common import EnergySpot


@dataclass(frozen=True, slots=True, kw_only=True)
class CrudeOilSpot(EnergySpot):
    cargo: CargoTerms | None = None
    api_gravity_adjustment: QualityDifferential | None = None
    sulphur_adjustment: QualityDifferential | None = None

    def __post_init__(self):
        EnergySpot.__post_init__(self)
        if self.cargo is not None and not isinstance(self.cargo, CargoTerms):
            raise TypeError("Expected crude cargo particulars")
        if self.cargo and self.instrument.delivery_terms.delivery_mechanism in ("tank_to_tank", "pipeline"):
            raise SpotValidationError("Cargo terms conflict with the selected delivery mechanism")
        for rule in (self.api_gravity_adjustment, self.sulphur_adjustment):
            if rule is not None and not isinstance(rule, QualityDifferential):
                raise TypeError("Expected a quality differential specification")
        self.require_price_basis("bbl", "kg")

    def price_adjustments(self, normalised_values):
        """Return signed inputs for Spot formulas using values in each supplied rule's basis."""
        from ....core.conventions.quality.specifications import evaluate_quality_adjustment

        adjustments = []
        for rule in (self.api_gravity_adjustment, self.sulphur_adjustment):
            if rule is None:
                continue
            if rule.rejection or rule.charge_reference or not rule.adjustment:
                raise SpotValidationError("Resolve rejection or external charge terms separately")
            value = normalised_values.get(rule.attribute_id)
            if value is None:
                raise MissingSpotInputError(f"Missing quality measurement for {rule.attribute_id}")
            result = evaluate_quality_adjustment(rule.adjustment, value)
            if result.is_multiplicative or result.adjustment_unit != self.instrument.pricing_terms.quotation_unit:
                raise SpotValidationError("Expected a signed adjustment in the quotation unit")
            adjustments.append(quality_adjustment(result.value, rule.attribute_id))
        return tuple(adjustments)

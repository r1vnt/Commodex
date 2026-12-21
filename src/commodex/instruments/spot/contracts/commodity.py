"""Shared grade, quantity and pricing interfaces for physical spot families."""

from dataclasses import dataclass

from ....core.units import Q_
from ...specifications.identifiers import _text
from ..delivery import DeliveryLocations, create_delivery_obligation
from ..enums import SpotContractType
from ..exceptions import SpotValidationError
from ..quantities import SpotTolerance
from ..references import GradeReference
from .base import SpotContract


def references(values, label):
    if isinstance(values, str):
        raise TypeError(f"Supply a collection of {label} references")
    return tuple(_text(v, label) for v in values)


@dataclass(frozen=True, slots=True, kw_only=True)
class CommoditySpot:
    """Commodity configuration. Execution, price formulas and revisions belong to SpotContract."""

    contract: SpotContract
    grades: tuple[GradeReference, ...] = ()
    tolerance: SpotTolerance | None = None
    quality_adjustment_references: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.contract, SpotContract) or self.instrument.contract_type == SpotContractType.SERVICE:
            raise SpotValidationError("Expected a commodity spot contract")
        grades = tuple(self.grades)
        commodity = self.instrument.commodity.commodity_id
        if any(not isinstance(g, GradeReference) or g.commodity_id not in (None, commodity) for g in grades):
            raise SpotValidationError("Incompatible commodity grade")
        if self.contract.physical and grades:
            for item in self.contract.physical.instalments:
                if item.grade not in grades:
                    raise SpotValidationError("Instalment grade outside eligible grades")
        selected = self.instrument.delivery_terms.grade_reference
        if selected and grades and selected not in grades:
            raise SpotValidationError("Contracted grade outside eligible grades")
        object.__setattr__(self, "grades", grades)
        if self.tolerance is not None and not isinstance(self.tolerance, SpotTolerance):
            raise TypeError("Expected SpotTolerance")
        object.__setattr__(self, "quality_adjustment_references",
                           references(self.quality_adjustment_references, "quality adjustment"))

    @property
    def instrument(self):
        return self.contract.instrument

    def require_price_basis(self, *units):
        quote = self.instrument.pricing_terms.quote_unit
        if quote is None or not any(
            Q_(1, quote.unit).is_compatible_with(f"{quote.currency}/({unit})") for unit in units
        ):
            raise SpotValidationError(f"Incompatible quotation, expected a price per {units}")

    def delivery_obligation(self, *, locations: DeliveryLocations, **terms):
        return create_delivery_obligation(self.contract, locations=locations, **terms)

    def resolve_price(self, **inputs):
        return self.instrument.resolve_price(**inputs)

"""Shared industrial lot specifications. Hazard codes are externally supplied metadata."""

from dataclasses import dataclass, field
from decimal import Decimal

from ....core.units import Q_
from ....core.units.assays.base import MaterialSpecification
from ....core.units.composition import ElementComposition
from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ...specifications.quality.certification import check_certifications
from ..contracts.commodity import CommoditySpot, references
from ..exceptions import MissingSpotInputError, SpotValidationError
from ..quantities import QuantityReferenceConditions


@dataclass(frozen=True, slots=True)
class IndustrialMeasure:
    amount: Decimal
    unit: str

    def __post_init__(self):
        object.__setattr__(self, "amount", _exact_decimal(self.amount, "measurement"))
        object.__setattr__(self, "unit", _text(self.unit, "measurement unit"))
        if self.amount <= 0:
            raise SpotValidationError("Particle size and viscosity must be positive")
        Q_(self.amount, self.unit)

    def compatible(self, *units):
        quantity = Q_(self.amount, self.unit)
        return any(quantity.is_compatible_with(unit) for unit in units)


@dataclass(frozen=True, slots=True, kw_only=True)
class IndustrialTerms:
    """Fractions are on a 0–1 scale. Moisture denotes water mass divided by wet mass."""

    physical_form: str | None = None
    packaging: str | None = None
    purity_fraction: Decimal | None = None
    moisture_fraction: Decimal | None = None
    composition: ElementComposition | None = None
    particle_size: IndustrialMeasure | None = None
    viscosity: IndustrialMeasure | None = None
    conditions: QuantityReferenceConditions | None = None
    hazard_classifications: tuple[str, ...] = ()
    quality_certificates: tuple[str, ...] = ()

    def __post_init__(self):
        for name in ("physical_form", "packaging"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _text(getattr(self, name), name))
        for name in ("purity_fraction", "moisture_fraction"):
            if getattr(self, name) is not None:
                value = _exact_decimal(getattr(self, name), name)
                if not 0 <= value <= 1:
                    raise SpotValidationError(f"{name} must lie between zero and one")
                object.__setattr__(self, name, value)
        if self.composition is not None and not isinstance(self.composition, ElementComposition):
            raise TypeError("Expected a Core mass composition")
        for name, units in (("particle_size", ("m",)), ("viscosity", ("Pa*s", "m^2/s"))):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, IndustrialMeasure) or not value.compatible(*units)):
                raise SpotValidationError(f"Invalid {name} dimension")
        if self.conditions is not None:
            if not isinstance(self.conditions, QuantityReferenceConditions):
                raise TypeError("Expected quantity reference conditions")
            c = self.conditions
            if c.temperature is not None and not Q_(c.temperature, c.temperature_unit).is_compatible_with("K"):
                raise SpotValidationError("Invalid temperature dimension")
            if c.pressure is not None and not Q_(c.pressure, c.pressure_unit).is_compatible_with("Pa"):
                raise SpotValidationError("Invalid pressure dimension")
            if self.moisture_fraction is not None and c.moisture_fraction not in (None, self.moisture_fraction):
                raise SpotValidationError("Inconsistent moisture references")
        for name in ("hazard_classifications", "quality_certificates"):
            object.__setattr__(self, name, references(getattr(self, name), name))

    def check_certificates(self, supplied):
        return check_certifications(self.quality_certificates, supplied)


@dataclass(frozen=True, slots=True, kw_only=True)
class IndustrialSpot(CommoditySpot):
    terms: IndustrialTerms = field(default_factory=IndustrialTerms)

    def __post_init__(self):
        CommoditySpot.__post_init__(self)
        if not isinstance(self.terms, IndustrialTerms):
            raise TypeError("Expected industrial terms")
        assay = getattr(self, "assay", None)
        if isinstance(assay, MaterialSpecification):
            for name in ("composition", "moisture_fraction"):
                declared, measured = getattr(self.terms, name), getattr(assay, name)
                if declared is not None and measured is not None and declared != measured:
                    raise SpotValidationError(f"Conflicting material {name}")

    def require_assay(self):
        assay = getattr(self, "assay", None)
        if assay is None:
            raise MissingSpotInputError("Supply the applicable material assay")
        return assay

"""Instrument-specific delivery terms and selection of a Core delivery convention."""

from dataclasses import dataclass
from decimal import Decimal

from ....core.conventions.delivery import DeliveryConvention, validate_delivery_convention
from .._common import SpecificationContext
from .delivery_mechanism import DeliveryMechanismConvention
from .delivery_period import DeliveryWindowReference
from .delivery_unit import validate_delivery_unit
from .documentation import DeliveryDocumentationConvention
from .eligible_locations import EligibleLocations
from .location_differentials import LocationDifferential
from .logistics import BilateralDeliveryTerms, IncotermConvention
from .nomination import DeliveryNominationConvention
from .risk_transfer import RiskTransferConvention
from .substitution import SubstitutionConvention
from .title_transfer import TitleTransferConvention
from .validation import validate_delivery_specification


@dataclass(frozen=True, slots=True)
class DeliverySpecification:
    """Contract terms referencing an independently supplied location registry."""

    mechanism: DeliveryMechanismConvention
    eligible_locations: EligibleLocations
    delivery_window: DeliveryWindowReference | None = None
    delivery_unit: str | None = None
    differentials: tuple[LocationDifferential, ...] = ()
    substitution: SubstitutionConvention | None = None
    title_transfer: TitleTransferConvention | None = None
    risk_transfer: RiskTransferConvention | None = None
    nomination: DeliveryNominationConvention | None = None
    documentation: DeliveryDocumentationConvention | None = None
    incoterm: IncotermConvention | None = None
    bilateral_terms: BilateralDeliveryTerms | None = None

    def __post_init__(self):
        if not isinstance(self.mechanism, DeliveryMechanismConvention):
            raise TypeError("Expected a Core DeliveryMechanismConvention")
        if not isinstance(self.eligible_locations, EligibleLocations):
            raise TypeError("Expected EligibleLocations")
        for name, kind in (
            ("delivery_window", DeliveryWindowReference), ("substitution", SubstitutionConvention),
            ("title_transfer", TitleTransferConvention), ("risk_transfer", RiskTransferConvention),
            ("nomination", DeliveryNominationConvention), ("documentation", DeliveryDocumentationConvention),
            ("incoterm", IncotermConvention), ("bilateral_terms", BilateralDeliveryTerms),
        ):
            value = getattr(self, name)
            if value is not None and not isinstance(value, kind):
                raise TypeError(f"Expected {kind.__name__}")
        if self.delivery_unit is not None:
            object.__setattr__(self, "delivery_unit", validate_delivery_unit(self.delivery_unit))
        object.__setattr__(self, "differentials", tuple(self.differentials))
        self.validate()

    def validate(self, registry=None):
        validate_delivery_specification(self, registry)

    def resolve_location(self, registry, context=SpecificationContext()):
        return self.eligible_locations.resolve(registry, context)

    def applicable_differentials(self, registry, context=SpecificationContext()):
        point = self.resolve_location(registry, context)
        return tuple(rule for rule in self.differentials if rule.applies_to(point.location_id, context))

    def location_adjustment(self, registry, context=SpecificationContext(), *, inputs=None) -> Decimal:
        """Sum independent contractual components in one common display unit."""
        rules = self.applicable_differentials(registry, context)
        if len({rule.unit for rule in rules}) > 1:
            raise ValueError("Cannot combine location adjustments in different quotation units")
        return sum((rule.adjustment(inputs) for rule in rules), Decimal(0))

    def as_core_convention(self, registry, context=SpecificationContext(), *, convention_id, version):
        """Resolve the selected location and delegate mechanism and logistics checks to Core."""
        self.validate(registry)
        point = self.resolve_location(registry, context)
        convention = DeliveryConvention(
            convention_id=convention_id, version=version, mechanism=self.mechanism,
            location=point.as_core_location(), delivery_window=self.delivery_window,
            incoterm=self.incoterm, bilateral_terms=self.bilateral_terms,
            nomination=self.nomination, documentation=self.documentation,
            title_transfer=self.title_transfer, risk_transfer=self.risk_transfer,
            substitution=self.substitution,
        )
        validate_delivery_convention(convention)
        return convention

"""Shared terms for a spot service purchase. No dispatch or fee accrual."""

from dataclasses import dataclass

from ....core.calendar.types import TimeInterval
from ....core.units import Q_
from ...base.types import InstrumentQuantity
from ...cashflows.charges.fees import ChargeCalculationRule, ChargeRateKind
from ..contracts import SpotContract
from ..contracts.commodity import references
from ..enums import SpotContractType
from ..exceptions import SpotValidationError
from ..references import InstrumentReference, LocationReference


@dataclass(frozen=True, slots=True, kw_only=True)
class ServiceTerms:
    """Fee rules use the contract quotation currency. Actual utilisation is external."""

    period: TimeInterval
    location: LocationReference
    reserved_capacity: InstrumentQuantity | None = None
    fee_rules: tuple[ChargeCalculationRule, ...] = ()
    performance_conditions: tuple[str, ...] = ()
    cancellation_rights: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.period, TimeInterval) or self.period.is_empty():
            raise SpotValidationError("A non-empty service period is required")
        if not isinstance(self.location, LocationReference):
            raise TypeError("Expected a service location")
        capacity = self.reserved_capacity
        if capacity is not None:
            if not isinstance(capacity, InstrumentQuantity) or capacity.quantity is None or capacity.quantity <= 0:
                raise SpotValidationError("Supply a positive reserved capacity with units")
            Q_(capacity.quantity, capacity.unit)
        rules = tuple(self.fee_rules)
        for rule in rules:
            if not isinstance(rule, ChargeCalculationRule):
                raise TypeError("Expected a Cashflows charge rule")
            if rule.rate_kind in (ChargeRateKind.PER_UNIT, ChargeRateKind.FIXED_PLUS_PER_UNIT):
                if not rule.basis_unit:
                    raise SpotValidationError("A utilisation fee requires an explicit billing unit")
                Q_(1, rule.basis_unit)
        object.__setattr__(self, "fee_rules", rules)
        for name in ("performance_conditions", "cancellation_rights"):
            object.__setattr__(self, name, references(getattr(self, name), name))

    @property
    def duration(self):
        return self.period.duration


@dataclass(frozen=True, slots=True, kw_only=True)
class ServiceSpot:
    """Link a service contract to the related purchase and an optional dedicated instrument."""

    contract: SpotContract
    terms: ServiceTerms
    commodity_contract: InstrumentReference | None = None
    service_reference: InstrumentReference | None = None

    def __post_init__(self):
        if not isinstance(self.contract, SpotContract) or self.contract.instrument.contract_type != SpotContractType.SERVICE:
            raise SpotValidationError("Expected a spot service contract")
        if not isinstance(self.terms, ServiceTerms):
            raise TypeError("Expected service terms")
        if self.terms.fee_rules and not self.instrument.pricing_terms.currency:
            raise SpotValidationError("Specify a quotation currency for service fees")
        for ref in (self.commodity_contract, self.service_reference):
            if ref is not None and not isinstance(ref, InstrumentReference):
                raise TypeError("Expected an instrument reference")

    @property
    def instrument(self):
        return self.contract.instrument

    @property
    def service_quantity(self) -> InstrumentQuantity:
        return self.instrument.get_quantity_definition()

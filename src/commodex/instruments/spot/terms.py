"""Spot terms use Base's immutable contractual sections and currency conventions."""

from dataclasses import dataclass
from enum import StrEnum

from ..base.terms import DeliveryTerms, PaymentTerms, PricingTerms, QuantityTerms, SettlementTerms
from ..base.types import InstrumentQuantity
from ..specifications.quotation.price_units import PriceUnit
from .enums import PriceType, QuantityBasis
from .exceptions import (
    InvalidPricingTermsError, InvalidQuantityTermsError, InvalidDeliveryTermsError, InvalidSettlementTermsError,
    SpotValidationError,
)

class SpotPricingMethod(StrEnum):
    FIXED = "fixed"
    FLOATING = "floating"
    INDEXED = "indexed"
    DIFFERENTIAL = "differential"
    AVERAGE = "average"
    MULTI_INDEX = "multi_index"
    COMPONENT = "component"
    TIERED = "tiered"
    FORMULA = "formula"
    AUCTION = "auction"
    COST_PLUS = "cost_plus"
    ELECTION = "election"


def quotation_expression(quotation_unit: str, currency: str) -> str:
    """Expand a denominator-only label before constructing dimensional payoff nodes."""
    quote = PriceUnit(quotation_unit, currency)
    if "/" in quote.quotation_unit:
        return quote.quotation_unit
    return str(quote.unit).replace(" ", "")


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotPricingTerms(PricingTerms):
    """Base-compatible terms. Provisional status and determination timing are independent."""

    def __post_init__(self):
        PricingTerms.__post_init__(self)
        if self.currency and self.quotation_unit:
            object.__setattr__(self, "quotation_unit", quotation_expression(self.quotation_unit, self.currency))
        if self.price_type == PriceType.FIXED:
            if self.fixed_price is None or any(value is not None for value in (
                self.benchmark_reference, self.formula_reference, self.differential, self.averaging_convention_id,
            )):
                raise InvalidPricingTermsError("Fixed pricing requires a single agreed price")
        elif self.price_type == PriceType.FORMULA:
            if not self.formula_reference or self.fixed_price is not None or self.benchmark_reference:
                raise InvalidPricingTermsError("Formula pricing requires one formula with explicit input bindings")
        elif self.price_type in (PriceType.FLOATING, PriceType.INDEXED, PriceType.INDEX_LINKED, PriceType.DIFFERENTIAL):
            if self.fixed_price is not None or self.formula_reference:
                raise InvalidPricingTermsError("Benchmark pricing conflicts with a fixed price or formula")
            if self.price_type != PriceType.FLOATING and not self.benchmark_reference:
                raise InvalidPricingTermsError("Missing benchmark reference")
        else:
            raise InvalidPricingTermsError("Supply a supported spot pricing method")

    @property
    def pricing_method(self) -> SpotPricingMethod:
        default = "indexed" if self.price_type == PriceType.INDEX_LINKED else self.price_type.value
        return SpotPricingMethod(self.parameters.get("pricing_method", default))

    @property
    def provisional_price(self):
        return self.parameters.get("provisional_unit_price")

    @property
    def quote_unit(self):
        if self.quotation_unit and self.currency:
            return PriceUnit(self.quotation_unit, self.currency)
        return None


SpotDeliveryTerms = DeliveryTerms
SpotSettlementTerms = SettlementTerms
SpotPaymentTerms = PaymentTerms


def quantity_definition(terms: QuantityTerms, commodity_id: str) -> InstrumentQuantity:
    definition = terms.quantity_definition
    if definition is not None:
        for field, value in (("commodity_id", commodity_id), ("quantity", terms.quantity), ("unit", terms.unit)):
            other = getattr(definition, field)
            if value is not None and other is not None and other != value:
                raise InvalidQuantityTermsError(f"Conflicting contractual {field}")
        return definition
    return InstrumentQuantity(
        quantity=terms.quantity, unit=terms.unit, basis=terms.basis, multiplier=terms.multiplier,
        lot_size=terms.lot_size, commodity_id=commodity_id,
    )


def validate_terms(quantity: QuantityTerms, pricing: PricingTerms, delivery: DeliveryTerms,
                   settlement: SettlementTerms) -> None:
    for value, expected in (
        (quantity, QuantityTerms), (pricing, PricingTerms), (delivery, DeliveryTerms), (settlement, SettlementTerms),
    ):
        if not isinstance(value, expected):
            raise SpotValidationError(f"Expected {expected.__name__}")
    if quantity.quantity is None and quantity.quantity_definition is None and (
        not quantity.basis or quantity.basis == QuantityBasis.FIXED
    ):
        raise InvalidQuantityTermsError("A fixed quantity requires an amount")
    if pricing.price_type is None:
        raise InvalidPricingTermsError("Specify a pricing method")
    if pricing.price_type == PriceType.FIXED and pricing.fixed_price is None:
        raise InvalidPricingTermsError("A fixed price is required")
    if pricing.price_type == PriceType.FORMULA and not pricing.formula_reference:
        raise InvalidPricingTermsError("A formula reference is required")
    if pricing.price_type in (PriceType.INDEXED, PriceType.INDEX_LINKED, PriceType.DIFFERENTIAL):
        if pricing.benchmark_reference is None:
            raise InvalidPricingTermsError("A benchmark reference is required")
    if delivery.delivery_mechanism and settlement.delivery_mechanism:
        if delivery.delivery_mechanism != settlement.delivery_mechanism:
            raise InvalidDeliveryTermsError("Delivery and settlement mechanisms conflict")
    if not (settlement.settlement_method or settlement.settlement_definition or settlement.convention_reference):
        raise InvalidSettlementTermsError("Specify the settlement mechanism")


__all__ = [
    "QuantityTerms", "SpotPricingTerms", "SpotPricingMethod", "SpotDeliveryTerms", "SpotSettlementTerms", "SpotPaymentTerms",
    "quantity_definition", "validate_terms",
]

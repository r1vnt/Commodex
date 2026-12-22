"""Forward terms compose Base term records without copying their numerical semantics."""

from dataclasses import dataclass, replace

from ..base.terms import (
    DeliveryTerms as ForwardDeliveryTerms, PricingTerms as ForwardPricingTerms,
    QuantityTerms as ForwardQuantityTerms, SettlementTerms as ForwardSettlementTerms,
)
from ..base.types import InstrumentQuantity, SettlementDefinition
from .enums import ForwardFlexibility, ForwardQuantityBasis, ForwardSettlementMethod, PriceType
from .exceptions import ForwardValidationError


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardFlexibilityTerms:
    mode: ForwardFlexibility
    rule_reference: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "mode", ForwardFlexibility(self.mode))
        if self.mode != ForwardFlexibility.FIRM and not (
            isinstance(self.rule_reference, str) and self.rule_reference.strip()
        ):
            raise ForwardValidationError("Flexible commitments require a contractual rule")
        if self.mode == ForwardFlexibility.FIRM and self.rule_reference is not None:
            raise ForwardValidationError("Firm commitments cannot carry an election rule")


def quantity_definition(terms, commodity_id):
    supplied = terms.quantity_definition
    if supplied is not None:
        for name in ("unit", "quantity", "basis", "multiplier", "lot_size"):
            value = getattr(terms, name)
            if value is not None and getattr(supplied, name) not in (None, value):
                raise ForwardValidationError(f"Conflicting quantity {name}")
        if supplied.commodity_id not in (None, commodity_id):
            raise ForwardValidationError("Quantity belongs to a different commodity")
    fields = {name: getattr(terms, name) for name in ("unit", "quantity", "basis", "multiplier", "lot_size")
              if getattr(terms, name) is not None}
    if "basis" not in fields and not (supplied and supplied.basis):
        fields["basis"] = {"variable": "variable", "formula_based": "variable", "profiled": "scheduled",
                           "rate_based": "scheduled"}.get(terms.quantity_type, "fixed")
    if "unit" not in fields and not supplied:
        raise ForwardValidationError("Supply a quantity unit")
    if supplied is None:
        return InstrumentQuantity(commodity_id=commodity_id, **fields)
    return replace(supplied, commodity_id=commodity_id, **fields)


def settlement_definition(terms):
    nested = terms.settlement_definition
    values = {}
    for key in ("settlement_method", "settlement_currency", "delivery_mechanism", "convention_reference"):
        explicit, embedded = getattr(terms, key), getattr(nested, key, None)
        if explicit is not None and embedded not in (None, explicit):
            raise ForwardValidationError(f"Conflicting {key}")
        values[key] = explicit or embedded
    return replace(nested, **values) if nested else SettlementDefinition(**values)


def validate_terms(instrument):
    q, p = instrument.quantity_terms, instrument.pricing_terms
    d, s = instrument.delivery_terms, instrument.settlement_terms
    for value, expected in ((q, ForwardQuantityTerms), (p, ForwardPricingTerms),
                            (d, ForwardDeliveryTerms), (s, ForwardSettlementTerms)):
        if not isinstance(value, expected):
            raise ForwardValidationError(f"Expected {expected.__name__}")
    quantity = quantity_definition(q, instrument.commodity.commodity_id)
    if quantity.basis not in tuple(ForwardQuantityBasis):
        raise ForwardValidationError("Unknown quantity basis")
    basis = ForwardQuantityBasis(quantity.basis)
    if not quantity.unit or (basis == ForwardQuantityBasis.FIXED and quantity.quantity is None):
        raise ForwardValidationError("Quantity requires a unit and fixed commitments require an amount")
    if not p.price_type or not p.currency or not p.quotation_unit:
        raise ForwardValidationError("Specify pricing method, currency and quotation unit")
    if p.price_type == PriceType.FIXED and p.fixed_price is None:
        raise ForwardValidationError("A fixed price is required")
    if p.price_type == PriceType.FIXED and (p.averaging_convention_id or p.formula_reference):
        raise ForwardValidationError("Fixed price conflicts with formula or averaging")
    if p.price_type in (PriceType.FLOATING, PriceType.INDEXED, PriceType.INDEX_LINKED, PriceType.DIFFERENTIAL):
        if p.benchmark_reference is None:
            raise ForwardValidationError("Supply the contractual benchmark")
    if p.price_type == PriceType.FORMULA and not p.formula_reference:
        raise ForwardValidationError("Supply the pricing formula reference")
    if s.settlement_method not in tuple(ForwardSettlementMethod):
        raise ForwardValidationError("Unknown forward settlement method")
    settlement = settlement_definition(s)
    if d.delivery_mechanism and settlement.delivery_mechanism and d.delivery_mechanism != settlement.delivery_mechanism:
        raise ForwardValidationError("Conflicting delivery mechanisms")
    if instrument.delivery_type == "single_date" and d.delivery_end and d.delivery_end != d.delivery_start:
        raise ForwardValidationError("Single-date commitment spans multiple dates")
    if instrument.effective_date and instrument.effective_date < instrument.trade_date:
        raise ForwardValidationError("Effective date precedes execution")
    start = instrument.effective_date or instrument.trade_date
    if any(day and day < start for day in (d.delivery_start, d.delivery_end, instrument.maturity_date)):
        raise ForwardValidationError("Forward period precedes the contract effective date")
    return quantity, settlement

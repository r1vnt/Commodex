"""Economic dimensions inferred from the declared terms and market rules."""

from dataclasses import dataclass

from .enums import (
    ClearingMethod, ForwardContractType, ForwardCurrencyBasis, ForwardDeliveryType, ForwardExecutionMethod,
    ForwardFlexibility, ForwardPricingMethod, ForwardQuantityBasis, ForwardSettlementMethod, PriceDetermination,
)


@dataclass(frozen=True, slots=True)
class ForwardClassification:
    structure: ForwardContractType
    settlement: ForwardSettlementMethod
    pricing: ForwardPricingMethod
    price_determination: PriceDetermination
    quantity: ForwardQuantityBasis
    delivery: ForwardDeliveryType | None
    execution: ForwardExecutionMethod | None
    clearing: ClearingMethod | None
    flexibility: ForwardFlexibility
    currency: ForwardCurrencyBasis


def classify_forward(instrument):
    p, d, s = instrument.pricing_terms, instrument.delivery_terms, instrument.get_terms().settlement_definition
    if p.provisional_pricing:
        determination = PriceDetermination.PROVISIONAL
    elif p.averaging_convention_id or p.parameters.get("pricing_method") == "average":
        determination = PriceDetermination.AVERAGE
    elif p.price_type == ForwardPricingMethod.FIXED:
        determination = PriceDetermination.AT_EXECUTION
    else:
        determination = PriceDetermination.FUTURE_FIXING
    delivery = instrument.delivery_type
    if delivery is None and d.delivery_start:
        delivery = (ForwardDeliveryType.INTERVAL if d.delivery_end and d.delivery_end != d.delivery_start
                    else ForwardDeliveryType.SINGLE_DATE)
    currencies = {c for c in (p.currency, s.settlement_currency, *(leg.currency for leg in instrument.legs)) if c}
    currency = ForwardCurrencyBasis.SINGLE_CURRENCY
    if len(currencies) > 1:
        currency = (ForwardCurrencyBasis.FOREIGN_CURRENCY if len(currencies) == 2 and not instrument.legs
                    else ForwardCurrencyBasis.MULTI_CURRENCY)
    method = p.parameters.get("pricing_method")
    pricing = ForwardPricingMethod(method) if method in ("indexed", "differential") else p.price_type
    return ForwardClassification(
        instrument.contract_type, ForwardSettlementMethod(s.settlement_method), pricing, determination,
        ForwardQuantityBasis(instrument.get_quantity_definition().basis or "fixed"), delivery,
        instrument.conventions.execution, instrument.conventions.clearing,
        instrument.flexibility_terms.mode if instrument.flexibility_terms else ForwardFlexibility.FIRM, currency,
    )

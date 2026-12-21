"""Provisional consideration remains outstanding until separately reconciled."""

from ...cashflows.physical.provisional import ProvisionalPaymentSpec, build_provisional_payment
from ..exceptions import SpotValidationError
from .monetary import SpotPayment, payment_fields, resolve_consideration


def build_provisional_spot_payment(contract, *, cashflow_id, obligation_id, payment_date=None,
                                   provisional_percentage=1, outstanding_inputs=("FINAL_PRICE_OR_ASSAY",), **inputs):
    pricing = resolve_consideration(contract, provisional=True, **inputs)
    return _provisional_from_price(contract, pricing, cashflow_id, obligation_id, payment_date,
                                   provisional_percentage, outstanding_inputs)


def _provisional_from_price(contract, pricing, cashflow_id, obligation_id, payment_date,
                            provisional_percentage, outstanding_inputs=("FINAL_PRICE_OR_ASSAY",)):
    terms = contract.instrument.payment_terms
    if terms and terms.provisional_payment_permitted is False:
        raise SpotValidationError("Provisional payment prohibited by contract")
    # Bill one resolved lot, since the price engine already converted physical units and currency.
    flow = build_provisional_payment(ProvisionalPaymentSpec(
        **payment_fields(contract, pricing, cashflow_id, obligation_id, payment_date),
        buyer=contract.parties.buyer, seller=contract.parties.seller,
        provisional_price=pricing.settlement_amount.amount, provisional_quantity=1,
        provisional_percentage=provisional_percentage, outstanding_finalisation_inputs=outstanding_inputs,
    ))
    return SpotPayment(contract=contract, pricing=pricing, cashflow=flow)

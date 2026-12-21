"""Incremental final consideration. Preserve the original provisional obligation."""

from ...cashflows.physical.true_up import TrueUpSpec, build_true_up_cashflow
from ..exceptions import SpotValidationError
from ..results.pricing_result import PriceStatus
from .monetary import SpotPayment, resolve_consideration


def finalise_spot_payment(provisional: SpotPayment, *, cashflow_id, obligation_id, payment_date,
                          provisional_amount_actually_paid=0, **inputs):
    final = resolve_consideration(provisional.contract, provisional=False, **inputs)
    return _adjustment_from_price(provisional, final, cashflow_id, obligation_id, payment_date,
                                  provisional_amount_actually_paid)


def _adjustment_from_price(provisional, final, cashflow_id, obligation_id, payment_date, paid):
    prior = provisional.cashflow
    if provisional.pricing.status != PriceStatus.PROVISIONAL:
        raise SpotValidationError("Finalisation requires provisional consideration")
    if cashflow_id == prior.cashflow_id or obligation_id == prior.obligation_id:
        raise SpotValidationError("Use distinct adjustment identifiers")
    contract = provisional.contract
    amount = final.settlement_amount
    if amount.currency != prior.currency:
        raise SpotValidationError("True-up requires a common settlement currency")
    # Cashflows measures both amounts from the original payer's perspective.
    signed = amount.amount if prior.payer == contract.parties.buyer else -amount.amount
    result = build_true_up_cashflow(TrueUpSpec(
        cashflow_id=cashflow_id, obligation_id=obligation_id, provisional_cashflow=prior,
        final_consideration=signed, payment_date=payment_date,
        provisional_amount_actually_paid=paid,
    ), perspective_party=contract.parties.buyer)
    return SpotPayment(contract=contract, pricing=final, cashflow=result.adjustment_cashflow), result

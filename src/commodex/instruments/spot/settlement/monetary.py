"""Resolve dimensional consideration before creating a single monetary obligation."""

from dataclasses import dataclass

from ...cashflows.base import CashFlow
from ...cashflows.contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ...cashflows.enums import CashFlowType, EconomicPurpose
from ...cashflows.metadata import CashFlowMetadata
from ...cashflows.settlement import SettlementObligation
from ..contracts import SpotContract
from ..exceptions import MissingSpotInputError, SpotValidationError
from ..results.pricing_result import SpotPricingResult


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotPayment:
    contract: SpotContract
    pricing: SpotPricingResult
    cashflow: CashFlow

    @property
    def obligation(self):
        return SettlementObligation.from_cashflow(self.cashflow)


def resolve_consideration(contract, *, payable_quantity=None, provisional=False, **inputs):
    instrument = contract.instrument
    terms = instrument.payment_terms
    if payable_quantity is None:
        if instrument.quantity_terms.basis != "fixed" or "quantity_unit" in inputs:
            raise MissingSpotInputError("Supply an explicit payable quantity")
        payable_quantity = contract.quantity
    if terms and terms.payment_currency:
        inputs.setdefault("settlement_currency", terms.payment_currency)
        if inputs["settlement_currency"] != terms.payment_currency:
            raise SpotValidationError("Conflicting payment currency")
    result = instrument.resolve_price(payable_quantity=payable_quantity, provisional=provisional, **inputs)
    if not result.is_resolved or result.settlement_amount is None:
        raise MissingSpotInputError(f"Unresolved consideration: {result.outstanding or ('payable_quantity',)}")
    return result


def payment_fields(contract, pricing, cashflow_id, obligation_id, payment_date):
    instrument = contract.instrument
    return dict(
        cashflow_id=cashflow_id, obligation_id=obligation_id, instrument_id=instrument.instrument_id,
        currency=pricing.settlement_amount.currency, payment_date=payment_date or instrument.dates.payment_due_date,
        metadata=CashFlowMetadata(commodity_id=instrument.commodity.commodity_id,
                                  attributes={"contract_id": instrument.contract_id, "contract_version": contract.version,
                                              "payable_record_id": pricing.payable_record_id}),
    )


def build_spot_payment(contract, *, cashflow_id, obligation_id, payment_date=None, **inputs):
    """The resolved total already incorporates quotation scaling, payable units and any FX."""
    pricing = resolve_consideration(contract, provisional=False, **inputs)
    return _payment_from_price(contract, pricing, cashflow_id, obligation_id, payment_date)


def _payment_from_price(contract, pricing, cashflow_id, obligation_id, payment_date):
    flow = build_fixed_cashflow(FixedCashFlowSpec(
        **payment_fields(contract, pricing, cashflow_id, obligation_id, payment_date),
        payer=contract.parties.buyer, receiver=contract.parties.seller,
        fixed_amount=pricing.settlement_amount.amount, cashflow_type=CashFlowType.COMMODITY_PAYMENT,
        economic_purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
    ))
    return SpotPayment(contract=contract, pricing=pricing, cashflow=flow)

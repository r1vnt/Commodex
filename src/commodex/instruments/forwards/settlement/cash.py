"""Map one signed amount to a linked payment obligation and cashflow."""

from __future__ import annotations

from dataclasses import replace

from ...base.enums import ObligationType
from ...base.types import InstrumentObligation
from ...cashflows.contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ...cashflows.enums import CashFlowType, EconomicPurpose
from ...cashflows.metadata import CashFlowMetadata
from ..exceptions import ForwardValidationError

__all__ = ["cash_transfer", "payment_transfer", "signed_transfer"]


def cash_transfer(*, cashflow_id, obligation_id, instrument_id, amount, perspective, counterparty, payment_date,
                  cashflow_type=CashFlowType.FORWARD_SETTLEMENT,
                  purpose=EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
                  convention=None, metadata=None, determination_date=None, attributes=None):
    """``amount`` is signed from ``perspective``: positive is received, negative paid.

    Cashflows reverses the parties for a negative amount, so the transferred
    magnitude is never negative. A zero amount transfers nothing: callers skip it.
    """
    if amount.amount == 0:
        raise ForwardValidationError("A zero amount needs no transfer")
    meta = metadata or CashFlowMetadata()
    if attributes:
        meta = replace(meta, attributes={**meta.attributes, **{k: str(v) for k, v in attributes.items()}})
    spec = FixedCashFlowSpec(
        cashflow_id=cashflow_id, obligation_id=obligation_id, instrument_id=instrument_id,
        payment_date=payment_date, fixed_amount=amount.amount, currency=amount.currency,
        payer=counterparty, receiver=perspective, cashflow_type=cashflow_type, economic_purpose=purpose,
        determination_date=determination_date, metadata=meta,
    )
    flow = build_fixed_cashflow(spec, perspective_party=perspective)
    obligation = InstrumentObligation(
        obligation_id=obligation_id, obligation_type=ObligationType.CASH,
        payer_reference=flow.payer, receiver_reference=flow.receiver,
        currency=flow.currency, amount=flow.amount.value, due_date=payment_date,
        convention_reference=convention,
    )
    return obligation, flow


def payment_transfer(result, parties, prefix, payment_date):
    contract = result.contract
    instrument = contract.instrument
    return signed_transfer(result.balance, parties, prefix, payment_date, contract.direction,
                           contract.financial, instrument.instrument_id,
                           instrument.get_settlement_definition().convention_reference)


def signed_transfer(balance, parties, prefix, payment_date, direction, financial, instrument_id, convention):
    perspective, counterparty = parties.parties(direction)
    return cash_transfer(
        cashflow_id=f"{prefix}:cashflow", obligation_id=f"{prefix}:payment", instrument_id=instrument_id,
        amount=balance, perspective=perspective, counterparty=counterparty, payment_date=payment_date,
        cashflow_type=CashFlowType.FORWARD_SETTLEMENT if financial else CashFlowType.DELIVERY_PAYMENT,
        purpose=(EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT if financial
                 else EconomicPurpose.PURCHASE_CONSIDERATION),
        convention=convention,
    )

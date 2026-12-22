"""Provisional settlement and its later final adjustment.

A provisional amount is an estimate paid before the final price or quantity
is known. It stays marked provisional, carries the inputs still outstanding,
and is never presented as the final settlement. Finalisation pays only the
difference ``C_final - C_provisional`` as a separate true-up, and keeps the
provisional payment as it was.
"""

from __future__ import annotations

from dataclasses import dataclass

from ...cashflows.money import Money
from ...cashflows.physical.provisional import (
    ProvisionalPaymentSpec,
    build_provisional_payment,
)
from ...cashflows.physical.true_up import (
    TrueUpResult,
    TrueUpSpec,
    build_true_up_cashflow,
)
from ..exceptions import ForwardValidationError
from .final import calculation_amount
from .records import ForwardSettlement, SettlementKind, SettlementStatus, holder_parties

__all__ = ["FinalisedSettlement", "finalise_settlement", "provisional_settlement"]


def _buyer_pays(contract, amount):
    """Holder-signed amount -> amount the buyer pays the seller (negative when the seller pays)."""
    return -amount.amount if contract.direction.sign > 0 else amount.amount


def provisional_settlement(contract, context, *, settlement_id: str, buyer, seller, payment_date,
                           percentage=1, outstanding_inputs=("final_price",), **inputs) -> ForwardSettlement:
    """Pay ``percentage`` of the provisionally priced amount; missing provisional inputs leave it unresolved."""
    perspective, counterparty = holder_parties(contract.direction, buyer, seller)
    determination = contract.resolve(context, provisional=True, **inputs)
    base = {"settlement_id": settlement_id, "kind": SettlementKind.PROVISIONAL,
                "instrument_id": contract.instrument.instrument_id, "perspective": perspective,
                "counterparty": counterparty, "payment_date": payment_date, "determination": determination}
    amount = calculation_amount(determination) if not determination.outstanding else None
    if amount is None:
        return ForwardSettlement(**base, status=SettlementStatus.UNRESOLVED,
                                 outstanding=determination.outstanding or ("provisional_price",))
    flow = build_provisional_payment(ProvisionalPaymentSpec(
        cashflow_id=f"{settlement_id}:cashflow", obligation_id=f"{settlement_id}:payment",
        instrument_id=contract.instrument.instrument_id, currency=amount.currency, buyer=buyer, seller=seller,
        payment_date=payment_date, provisional_price=_buyer_pays(contract, amount), provisional_quantity=1,
        provisional_percentage=percentage, outstanding_finalisation_inputs=tuple(outstanding_inputs),
    ), perspective_party=perspective)
    paid = flow.amount.value if flow.payer == buyer else -flow.amount.value
    due = type(amount)(amount=-paid if contract.direction.sign > 0 else paid, currency=amount.currency)
    return ForwardSettlement(**base, status=SettlementStatus.PROVISIONAL, amount=due, original=amount,
                             outstanding=tuple(outstanding_inputs), cashflows=(flow,))


@dataclass(frozen=True, slots=True)
class FinalisedSettlement:
    """The final amount, the true-up actually due and the provisional record it adjusts.

    Only ``provisional`` and ``adjustment`` are settlement records; together they
    add up to ``final_amount``. Record those two in a :class:`SettlementHistory`.
    """

    provisional: ForwardSettlement
    final_amount: Money
    adjustment: ForwardSettlement
    true_up: TrueUpResult | None = None


def finalise_settlement(provisional: ForwardSettlement, contract, context, *, adjustment_id: str, payment_date,
                        provisional_paid=0, **inputs) -> FinalisedSettlement | ForwardSettlement:
    """Resolve the final amount and pay the difference; returns an unresolved record if inputs are missing."""
    if provisional.kind is not SettlementKind.PROVISIONAL or provisional.status is not SettlementStatus.PROVISIONAL:
        raise ForwardValidationError("Finalisation needs a provisional settlement")
    if provisional.instrument_id != contract.instrument.instrument_id:
        raise ForwardValidationError("The provisional settlement belongs to another forward")
    if adjustment_id == provisional.settlement_id:
        raise ForwardValidationError("Use a distinct adjustment id")
    determination = contract.resolve(context, provisional=False, **inputs)
    base = {"instrument_id": provisional.instrument_id, "perspective": provisional.perspective,
                "counterparty": provisional.counterparty, "payment_date": payment_date,
                "supersedes": provisional.settlement_id, "determination": determination}
    amount = calculation_amount(determination) if not determination.outstanding else None
    if amount is None:
        return ForwardSettlement(**base, settlement_id=adjustment_id, kind=SettlementKind.FINAL_ADJUSTMENT,
                                 status=SettlementStatus.UNRESOLVED, outstanding=determination.outstanding)
    if amount.currency != provisional.amount.currency:
        raise ForwardValidationError("The final amount must be in the provisional currency")
    difference = amount - provisional.amount
    prior, = provisional.cashflows
    result = build_true_up_cashflow(TrueUpSpec(
        cashflow_id=f"{adjustment_id}:cashflow", obligation_id=f"{adjustment_id}:payment", provisional_cashflow=prior,
        final_consideration=_buyer_pays(contract, amount) * (1 if prior.payer == _buyer(provisional, contract) else -1),
        payment_date=payment_date, provisional_amount_actually_paid=provisional_paid,
    ), perspective_party=provisional.perspective)
    flows = (result.adjustment_cashflow,) if difference.amount != 0 else ()
    adjustment = ForwardSettlement(**base, settlement_id=adjustment_id, kind=SettlementKind.FINAL_ADJUSTMENT,
                                   status=SettlementStatus.FINAL, amount=difference, cashflows=flows)
    return FinalisedSettlement(provisional, amount, adjustment, result)


def _buyer(settlement, contract):
    return settlement.perspective if contract.direction.sign > 0 else settlement.counterparty

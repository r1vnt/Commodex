"""Generate Base obligations (and the matching cash transfers) from a resolved determination.

Reuses the settlement builders, so a resolved forward produces exactly the
obligations single-step settlement would: a physical forward exchanges the
commodity for its consideration, a financial one transfers only the price
difference, and a known zero needs no payment.
"""

from __future__ import annotations

from ...spot.contracts import BilateralTerms
from ..results.diagnostics import Diagnostic, Severity
from ..settlement.cash import payment_transfer
from ..settlement.physical import delivery_obligation


def obligation_prefix(contract, leg_id: str | None) -> str:
    """``{contract or instrument id}:{version}``, plus the leg id when it adds information.

    Structure legs are usually named after their instrument; repeating that
    name (``F:2:F:delivery``) says nothing, so the leg id is added only when it
    differs from the identifier already in the prefix.
    """
    instrument = contract.instrument
    identifier = str(instrument.contract_id or instrument.instrument_id)
    prefix = f"{identifier}:{instrument.version}"
    return f"{prefix}:{leg_id}" if leg_id and leg_id not in (identifier, str(instrument.instrument_id)) else prefix


def generate_transfers(state) -> tuple[tuple, tuple, tuple[Diagnostic, ...]]:
    """``(obligations, cashflows, diagnostics)`` for one forward or leg."""
    contract, determination, inputs = state.contract, state.determination, state.inputs
    if determination is None or not determination.active:
        return (), (), ()
    if inputs.buyer is None or inputs.seller is None:
        return (), (), (Diagnostic(code="parties_missing", component="obligations", severity=Severity.WARNING,
                                   leg_id=state.leg_id,
                                   message="Supply the buyer and seller to generate obligations and cashflows"),)
    parties = BilateralTerms(buyer=inputs.buyer, seller=inputs.seller)
    prefix = obligation_prefix(contract, state.leg_id)
    obligations, cashflows, diagnostics = [], [], []
    if not contract.financial and determination.delivery_quantity:
        obligations.append(delivery_obligation(determination, parties, prefix))
    balance = determination.balance
    if balance is not None and balance.amount != 0:
        payment_date = state.settlement.payment_date
        if payment_date is None:
            diagnostics.append(Diagnostic(code="payment_date_missing", component="obligations",
                                          severity=Severity.WARNING, leg_id=state.leg_id,
                                          message="The payment is determined but has no single payment date"))
        else:
            obligation, flow = payment_transfer(determination, parties, prefix, payment_date)
            obligations.append(obligation)
            cashflows.append(flow)
    return tuple(obligations), tuple(cashflows), tuple(diagnostics)


__all__ = ["generate_transfers", "obligation_prefix"]

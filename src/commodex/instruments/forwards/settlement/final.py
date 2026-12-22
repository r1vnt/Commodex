"""Single-maturity and final-fixing settlement, including average-price and early-termination amounts.

``settle_forward`` projects one determination onto Base obligations and
cashflows. ``final_settlement`` returns a :class:`ForwardSettlement` record
that also keeps the calculated amount, any currency conversion and the
amounts already recognised (interim settlements, advances).
"""

from __future__ import annotations

from datetime import date

from ...cashflows.enums import CashFlowType, EconomicPurpose
from ...cashflows.money import Money
from ...spot.contracts import BilateralTerms
from ..base import ResolvedForward
from ..context import ForwardContext
from ..exceptions import ForwardValidationError
from ..references import PartyReference
from .cash import cash_transfer, payment_transfer
from .multi_currency import (
    ConversionMethod,
    ConversionRecord,
    CurrencyConversionTerms,
    convert_amount,
)
from .physical import delivery_obligation
from .records import ForwardSettlement, SettlementKind, SettlementStatus, holder_parties

__all__ = ["calculation_amount", "final_settlement", "settle_forward"]


def settle_forward(contract, context: ForwardContext, *, buyer: PartyReference, seller: PartyReference,
                   payment_date: date | None = None, **inputs) -> ResolvedForward:
    """Project a single determination onto Base obligations and Cashflows.

    A physical purchase exchanges commodity for its consideration. Financial
    settlement transfers only the price difference. A known zero needs no payment.
    """
    _require_cutoff(context)
    payment_date = _payment_date(contract, payment_date)
    parties = BilateralTerms(buyer=buyer, seller=seller)
    result = contract.resolve(context, **inputs)
    instrument = contract.instrument
    prefix = f"{instrument.contract_id or instrument.instrument_id}:{instrument.version}"
    obligations = []
    cashflows = ()
    if result.active:
        if not contract.financial and result.delivery_quantity:
            obligations.append(delivery_obligation(result, parties, prefix))
        if result.balance is not None and result.balance.amount != 0:
            obligation, flow = payment_transfer(result, parties, prefix, payment_date)
            obligations.append(obligation)
            cashflows = (flow,)
    return ResolvedForward(
        instrument=instrument, as_of=context.as_of.value,
        settlement_price=result.reference.unit_price if result.reference else None,
        obligations=tuple(obligations), cashflows=cashflows, unresolved_requirements=result.outstanding,
    )


def calculation_amount(determination) -> Money | None:
    """The signed amount before any settlement-currency conversion.

    When the contract's own FX step is the only thing missing, the amount is
    rebuilt from the resolved prices, so a separately agreed conversion can apply.
    """
    if determination.outstanding:
        if not all(item.startswith("fx:") for item in determination.outstanding):
            return None
        contract = determination.contract
        price, reference = determination.price, determination.reference
        if price is None or (contract.financial and reference is None):
            return None
        amount = reference.consideration - price.consideration if contract.financial else -price.consideration
        return amount if contract.direction.sign > 0 else -amount
    return determination.consideration


def final_settlement(contract, context: ForwardContext, *, settlement_id: str, buyer: PartyReference,
                     seller: PartyReference, payment_date: date | None = None,
                     kind: SettlementKind = SettlementKind.FINAL, conversion: CurrencyConversionTerms | None = None,
                     fx_fixing=None, recognised: Money | None = None, period_id: str | None = None,
                     **inputs) -> ForwardSettlement:
    """Settle one determination; ``recognised`` is what was already settled, in the settlement currency.

    ``kind`` may be ``FINAL``, ``PERIODIC`` or ``EARLY_TERMINATION`` (an amount
    determined on an agreed earlier date). Missing inputs give an unresolved record.
    """
    kind = SettlementKind(kind)
    if kind not in (SettlementKind.FINAL, SettlementKind.PERIODIC, SettlementKind.EARLY_TERMINATION):
        raise ForwardValidationError(f"{kind.value} settlements have their own builders")
    _require_cutoff(context)
    payment_date = _payment_date(contract, payment_date)
    perspective, counterparty = holder_parties(contract.direction, buyer, seller)
    instrument = contract.instrument
    base = {"settlement_id": settlement_id, "kind": kind, "instrument_id": instrument.instrument_id,
                "perspective": perspective, "counterparty": counterparty, "payment_date": payment_date, "period_id": period_id}
    if conversion is None:
        determination = contract.resolve(context, fx_fixing=fx_fixing, **inputs)
    else:
        determination = contract.resolve(context, **inputs)
    base["determination"] = determination
    if determination.active is False:
        return ForwardSettlement(**base, status=SettlementStatus.FINAL,
                                 amount=Money(amount=0, currency=contract.currency))
    original = calculation_amount(determination)
    if original is None:
        return ForwardSettlement(**base, status=SettlementStatus.UNRESOLVED, outstanding=determination.outstanding)
    amount, record = original, None
    if conversion is not None:
        result = convert_amount(original, conversion, fixing=fx_fixing, anchor=payment_date,
                                as_of=context.as_of.value)
        if not result.is_resolved:
            return ForwardSettlement(**base, status=SettlementStatus.UNRESOLVED, original=None,
                                     outstanding=result.outstanding)
        record, amount = result.record, result.record.converted
    elif fx_fixing is not None and original.currency != contract.instrument.pricing_terms.currency:
        # The contract converted inside resolve(); recover the pre-conversion amount and keep both.
        before = calculation_amount(contract.resolve(context, **inputs))
        if before is not None and before.currency != original.currency:
            record = ConversionRecord(before, original, before.amount * fx_fixing.rate, fx_fixing.rate,
                                      fx_fixing.base, fx_fixing.quote, "multiply", ConversionMethod.FLOATING,
                                      fx_fixing.timestamp.date(), fx_fixing.source, fx_fixing)
            original = before
    if recognised is not None:
        if recognised.currency != amount.currency:
            raise ForwardValidationError("Recognised amounts must be in the settlement currency")
        amount = amount - recognised
    obligations, flows = [], []
    if not contract.financial and determination.delivery_quantity:
        prefix = f"{settlement_id}"
        obligations.append(delivery_obligation(determination, BilateralTerms(buyer=buyer, seller=seller), prefix))
    if amount.amount != 0:
        obligation, flow = cash_transfer(
            cashflow_id=f"{settlement_id}:cashflow", obligation_id=f"{settlement_id}:payment",
            instrument_id=instrument.instrument_id, amount=amount, perspective=perspective,
            counterparty=counterparty, payment_date=payment_date,
            cashflow_type=_cashflow_type(contract, kind), purpose=_purpose(contract),
            convention=instrument.get_settlement_definition().convention_reference,
            attributes={"settlement_kind": kind.value, **({"fx_convention": record.convention} if record else {})},
        )
        obligations.append(obligation)
        flows.append(flow)
    return ForwardSettlement(**base, status=SettlementStatus.FINAL, amount=amount, original=original,
                             conversion=record, cashflows=tuple(flows), obligations=tuple(obligations))


def _cashflow_type(contract, kind):
    if kind is SettlementKind.EARLY_TERMINATION:
        return CashFlowType.EARLY_TERMINATION
    if not contract.financial:
        return CashFlowType.DELIVERY_PAYMENT
    return CashFlowType.PERIODIC_SETTLEMENT if kind is SettlementKind.PERIODIC else CashFlowType.FORWARD_SETTLEMENT


def _purpose(contract):
    return EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT if contract.financial else EconomicPurpose.PURCHASE_CONSIDERATION


def _require_cutoff(context):
    if not isinstance(context, ForwardContext) or context.as_of is None:
        raise ForwardValidationError("Settlement requires an explicit knowledge cutoff")


def _payment_date(contract, payment_date):
    dates = contract.instrument.periods.payment_dates
    if dates:
        if len(dates) != 1 or payment_date not in (None, dates[0]):
            raise ForwardValidationError("Single settlement requires one matching contractual payment date")
        payment_date = dates[0]
    if type(payment_date) is not date:
        raise ForwardValidationError("Supply the contractual payment date")
    return payment_date

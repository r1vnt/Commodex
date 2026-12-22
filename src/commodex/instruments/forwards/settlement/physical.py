"""Physical settlement: delivery obligations and the payments made against them.

Delivery moves from seller to buyer whatever the sign of the price. Each
delivered lot gets its own delivery obligation and its own payment, with the
payment's due date worked out from the contract's payment terms. Any agreed
advance is a separate payment and is credited against later lot payments,
oldest first, so it is never counted twice.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...base.enums import ObligationType
from ...base.types import InstrumentObligation, InstrumentQuantity
from ...cashflows.enums import CashFlowType, EconomicPurpose
from ...cashflows.invoicing import (
    InvoiceFinality,
    InvoiceType,
    generate_invoice_from_cashflows,
)
from ...cashflows.money import Money, _exact_decimal
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from .records import ForwardSettlement, SettlementKind, SettlementStatus, holder_parties

__all__ = ["DeliveredLot", "PhysicalSettlement", "delivery_obligation", "invoice_payments", "physical_settlement"]


def delivery_obligation(result, parties, prefix, *, quantity=None, due=None, suffix="delivery"):
    instrument = result.contract.instrument
    settlement = instrument.get_settlement_definition()
    terms = instrument.delivery_terms
    due = due or result.delivery_date
    if due is None and terms.delivery_start and terms.delivery_end in (None, terms.delivery_start):
        due = terms.delivery_start
    kind = ObligationType.ENTITLEMENT if settlement.settlement_method == "registry" else ObligationType.PHYSICAL
    return InstrumentObligation(
        obligation_id=f"{prefix}:{suffix}", obligation_type=kind,
        payer_reference=parties.seller, receiver_reference=parties.buyer,
        quantity=InstrumentQuantity(quantity=abs(quantity if quantity is not None else result.delivery_quantity),
                                    unit=instrument.get_quantity_definition().unit,
                                    commodity_id=instrument.commodity.commodity_id),
        due_date=due, convention_reference=settlement.convention_reference,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveredLot:
    """One delivery as measured, with the dates its payment triggers happened."""

    delivery_id: str
    quantity: Decimal
    triggers: object = None

    def __post_init__(self):
        from .payment_terms import PaymentTriggers

        object.__setattr__(self, "delivery_id", _text(self.delivery_id, "delivery_id"))
        object.__setattr__(self, "quantity", _exact_decimal(self.quantity, "quantity"))
        if self.quantity <= 0:
            raise ForwardValidationError("A delivered lot has a positive quantity")
        triggers = PaymentTriggers() if self.triggers is None else self.triggers
        if not isinstance(triggers, PaymentTriggers):
            raise ForwardValidationError("Supply payment triggers")
        object.__setattr__(self, "triggers", triggers)


@dataclass(frozen=True, slots=True)
class PhysicalSettlement:
    deliveries: tuple[InstrumentObligation, ...]
    payments: tuple[ForwardSettlement, ...]
    advance: ForwardSettlement | None = None
    contracted_quantity: Decimal | None = None

    @property
    def delivered_quantity(self) -> Decimal:
        return sum((o.quantity.quantity for o in self.deliveries), Decimal(0))

    @property
    def quantity_variance(self) -> Decimal | None:
        """Delivered minus contracted: the final quantity adjustment the lot payments already reflect."""
        if self.contracted_quantity is None:
            return None
        return self.delivered_quantity - self.contracted_quantity

    @property
    def cashflows(self):
        items = ((self.advance,) if self.advance else ()) + self.payments
        return tuple(flow for item in items for flow in item.cashflows)

    @property
    def outstanding(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(f"{p.settlement_id}:{item}" for p in self.payments for item in p.outstanding))


def physical_settlement(contract, context, *, settlement_id: str, buyer, seller, lots, terms, rounding=None,
                        **inputs) -> PhysicalSettlement:
    """Settle delivered lots against the fixed or floating contract price.

    The consideration is resolved once for the contract quantity, then each
    lot pays its share ``consideration x lot / contracted``, so quotation
    scaling and any FX are applied exactly once. ``rounding`` (a
    :class:`~.multi_currency.CurrencyRounding`) rounds each lot payment.
    """
    from ...spot.contracts import BilateralTerms
    from .cash import cash_transfer
    from .payment_terms import ForwardPaymentTerms

    if contract.financial:
        raise ForwardValidationError("Physical settlement needs a deliverable forward")
    if not isinstance(terms, ForwardPaymentTerms):
        raise ForwardValidationError("Supply the forward payment terms")
    lots = tuple(lots)
    if not lots or not all(isinstance(lot, DeliveredLot) for lot in lots):
        raise ForwardValidationError("Supply at least one delivered lot")
    if len({lot.delivery_id for lot in lots}) != len(lots):
        raise ForwardValidationError("Duplicate delivery id")
    perspective, counterparty = holder_parties(contract.direction, buyer, seller)
    parties = BilateralTerms(buyer=buyer, seller=seller)
    instrument = contract.instrument
    determination = contract.resolve(context, **inputs)
    contracted = abs(determination.delivery_quantity) if determination.delivery_quantity is not None else None
    deliveries = tuple(
        delivery_obligation(determination, parties, f"{settlement_id}:{lot.delivery_id}", quantity=lot.quantity,
                            due=lot.triggers.delivered_on)
        for lot in lots
    ) if contracted is not None else ()
    base = {"instrument_id": instrument.instrument_id, "perspective": perspective, "counterparty": counterparty}
    advance, credit = None, None
    if contract.advance is not None:
        paid = contract.advance.amount
        credit = -paid if contract.direction.sign > 0 else paid
        obligation, flow = cash_transfer(
            cashflow_id=f"{settlement_id}:advance:cashflow", obligation_id=f"{settlement_id}:advance:payment",
            instrument_id=instrument.instrument_id, amount=credit, perspective=perspective,
            counterparty=counterparty, payment_date=contract.advance.due_date, cashflow_type=CashFlowType.PREPAYMENT,
            purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
        )
        advance = ForwardSettlement(**base, settlement_id=f"{settlement_id}:advance", kind=SettlementKind.ADVANCE,
                                    status=SettlementStatus.FINAL, amount=credit,
                                    payment_date=contract.advance.due_date, cashflows=(flow,),
                                    obligations=(obligation,))
    payments = []
    total = determination.consideration
    for lot in lots:
        lot_id = f"{settlement_id}:{lot.delivery_id}"
        record = dict(base, settlement_id=lot_id, kind=SettlementKind.DELIVERY_PAYMENT, period_id=lot.delivery_id,
                      determination=determination)
        if total is None or not contracted:
            payments.append(ForwardSettlement(**record, status=SettlementStatus.UNRESOLVED,
                                              outstanding=determination.outstanding or ("quantity",)))
            continue
        share = Money(amount=total.amount * lot.quantity / contracted, currency=total.currency)
        if rounding is not None:
            share = rounding.apply(share)
        applied = Money(amount=0, currency=share.currency)
        if credit is not None and credit.amount != 0 and credit.amount * share.amount > 0:
            if credit.currency != share.currency:
                raise ForwardValidationError("The advance and the consideration must share a currency")
            size = min(abs(credit.amount), abs(share.amount))
            applied = Money(amount=size if share.amount > 0 else -size, currency=share.currency)
            credit = credit - applied
        due = share - applied
        date_due = terms.due_date(lot.triggers)
        flows, obligations = (), ()
        if due.amount != 0:
            obligation, flow = cash_transfer(
                cashflow_id=f"{lot_id}:cashflow", obligation_id=f"{lot_id}:payment",
                instrument_id=instrument.instrument_id, amount=due, perspective=perspective,
                counterparty=counterparty, payment_date=date_due, cashflow_type=CashFlowType.DELIVERY_PAYMENT,
                purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
                attributes={"delivery_id": lot.delivery_id, "delivered_quantity": lot.quantity,
                            "payment_condition": terms.condition.value, "advance_applied": applied.amount},
            )
            flows, obligations = (flow,), (obligation,)
        payments.append(ForwardSettlement(**record, status=SettlementStatus.FINAL, amount=due, original=share,
                                          payment_date=date_due, outstanding=terms.waiting_for(lot.triggers),
                                          cashflows=flows, obligations=obligations))
    return PhysicalSettlement(deliveries, tuple(payments), advance, contracted)


def invoice_payments(payments, *, invoice_id, invoice_date, buyer, seller, provisional=False, **options):
    """One invoice over existing payment cashflows; returns the invoice and the linked cashflows."""
    flows = tuple(flow for p in payments for flow in p.cashflows)
    if not flows:
        raise ForwardValidationError("Nothing to invoice")
    return generate_invoice_from_cashflows(
        flows, invoice_id=invoice_id, seller=seller, buyer=buyer, invoice_date=invoice_date,
        invoice_type=InvoiceType.PROVISIONAL if provisional else InvoiceType.FINAL,
        finality=InvoiceFinality.PROVISIONAL if provisional else InvoiceFinality.FINAL, **options,
    )

"""The delivery invoice amount.

    I = Q_delivered × (F_delivery × f + d) + A

``F`` is the final delivery settlement price, ``f`` a grade factor, ``d`` a
per-unit premium or discount and ``A`` supplied charges such as accrued
storage. Prices are quoted (for example in cents per bushel) and converted to
the settlement currency through the contract's economics, once.

The invoice uses the delivery settlement price, never the original trade
price: variation has already paid the difference between the two, so the
buyer's invoice minus the variation it received is its original purchase
cost (before adjustments).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal

from ...cashflows.base import CashFlow
from ...cashflows.contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ...cashflows.enums import CustomCashFlowType
from ...cashflows.metadata import CashFlowMetadata
from ...cashflows.references import PartyReference
from ..base import FuturesInstrument
from ..exceptions import FuturesValidationError, InvalidFuturesPriceError
from ..settlement.final import FinalPrice, FinalPriceKind
from ..types import exact_decimal
from .adjustments import (
    DeliveryAdjustmentTerms,
    InvoiceAdjustments,
    adjustments_for,
    delivered_quantity,
)
from .eligibility import DeliveryCandidate

__all__ = ["DELIVERY_INVOICE", "DeliveryCharge", "DeliveryInvoice", "delivery_invoice", "invoice_cashflow"]

DELIVERY_INVOICE = CustomCashFlowType(code="futures_delivery_invoice")


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryCharge:
    """A supplied charge ``A``: positive is paid by the buyer, negative is credited to it."""

    label: str
    amount: Decimal
    source: str

    def __post_init__(self):
        object.__setattr__(self, "amount", exact_decimal(self.amount, "amount"))
        if not self.label.strip() or not self.source.strip():
            raise FuturesValidationError("A charge states its label and source")


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryInvoice:
    invoice_id: str
    instrument_id: str
    obligation_id: str
    seller: PartyReference
    buyer: PartyReference
    quantity: Decimal
    unit: str
    delivery_price: Decimal  # F, quoted
    adjustments: InvoiceAdjustments
    commodity_amount: Decimal  # Q × (F × f + d), settlement currency, unrounded
    charges: tuple[DeliveryCharge, ...]
    unrounded: Decimal
    amount: Decimal  # rounded to the currency's minor unit
    currency: str
    price_reference: str  # evidence of the final price used

    @property
    def unit_price(self) -> Decimal:
        """``F × f + d`` in quoted units."""
        return self.delivery_price * self.adjustments.factor + self.adjustments.differential


def delivery_invoice(instrument: FuturesInstrument, final: FinalPrice, *, invoice_id: str, obligation_id: str,
                     seller: PartyReference, buyer: PartyReference, contracts: int, delivered=None,
                     candidate: DeliveryCandidate | None = None, terms: DeliveryAdjustmentTerms | None = None,
                     charges: Iterable[DeliveryCharge] = (), minor_digits: int | None = None) -> DeliveryInvoice:
    """The invoice for ``contracts`` delivered contracts at the final delivery settlement price."""
    if not isinstance(final, FinalPrice) or final.kind is not FinalPriceKind.PHYSICAL_DELIVERY or not final.is_final:
        raise InvalidFuturesPriceError("A delivery invoice uses a final delivery settlement price")
    if final.instrument_id != str(instrument.instrument_id):
        raise InvalidFuturesPriceError(f"The price is for {final.instrument_id}, not {instrument.instrument_id}")
    if type(contracts) is not int or contracts <= 0:
        raise FuturesValidationError("An invoice is for a positive whole number of contracts")
    economics = instrument.economics
    contracted = economics.quantity(contracts)
    quantity = delivered_quantity(terms, delivered=contracted if delivered is None else delivered,
                                  contracted=contracted)
    if candidate is not None and candidate.unit != economics.size_unit:
        raise FuturesValidationError(f"The candidate is in {candidate.unit}; the contract in {economics.size_unit}")
    adjustments = adjustments_for(terms, candidate) if candidate is not None else InvoiceAdjustments(
        factor=Decimal(1), differential=Decimal(0))
    if terms is not None and candidate is None and (terms.grade_factors or terms.grade_differentials
                                                    or terms.location_differentials or terms.age_allowance):
        raise FuturesValidationError("The product defines delivery adjustments; describe what was delivered")
    unit_price = final.price * adjustments.factor + adjustments.differential
    commodity = quantity * economics.settlement_price(unit_price)
    charges = tuple(charges)
    unrounded = commodity + sum((c.amount for c in charges), Decimal(0))
    if minor_digits is None:
        from ....core.units.currencies import resolve_currency

        minor_digits = resolve_currency(economics.currency).minor_digits
    amount = unrounded.quantize(Decimal(1).scaleb(-minor_digits), rounding=ROUND_HALF_EVEN)
    evidence = ", ".join(f"{k}={v}" for k, v in final.evidence) or final.determined_on.isoformat()
    return DeliveryInvoice(invoice_id=invoice_id, instrument_id=str(instrument.instrument_id),
                           obligation_id=obligation_id, seller=seller, buyer=buyer, quantity=quantity,
                           unit=economics.size_unit, delivery_price=final.price, adjustments=adjustments,
                           commodity_amount=commodity, charges=charges, unrounded=unrounded, amount=amount,
                           currency=economics.currency, price_reference=evidence)


def invoice_cashflow(invoice: DeliveryInvoice, *, payment_date: date | None,
                     perspective: PartyReference | None = None) -> CashFlow:
    """The invoice as a cash flow from buyer to seller (a credit note if the amount is negative)."""
    payer, receiver = (invoice.buyer, invoice.seller) if invoice.amount >= 0 else (invoice.seller, invoice.buyer)
    return build_fixed_cashflow(FixedCashFlowSpec(
        cashflow_id=invoice.invoice_id, instrument_id=invoice.instrument_id, currency=invoice.currency, payer=payer,
        receiver=receiver, payment_date=payment_date, fixed_amount=abs(invoice.amount),
        cashflow_type=DELIVERY_INVOICE, obligation_id=invoice.obligation_id,
        metadata=CashFlowMetadata(attributes={"delivery_price": str(invoice.delivery_price),
                                              "quantity": str(invoice.quantity), "unit": invoice.unit,
                                              "price_reference": invoice.price_reference})),
        perspective_party=perspective or invoice.buyer)

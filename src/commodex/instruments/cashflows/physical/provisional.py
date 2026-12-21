"""Provisional physical commodity payment determination prior to final assays, weights, or pricing (Section 8.1)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from ..amounts import AmountAssumption, AmountPrecisionPolicy, AmountProvenance, EstimatedAmount
from ..base import CashFlow
from ..direction import resolve_signed_obligation
from ..enums import (
    CalculationStatus,
    CashFlowStatus,
    CashFlowType,
    EconomicPurpose,
    InvoiceStatus,
    ObligationStatus,
    PaymentStatus,
)
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import InvoiceReference, PartyReference
from ..status import CashFlowState

__all__ = (
    "ProvisionalPaymentSpec",
    "build_provisional_payment",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ProvisionalPaymentSpec:
    """Provisional invoice/payment obligation issued prior to final pricing, assays, or outturn weights."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    buyer: PartyReference
    seller: PartyReference
    payment_date: date | None
    provisional_price: Decimal
    provisional_quantity: Decimal
    provisional_percentage: Decimal = Decimal("1")
    outstanding_finalisation_inputs: tuple[str, ...] = ("FINAL_PRICE_OR_ASSAY",)
    determination_date: date | None = None
    invoice_reference: InvoiceReference | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        object.__setattr__(self, "provisional_price", _exact_decimal(self.provisional_price, "provisional_price"))
        q = _exact_decimal(self.provisional_quantity, "provisional_quantity")
        if q < Decimal("0"):
            raise ValueError(f"provisional_quantity must be >= 0 (got {q})")
        object.__setattr__(self, "provisional_quantity", q)
        pct = _exact_decimal(self.provisional_percentage, "provisional_percentage")
        if pct <= Decimal("0") or pct > Decimal("1"):
            raise ValueError(f"provisional_percentage must lie in (0, 1] (got {pct})")
        object.__setattr__(self, "provisional_percentage", pct)
        object.__setattr__(self, "outstanding_finalisation_inputs", tuple(self.outstanding_finalisation_inputs))


def build_provisional_payment(
    spec: ProvisionalPaymentSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Create an auditable provisional obligation :class:`CashFlow` (remains unpaid until separately reconciled)."""
    if not isinstance(spec, ProvisionalPaymentSpec):
        raise TypeError(f"Expected ProvisionalPaymentSpec, got {type(spec).__name__}")
    ccy = CurrencyCode(str(spec.currency))
    raw = spec.provisional_price * spec.provisional_quantity * spec.provisional_percentage
    if spec.precision_policy is not None:
        sign = Decimal("-1") if raw < Decimal("0") else Decimal("1")
        raw = sign * spec.precision_policy.apply(abs(raw))

    obl = resolve_signed_obligation(raw, str(ccy), nominal_payer=spec.buyer, nominal_receiver=spec.seller)
    persp = perspective_party if perspective_party is not None else spec.buyer

    est_amt = EstimatedAmount(
        value=obl.magnitude,
        currency=ccy,
        formula="C_provisional = P_provisional * Q_provisional * provisional_pct",
        known_inputs={
            "provisional_price": spec.provisional_price,
            "provisional_quantity": spec.provisional_quantity,
            "provisional_percentage": spec.provisional_percentage,
        },
        outstanding_inputs=spec.outstanding_finalisation_inputs,
        assumptions=(
            AmountAssumption(
                name="provisional_price",
                value=spec.provisional_price,
                description="Provisional contractual price prior to final settlement",
            ),
            AmountAssumption(
                name="provisional_quantity",
                value=spec.provisional_quantity,
                description="Provisional bill-of-lading or nominated quantity prior to final outturn",
            ),
        ),
        precision_policy=spec.precision_policy,
        provenance=spec.provenance,
    )
    meta = replace(
        spec.metadata,
        invoice_reference=spec.invoice_reference or spec.metadata.invoice_reference,
    )
    return CashFlow(
        cashflow_id=CashFlowId(str(spec.cashflow_id)),
        instrument_id=InstrumentId(str(spec.instrument_id)),
        cashflow_type=CashFlowType.PROVISIONAL_PAYMENT,
        amount=est_amt,
        currency=ccy,
        direction=obl.direction_for(persp),
        payment_date=spec.payment_date,
        determination_date=spec.determination_date,
        payer=obl.payer,
        receiver=obl.receiver,
        leg_id=LegId(str(spec.leg_id)) if spec.leg_id is not None else None,
        obligation_id=ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else None,
        economic_purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
        status=CashFlowStatus.PROVISIONAL,
        state=CashFlowState(
            calculation_status=CalculationStatus.ESTIMATED,
            obligation_status=ObligationStatus.ACTIVE,
            invoice_status=InvoiceStatus.PROVISIONAL,
            payment_status=PaymentStatus.UNPAID,
        ),
        metadata=meta,
    )

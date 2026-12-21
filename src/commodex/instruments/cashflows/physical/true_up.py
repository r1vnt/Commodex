"""Final physical settlement and incremental true-up (``C_adjustment = C_final - C_provisional``) (Section 8.1).

Preserves the original provisional obligation separately and reconciles actual cash paid separately
so an unpaid provisional obligation is never silently assumed to have been settled.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from ..amounts import AmountPrecisionPolicy, AmountProvenance, KnownAmount, ZeroAmount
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
from ..metadata import CashFlowMetadata, RevisionLink
from ..money import _exact_decimal
from ..references import InvoiceReference, PartyReference
from ..status import CashFlowState

__all__ = (
    "TrueUpSpec",
    "TrueUpResult",
    "build_true_up_cashflow",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class TrueUpSpec:
    """Incremental true-up specification linking an existing provisional obligation to final consideration."""

    cashflow_id: CashFlowId | str
    provisional_cashflow: CashFlow
    final_price: Decimal | None = None
    final_quantity: Decimal | None = None
    final_consideration: Decimal | None = None
    payment_date: date | None
    determination_date: date | None = None
    provisional_amount_actually_paid: Decimal = Decimal("0")
    invoice_reference: InvoiceReference | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        if not isinstance(self.provisional_cashflow, CashFlow):
            raise TypeError("provisional_cashflow must be a CashFlow")
        if self.provisional_cashflow.amount.value is None:
            raise ValueError("provisional_cashflow must carry a numeric provisional obligation amount")
        if self.provisional_cashflow.payer is None or self.provisional_cashflow.receiver is None:
            raise ValueError("provisional_cashflow must specify both payer and receiver")

        has_total = self.final_consideration is not None
        has_pq = self.final_price is not None and self.final_quantity is not None
        if has_total == has_pq:
            raise ValueError("TrueUpSpec requires either final_consideration OR (final_price and final_quantity)")
        if has_total:
            object.__setattr__(
                self, "final_consideration", _exact_decimal(self.final_consideration, "final_consideration")
            )
        else:
            object.__setattr__(self, "final_price", _exact_decimal(self.final_price, "final_price"))
            q = _exact_decimal(self.final_quantity, "final_quantity")
            if q < Decimal("0"):
                raise ValueError(f"final_quantity must be >= 0 (got {q})")
            object.__setattr__(self, "final_quantity", q)

        paid = _exact_decimal(self.provisional_amount_actually_paid, "provisional_amount_actually_paid")
        if paid < Decimal("0"):
            raise ValueError(f"provisional_amount_actually_paid must be >= 0 (got {paid})")
        object.__setattr__(self, "provisional_amount_actually_paid", paid)


@dataclass(frozen=True, slots=True, kw_only=True)
class TrueUpResult:
    """Auditable true-up output distinguishing recognised obligations from actual cash settlement."""

    provisional_cashflow: CashFlow
    provisional_obligation_amount: Decimal
    final_obligation_amount: Decimal
    incremental_adjustment_signed: Decimal
    adjustment_cashflow: CashFlow
    provisional_amount_actually_paid: Decimal
    unpaid_provisional_balance: Decimal
    total_remaining_cash_payable: Decimal


def build_true_up_cashflow(
    spec: TrueUpSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> TrueUpResult:
    """Compute ``C_adjustment = C_final - C_provisional`` without assuming the provisional invoice was paid."""
    if not isinstance(spec, TrueUpSpec):
        raise TypeError(f"Expected TrueUpSpec, got {type(spec).__name__}")

    prov_cf = spec.provisional_cashflow
    assert prov_cf.amount.value is not None and prov_cf.payer is not None and prov_cf.receiver is not None
    ccy = prov_cf.currency

    # Nominal commercial direction follows the provisional obligation (buyer=payer -> seller=receiver)
    c_provisional = prov_cf.amount.value
    if spec.final_consideration is not None:
        c_final = spec.final_consideration
    else:
        assert spec.final_price is not None and spec.final_quantity is not None
        c_final = spec.final_price * spec.final_quantity

    if spec.precision_policy is not None:
        sign_f = Decimal("-1") if c_final < Decimal("0") else Decimal("1")
        c_final = sign_f * spec.precision_policy.apply(abs(c_final))

    c_adjustment = c_final - c_provisional
    obl = resolve_signed_obligation(
        c_adjustment,
        str(ccy),
        nominal_payer=prov_cf.payer,
        nominal_receiver=prov_cf.receiver,
    )
    persp = perspective_party if perspective_party is not None else prov_cf.payer

    known_inputs = {
        "provisional_cashflow_id": str(prov_cf.cashflow_id),
        "c_provisional": c_provisional,
        "c_final": c_final,
        "c_adjustment": c_adjustment,
        "provisional_amount_actually_paid": spec.provisional_amount_actually_paid,
    }
    if obl.magnitude == Decimal("0"):
        amt: KnownAmount | ZeroAmount = ZeroAmount(
            currency=ccy,
            reason="final_equals_provisional",
            formula="C_adjustment = C_final - C_provisional",
            known_inputs=known_inputs,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
        state = CashFlowState(
            calculation_status=CalculationStatus.DETERMINED,
            obligation_status=ObligationStatus.EXTINGUISHED,
            invoice_status=InvoiceStatus.FINAL,
            payment_status=PaymentStatus.PAID,
        )
    else:
        amt = KnownAmount(
            value=obl.magnitude,
            currency=ccy,
            formula="C_adjustment = C_final - C_provisional",
            known_inputs=known_inputs,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
        state = CashFlowState(
            calculation_status=CalculationStatus.DETERMINED,
            obligation_status=ObligationStatus.ACTIVE,
            invoice_status=InvoiceStatus.FINAL,
            payment_status=PaymentStatus.UNPAID,
        )

    attrs = dict(spec.metadata.attributes)
    attrs["provisional_cashflow_id"] = str(prov_cf.cashflow_id)
    attrs["final_obligation_amount"] = str(c_final)
    attrs["provisional_obligation_amount"] = str(c_provisional)
    meta = replace(
        spec.metadata,
        invoice_reference=spec.invoice_reference or spec.metadata.invoice_reference,
        revision=RevisionLink(prior_cashflow_id=prov_cf.cashflow_id, revision_reason="final_true_up"),
        attributes=attrs,
    )

    adj_cf = CashFlow(
        cashflow_id=CashFlowId(str(spec.cashflow_id)),
        instrument_id=prov_cf.instrument_id,
        cashflow_type=CashFlowType.TRUE_UP,
        amount=amt,
        currency=ccy,
        direction=obl.direction_for(persp),
        payment_date=spec.payment_date,
        determination_date=spec.determination_date,
        payer=obl.payer,
        receiver=obl.receiver,
        leg_id=LegId(str(spec.leg_id)) if spec.leg_id is not None else prov_cf.leg_id,
        obligation_id=ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else prov_cf.obligation_id,
        economic_purpose=EconomicPurpose.REFUND_OR_CORRECTION,
        status=CashFlowStatus.CONFIRMED,
        state=state,
        metadata=meta,
    )

    unpaid_prov = max(c_provisional - spec.provisional_amount_actually_paid, Decimal("0"))
    total_remaining = c_final - spec.provisional_amount_actually_paid
    return TrueUpResult(
        provisional_cashflow=prov_cf,
        provisional_obligation_amount=c_provisional,
        final_obligation_amount=c_final,
        incremental_adjustment_signed=c_adjustment,
        adjustment_cashflow=adj_cf,
        provisional_amount_actually_paid=spec.provisional_amount_actually_paid,
        unpaid_provisional_balance=unpaid_prov,
        total_remaining_cash_payable=total_remaining,
    )

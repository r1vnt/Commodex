"""Deferred-pricing physical/commodity cashflows (unpriced -> provisional -> final + true-up)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...payoffs.base import PayoffProtocol
from ...payoffs.context import PayoffContext
from ...payoffs.enums import EvaluationStatus
from ..amounts import (
    AmountAssumption,
    AmountPrecisionPolicy,
    AmountProvenance,
    EstimatedAmount,
    FormulaAmount,
    KnownAmount,
    UnresolvedAmount,
    ZeroAmount,
)
from ..base import CashFlow
from ..direction import resolve_signed_obligation
from ..enums import (
    CalculationStatus,
    CashFlowDirection,
    CashFlowStatus,
    CashFlowType,
    EconomicPurpose,
    InvoiceStatus,
    ObligationStatus,
)
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata, DateWindow
from ..money import _exact_decimal
from ..references import PartyReference, PayoffReference
from ..resolution import build_payoff_context_from_inputs, resolve_payoff_result_to_cashflow
from ..status import CashFlowState

__all__ = (
    "DeferredPricingStage",
    "DeferredPricingSpec",
    "build_deferred_pricing_cashflows",
)


class DeferredPricingStage(StrEnum):
    """Pricing lifecycle stage of a deferred-pricing commodity contract."""

    UNPRICED = "unpriced"
    PROVISIONAL = "provisional"
    FINAL = "final"


@dataclass(frozen=True, slots=True, kw_only=True)
class DeferredPricingSpec:
    """Contract where delivery precedes final price determination (provisional invoice + final true-up)."""

    cashflow_id_prefix: str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    buyer: PartyReference
    seller: PartyReference
    pricing_payoff: PayoffProtocol
    pricing_window: DateWindow | None = None
    provisional_payment_date: date | None = None
    final_payment_date: date | None = None
    provisional_price_assumption: Decimal | None = None
    quantity: Decimal | None = None
    provisional_percentage: Decimal = Decimal("1")
    economic_purpose: EconomicPurpose = EconomicPurpose.PURCHASE_CONSIDERATION
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        pct = _exact_decimal(self.provisional_percentage, "provisional_percentage")
        if pct <= Decimal("0") or pct > Decimal("1"):
            raise ValueError(f"provisional_percentage must lie in (0, 1] (got {pct})")
        object.__setattr__(self, "provisional_percentage", pct)
        if self.provisional_price_assumption is not None:
            object.__setattr__(
                self,
                "provisional_price_assumption",
                _exact_decimal(self.provisional_price_assumption, "provisional_price_assumption"),
            )
        if self.quantity is not None:
            q = _exact_decimal(self.quantity, "quantity")
            if q < Decimal("0"):
                raise ValueError(f"quantity must be >= 0 (got {q})")
            object.__setattr__(self, "quantity", q)


def build_deferred_pricing_cashflows(
    spec: DeferredPricingSpec,
    *,
    stage: DeferredPricingStage = DeferredPricingStage.UNPRICED,
    payoff_context: PayoffContext | None = None,
    observations: Mapping[str, Any] | None = None,
    prior_provisional_paid: Decimal | None = None,
    perspective_party: PartyReference | str | None = None,
) -> tuple[CashFlow, ...]:
    """Produce stage-appropriate cashflow(s) for a deferred-pricing contract.

    - ``UNPRICED`` -> ``FormulaAmount`` linked to ``pricing_payoff``.
    - ``PROVISIONAL`` -> provisional ``EstimatedAmount`` + unresolved final true-up cashflow.
    - ``FINAL`` -> evaluates ``pricing_payoff`` and produces final ``KnownAmount`` (or net true-up
      ``final - prior_provisional_paid``, reversing payer/receiver if the final price is lower).
    """
    if not isinstance(spec, DeferredPricingSpec):
        raise TypeError(f"Expected DeferredPricingSpec, got {type(spec).__name__}")
    st = stage if isinstance(stage, DeferredPricingStage) else DeferredPricingStage(str(stage))
    ccy = CurrencyCode(str(spec.currency))
    persp = perspective_party if perspective_party is not None else spec.buyer
    persp_id = persp.party_id if isinstance(persp, PartyReference) else str(persp)
    buyer_dir = CashFlowDirection.PAY if persp_id == spec.buyer.party_id else CashFlowDirection.RECEIVE

    ref = PayoffReference(
        payoff_id=str(spec.pricing_payoff.payoff_id),
        payoff_type="deferred_pricing",
        currency=str(ccy),
    )
    meta = spec.metadata
    if spec.pricing_window is not None and meta.pricing_period is None:
        from dataclasses import replace

        meta = replace(meta, pricing_period=spec.pricing_window)

    if st is DeferredPricingStage.UNPRICED:
        f_amt = FormulaAmount(
            currency=ccy,
            formula=f"deferred_pricing:{spec.pricing_payoff.payoff_id}",
            payoff_reference=ref,
            outstanding_inputs=("DEFERRED_PRICING_WINDOW",),
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
        return (
            CashFlow(
                cashflow_id=CashFlowId(f"{spec.cashflow_id_prefix}-UNPRICED"),
                instrument_id=InstrumentId(str(spec.instrument_id)),
                cashflow_type=CashFlowType.DELIVERY_PAYMENT,
                amount=f_amt,
                currency=ccy,
                direction=buyer_dir,
                payment_date=spec.final_payment_date,
                payer=spec.buyer,
                receiver=spec.seller,
                leg_id=LegId(str(spec.leg_id)) if spec.leg_id is not None else None,
                obligation_id=ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else None,
                payoff_reference=ref,
                economic_purpose=spec.economic_purpose,
                status=CashFlowStatus.UNRESOLVED,
                state=CashFlowState(calculation_status=CalculationStatus.UNRESOLVED),
                metadata=meta,
            ),
        )

    if st is DeferredPricingStage.PROVISIONAL:
        if spec.provisional_price_assumption is None or spec.quantity is None:
            raise ValueError(
                "DeferredPricingStage.PROVISIONAL requires provisional_price_assumption and quantity"
            )
        prov_val = spec.provisional_price_assumption * spec.quantity * spec.provisional_percentage
        if spec.precision_policy is not None:
            sign = Decimal("-1") if prov_val < Decimal("0") else Decimal("1")
            prov_val = sign * spec.precision_policy.apply(abs(prov_val))
        obl = resolve_signed_obligation(prov_val, str(ccy), nominal_payer=spec.buyer, nominal_receiver=spec.seller)
        est = EstimatedAmount(
            value=obl.magnitude,
            currency=ccy,
            payoff_reference=ref,
            known_inputs={"quantity": spec.quantity, "provisional_percentage": spec.provisional_percentage},
            outstanding_inputs=("FINAL_PRICING_WINDOW",),
            assumptions=(
                AmountAssumption(
                    name="provisional_price",
                    value=spec.provisional_price_assumption,
                    description="Provisional price used pending final deferred pricing window",
                ),
            ),
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
        prov_cf = CashFlow(
            cashflow_id=CashFlowId(f"{spec.cashflow_id_prefix}-PROVISIONAL"),
            instrument_id=InstrumentId(str(spec.instrument_id)),
            cashflow_type=CashFlowType.PROVISIONAL_SETTLEMENT,
            amount=est,
            currency=ccy,
            direction=obl.direction_for(persp),
            payment_date=spec.provisional_payment_date,
            payer=obl.payer,
            receiver=obl.receiver,
            leg_id=LegId(str(spec.leg_id)) if spec.leg_id is not None else None,
            obligation_id=ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else None,
            payoff_reference=ref,
            economic_purpose=spec.economic_purpose,
            status=CashFlowStatus.PROVISIONAL,
            state=CashFlowState(
                calculation_status=CalculationStatus.ESTIMATED,
                invoice_status=InvoiceStatus.PROVISIONAL,
            ),
            metadata=meta,
        )
        true_up_placeholder = CashFlow(
            cashflow_id=CashFlowId(f"{spec.cashflow_id_prefix}-TRUEUP"),
            instrument_id=InstrumentId(str(spec.instrument_id)),
            cashflow_type=CashFlowType.TRUE_UP,
            amount=UnresolvedAmount(
                currency=ccy,
                payoff_reference=ref,
                unresolved_reason="awaiting_final_deferred_price",
                outstanding_inputs=("FINAL_PRICING_WINDOW",),
            ),
            currency=ccy,
            direction=buyer_dir,
            payment_date=spec.final_payment_date,
            payer=spec.buyer,
            receiver=spec.seller,
            leg_id=LegId(str(spec.leg_id)) if spec.leg_id is not None else None,
            obligation_id=ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else None,
            payoff_reference=ref,
            economic_purpose=EconomicPurpose.REFUND_OR_CORRECTION,
            status=CashFlowStatus.UNRESOLVED,
            state=CashFlowState(calculation_status=CalculationStatus.UNRESOLVED),
            metadata=meta,
        )
        return (prov_cf, true_up_placeholder)

    # FINAL stage: evaluate pricing_payoff via payoffs/
    ctx = payoff_context if payoff_context is not None else build_payoff_context_from_inputs(observations=observations)
    res = spec.pricing_payoff.evaluate(ctx)

    if prior_provisional_paid is None:
        return (
            resolve_payoff_result_to_cashflow(
                res,
                cashflow_id=f"{spec.cashflow_id_prefix}-FINAL",
                instrument_id=spec.instrument_id,
                cashflow_type=CashFlowType.FINAL_SETTLEMENT,
                currency=ccy,
                payment_date=spec.final_payment_date,
                nominal_payer=spec.buyer,
                nominal_receiver=spec.seller,
                perspective_party=perspective_party,
                payoff_reference=ref,
                leg_id=spec.leg_id,
                obligation_id=spec.obligation_id,
                economic_purpose=spec.economic_purpose,
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
                metadata=meta,
                known_inputs=observations,
            ),
        )

    # Compute exact true-up = final_value - prior_provisional_paid (reverses direction if negative)
    if res.status is not EvaluationStatus.COMPLETE or res.value is None:
        return (
            resolve_payoff_result_to_cashflow(
                res,
                cashflow_id=f"{spec.cashflow_id_prefix}-TRUEUP",
                instrument_id=spec.instrument_id,
                cashflow_type=CashFlowType.TRUE_UP,
                currency=ccy,
                payment_date=spec.final_payment_date,
                nominal_payer=spec.buyer,
                nominal_receiver=spec.seller,
                perspective_party=perspective_party,
                payoff_reference=ref,
                leg_id=spec.leg_id,
                obligation_id=spec.obligation_id,
                economic_purpose=EconomicPurpose.REFUND_OR_CORRECTION,
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
                metadata=meta,
                known_inputs=observations,
            ),
        )

    prior = _exact_decimal(prior_provisional_paid, "prior_provisional_paid")
    net_diff = res.value - prior
    if spec.precision_policy is not None:
        sign = Decimal("-1") if net_diff < Decimal("0") else Decimal("1")
        net_diff = sign * spec.precision_policy.apply(abs(net_diff))
    obl = resolve_signed_obligation(net_diff, str(ccy), nominal_payer=spec.buyer, nominal_receiver=spec.seller)

    if obl.magnitude == Decimal("0"):
        amt: KnownAmount | ZeroAmount = ZeroAmount(
            currency=ccy,
            reason="final_equals_provisional",
            payoff_reference=ref,
            known_inputs={"final_amount": res.value, "prior_provisional_paid": prior},
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
        state = CashFlowState(
            calculation_status=CalculationStatus.DETERMINED,
            obligation_status=ObligationStatus.EXTINGUISHED,
            invoice_status=InvoiceStatus.FINAL,
        )
    else:
        amt = KnownAmount(
            value=obl.magnitude,
            currency=ccy,
            formula="true_up = final_amount - prior_provisional_paid",
            payoff_reference=ref,
            known_inputs={"final_amount": res.value, "prior_provisional_paid": prior},
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
        state = CashFlowState(
            calculation_status=CalculationStatus.DETERMINED,
            invoice_status=InvoiceStatus.FINAL,
        )

    return (
        CashFlow(
            cashflow_id=CashFlowId(f"{spec.cashflow_id_prefix}-TRUEUP"),
            instrument_id=InstrumentId(str(spec.instrument_id)),
            cashflow_type=CashFlowType.TRUE_UP,
            amount=amt,
            currency=ccy,
            direction=obl.direction_for(persp),
            payment_date=spec.final_payment_date,
            payer=obl.payer,
            receiver=obl.receiver,
            leg_id=LegId(str(spec.leg_id)) if spec.leg_id is not None else None,
            obligation_id=ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else None,
            payoff_reference=ref,
            economic_purpose=EconomicPurpose.REFUND_OR_CORRECTION,
            status=CashFlowStatus.CONFIRMED,
            state=state,
            metadata=meta,
        ),
    )

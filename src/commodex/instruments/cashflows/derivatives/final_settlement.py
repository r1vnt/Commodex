"""Final derivative expiry settlement deducting any already-settled variation margin."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import Any

from ...payoffs.base import PayoffProtocol
from ...payoffs.context import PayoffContext
from ...payoffs.enums import EvaluationStatus
from ..amounts import AmountPrecisionPolicy, AmountProvenance, KnownAmount, ZeroAmount
from ..base import CashFlow
from ..direction import resolve_signed_obligation
from ..enums import CalculationStatus, CashFlowStatus, CashFlowType, EconomicPurpose, ObligationStatus
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference, PayoffReference
from ..resolution import build_payoff_context_from_inputs, resolve_payoff_result_to_cashflow
from ..status import CashFlowState

__all__ = ("build_final_settlement_cashflow",)


def build_final_settlement_cashflow(
    *,
    cashflow_id: CashFlowId | str,
    instrument_id: InstrumentId | str,
    currency: CurrencyCode | str,
    nominal_payer: PartyReference,
    nominal_receiver: PartyReference,
    expiry_date: date,
    payment_date: date | None,
    payoff: PayoffProtocol,
    payoff_context: PayoffContext | None = None,
    observations: Mapping[str, Any] | None = None,
    already_settled_variation: Decimal = Decimal("0"),
    cashflow_type: CashFlowType = CashFlowType.FINAL_SETTLEMENT,
    economic_purpose: EconomicPurpose = EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
    perspective_party: PartyReference | str | None = None,
    leg_id: LegId | str | None = None,
    obligation_id: ObligationId | str | None = None,
    precision_policy: AmountPrecisionPolicy | None = None,
    provenance: AmountProvenance | None = None,
    metadata: CashFlowMetadata | None = None,
) -> CashFlow:
    """Evaluate final expiry settlement, deducting ``already_settled_variation`` to prevent double settlement."""
    settled = _exact_decimal(already_settled_variation, "already_settled_variation")
    ctx = payoff_context if payoff_context is not None else build_payoff_context_from_inputs(observations=observations)
    res = payoff.evaluate(ctx)

    if settled == Decimal("0") or res.status is not EvaluationStatus.COMPLETE or res.value is None:
        return resolve_payoff_result_to_cashflow(
            res,
            cashflow_id=cashflow_id,
            instrument_id=instrument_id,
            cashflow_type=cashflow_type,
            currency=currency,
            payment_date=payment_date,
            nominal_payer=nominal_payer,
            nominal_receiver=nominal_receiver,
            perspective_party=perspective_party,
            determination_date=expiry_date,
            leg_id=leg_id,
            obligation_id=obligation_id,
            economic_purpose=economic_purpose,
            precision_policy=precision_policy,
            provenance=provenance,
            metadata=metadata,
            known_inputs=observations,
        )

    ccy = CurrencyCode(str(currency))
    incremental = res.value - settled
    if precision_policy is not None:
        sign = Decimal("-1") if incremental < Decimal("0") else Decimal("1")
        incremental = sign * precision_policy.apply(abs(incremental))
    obl = resolve_signed_obligation(
        incremental,
        str(ccy),
        nominal_payer=nominal_payer,
        nominal_receiver=nominal_receiver,
    )
    persp = perspective_party if perspective_party is not None else nominal_payer
    ref = PayoffReference(payoff_id=str(payoff.payoff_id), payoff_type="final_settlement", currency=str(ccy))
    known = {
        **(dict(observations or {})),
        "cumulative_payoff": res.value,
        "already_settled_variation": settled,
        "incremental_final_settlement": incremental,
    }
    if obl.magnitude == Decimal("0"):
        amt: KnownAmount | ZeroAmount = ZeroAmount(
            currency=ccy,
            reason="fully_settled_via_prior_variation_margin",
            payoff_reference=ref,
            known_inputs=known,
            precision_policy=precision_policy,
            provenance=provenance,
        )
        state = CashFlowState(
            calculation_status=CalculationStatus.DETERMINED,
            obligation_status=ObligationStatus.EXTINGUISHED,
        )
    else:
        amt = KnownAmount(
            value=obl.magnitude,
            currency=ccy,
            formula="final_settlement = cumulative_payoff - already_settled_variation",
            payoff_reference=ref,
            known_inputs=known,
            precision_policy=precision_policy,
            provenance=provenance,
        )
        state = CashFlowState(calculation_status=CalculationStatus.DETERMINED)

    return CashFlow(
        cashflow_id=CashFlowId(str(cashflow_id)),
        instrument_id=InstrumentId(str(instrument_id)),
        cashflow_type=cashflow_type,
        amount=amt,
        currency=ccy,
        direction=obl.direction_for(persp),
        payment_date=payment_date,
        determination_date=expiry_date,
        payer=obl.payer,
        receiver=obl.receiver,
        leg_id=LegId(str(leg_id)) if leg_id is not None else None,
        obligation_id=ObligationId(str(obligation_id)) if obligation_id is not None else None,
        payoff_reference=ref,
        economic_purpose=economic_purpose,
        status=CashFlowStatus.CONFIRMED,
        state=state,
        metadata=metadata or CashFlowMetadata(),
    )

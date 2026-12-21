"""Event-contingent contractual cashflows (barrier, disruption, parametric, milestone contingency)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...payoffs.base import PayoffProtocol
from ...payoffs.context import PayoffContext
from ...specifications.identifiers import _text
from ..amounts import (
    AmountPrecisionPolicy,
    AmountProvenance,
    ConditionalAmount,
    KnownAmount,
    ZeroAmount,
)
from ..base import CashFlow
from ..enums import (
    CalculationStatus,
    CashFlowDirection,
    CashFlowStatus,
    CashFlowType,
    CustomCashFlowType,
    EconomicPurpose,
    ObligationStatus,
)
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference, PayoffReference
from ..resolution import build_payoff_context_from_inputs, resolve_payoff_result_to_cashflow
from ..status import CashFlowState
from .fixed import FixedCashFlowSpec, build_fixed_cashflow

__all__ = (
    "ContingentEventStatus",
    "ContingentCashFlowSpec",
    "build_contingent_cashflow",
)


class ContingentEventStatus(StrEnum):
    """Observation state of the event gating a contingent cashflow."""

    PENDING = "pending"
    OCCURRED = "occurred"
    DID_NOT_OCCUR = "did_not_occur"


@dataclass(frozen=True, slots=True, kw_only=True)
class ContingentCashFlowSpec:
    """Cashflow dependent on whether a specified future contractual event occurs."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    payer: PartyReference
    receiver: PartyReference
    event_name: str
    payment_date: date | None = None
    fixed_amount: Decimal | None = None
    payoff: PayoffProtocol | None = None
    cashflow_type: CashFlowType | CustomCashFlowType = CashFlowType.CONTINGENT
    economic_purpose: EconomicPurpose | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_name", _text(self.event_name, "event_name"))
        if (self.fixed_amount is None) == (self.payoff is None):
            raise ValueError("ContingentCashFlowSpec requires exactly one of fixed_amount or payoff")
        if self.fixed_amount is not None:
            object.__setattr__(self, "fixed_amount", _exact_decimal(self.fixed_amount, "fixed_amount"))


def build_contingent_cashflow(
    spec: ContingentCashFlowSpec,
    *,
    event_status: ContingentEventStatus = ContingentEventStatus.PENDING,
    payoff_context: PayoffContext | None = None,
    observations: Mapping[str, Any] | None = None,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Resolve a contingent cashflow cleanly across ``PENDING``, ``OCCURRED``, and ``DID_NOT_OCCUR``."""
    if not isinstance(spec, ContingentCashFlowSpec):
        raise TypeError(f"Expected ContingentCashFlowSpec, got {type(spec).__name__}")
    ev_st = event_status if isinstance(event_status, ContingentEventStatus) else ContingentEventStatus(str(event_status))
    ccy = CurrencyCode(str(spec.currency))
    persp = perspective_party if perspective_party is not None else spec.payer
    persp_id = persp.party_id if isinstance(persp, PartyReference) else str(persp)
    nom_dir = CashFlowDirection.PAY if persp_id == spec.payer.party_id else CashFlowDirection.RECEIVE

    if ev_st is ContingentEventStatus.PENDING:
        if_true = (
            KnownAmount(value=abs(spec.fixed_amount), currency=ccy)
            if spec.fixed_amount is not None
            else None
        )
        cond_amt = ConditionalAmount(
            currency=ccy,
            condition_expression=f"event_occurred({spec.event_name})",
            if_true_amount=if_true,
            if_false_amount=ZeroAmount(currency=ccy, reason=f"event_did_not_occur:{spec.event_name}"),
            outstanding_inputs=(f"EVENT:{spec.event_name}",),
            payoff_reference=(
                PayoffReference(payoff_id=str(spec.payoff.payoff_id), payoff_type="contingent", currency=str(ccy))
                if spec.payoff is not None
                else None
            ),
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
        return CashFlow(
            cashflow_id=CashFlowId(str(spec.cashflow_id)),
            instrument_id=InstrumentId(str(spec.instrument_id)),
            cashflow_type=spec.cashflow_type,
            amount=cond_amt,
            currency=ccy,
            direction=nom_dir,
            payment_date=spec.payment_date,
            payer=spec.payer,
            receiver=spec.receiver,
            leg_id=LegId(str(spec.leg_id)) if spec.leg_id is not None else None,
            obligation_id=ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else None,
            economic_purpose=spec.economic_purpose,
            status=CashFlowStatus.UNRESOLVED,
            state=CashFlowState(
                calculation_status=CalculationStatus.UNRESOLVED,
                obligation_status=ObligationStatus.CONDITIONAL,
            ),
            metadata=spec.metadata,
        )

    if ev_st is ContingentEventStatus.DID_NOT_OCCUR:
        return CashFlow(
            cashflow_id=CashFlowId(str(spec.cashflow_id)),
            instrument_id=InstrumentId(str(spec.instrument_id)),
            cashflow_type=spec.cashflow_type,
            amount=ZeroAmount(
                currency=ccy,
                reason=f"contingent_event_did_not_occur:{spec.event_name}",
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
            ),
            currency=ccy,
            direction=CashFlowDirection.NEUTRAL,
            payment_date=spec.payment_date,
            payer=spec.payer,
            receiver=spec.receiver,
            leg_id=LegId(str(spec.leg_id)) if spec.leg_id is not None else None,
            obligation_id=ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else None,
            economic_purpose=spec.economic_purpose,
            status=CashFlowStatus.CONFIRMED,
            state=CashFlowState(
                calculation_status=CalculationStatus.DETERMINED,
                obligation_status=ObligationStatus.EXTINGUISHED,
            ),
            metadata=spec.metadata,
        )

    # Event OCCURRED: evaluate underlying obligation
    if spec.fixed_amount is not None:
        return build_fixed_cashflow(
            FixedCashFlowSpec(
                cashflow_id=spec.cashflow_id,
                instrument_id=spec.instrument_id,
                currency=ccy,
                payer=spec.payer,
                receiver=spec.receiver,
                payment_date=spec.payment_date,
                fixed_amount=spec.fixed_amount,
                cashflow_type=spec.cashflow_type,
                economic_purpose=spec.economic_purpose,
                leg_id=spec.leg_id,
                obligation_id=spec.obligation_id,
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
                metadata=spec.metadata,
            ),
            perspective_party=perspective_party,
        )

    assert spec.payoff is not None
    ctx = payoff_context if payoff_context is not None else build_payoff_context_from_inputs(observations=observations)
    res = spec.payoff.evaluate(ctx)
    return resolve_payoff_result_to_cashflow(
        res,
        cashflow_id=spec.cashflow_id,
        instrument_id=spec.instrument_id,
        cashflow_type=spec.cashflow_type,
        currency=ccy,
        payment_date=spec.payment_date,
        nominal_payer=spec.payer,
        nominal_receiver=spec.receiver,
        perspective_party=perspective_party,
        leg_id=spec.leg_id,
        obligation_id=spec.obligation_id,
        economic_purpose=spec.economic_purpose,
        precision_policy=spec.precision_policy,
        provenance=spec.provenance,
        metadata=spec.metadata,
        known_inputs=observations,
    )

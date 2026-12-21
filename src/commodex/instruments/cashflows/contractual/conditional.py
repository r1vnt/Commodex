"""Three-valued conditional contractual cashflows (TRUE / FALSE / UNKNOWN)."""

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
from ..references import PartyReference
from ..resolution import build_payoff_context_from_inputs, resolve_payoff_result_to_cashflow
from ..status import CashFlowState
from .fixed import FixedCashFlowSpec, build_fixed_cashflow

__all__ = (
    "ConditionTruth",
    "ConditionalCashFlowSpec",
    "build_conditional_cashflow",
)


class ConditionTruth(StrEnum):
    """Kleene three-valued truth for contractual conditions (UNKNOWN is never silently FALSE)."""

    TRUE = "true"
    FALSE = "false"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True, kw_only=True)
class ConditionalCashFlowSpec:
    """Cashflow activated or switched by a contractual condition (with optional else-branch)."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    payer: PartyReference
    receiver: PartyReference
    condition_expression: str
    payment_date: date | None = None
    if_true_amount: Decimal | None = None
    if_true_payoff: PayoffProtocol | None = None
    if_false_amount: Decimal | None = None
    if_false_payoff: PayoffProtocol | None = None
    outstanding_condition_inputs: tuple[str, ...] = ()
    cashflow_type: CashFlowType | CustomCashFlowType = CashFlowType.CONDITIONAL
    economic_purpose: EconomicPurpose | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        object.__setattr__(self, "condition_expression", _text(self.condition_expression, "condition_expression"))
        if (self.if_true_amount is None) == (self.if_true_payoff is None):
            raise ValueError("ConditionalCashFlowSpec requires exactly one of if_true_amount or if_true_payoff")
        if self.if_false_amount is not None and self.if_false_payoff is not None:
            raise ValueError("Supply at most one of if_false_amount or if_false_payoff")
        if self.if_true_amount is not None:
            object.__setattr__(self, "if_true_amount", _exact_decimal(self.if_true_amount, "if_true_amount"))
        if self.if_false_amount is not None:
            object.__setattr__(self, "if_false_amount", _exact_decimal(self.if_false_amount, "if_false_amount"))
        object.__setattr__(self, "outstanding_condition_inputs", tuple(self.outstanding_condition_inputs))


def build_conditional_cashflow(
    spec: ConditionalCashFlowSpec,
    *,
    condition_truth: ConditionTruth | bool | None = ConditionTruth.UNKNOWN,
    payoff_context: PayoffContext | None = None,
    observations: Mapping[str, Any] | None = None,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Resolve a conditional cashflow honouring three-valued logic (``UNKNOWN`` -> ``ConditionalAmount``)."""
    if not isinstance(spec, ConditionalCashFlowSpec):
        raise TypeError(f"Expected ConditionalCashFlowSpec, got {type(spec).__name__}")
    if condition_truth is None:
        truth = ConditionTruth.UNKNOWN
    elif isinstance(condition_truth, bool):
        truth = ConditionTruth.TRUE if condition_truth else ConditionTruth.FALSE
    elif isinstance(condition_truth, ConditionTruth):
        truth = condition_truth
    else:
        truth = ConditionTruth(str(condition_truth))

    ccy = CurrencyCode(str(spec.currency))
    persp = perspective_party if perspective_party is not None else spec.payer
    persp_id = persp.party_id if isinstance(persp, PartyReference) else str(persp)
    nom_dir = CashFlowDirection.PAY if persp_id == spec.payer.party_id else CashFlowDirection.RECEIVE

    if truth is ConditionTruth.UNKNOWN:
        cond_amt = ConditionalAmount(
            currency=ccy,
            condition_expression=spec.condition_expression,
            if_true_amount=KnownAmount(value=abs(spec.if_true_amount), currency=ccy)
            if spec.if_true_amount is not None
            else None,
            if_false_amount=KnownAmount(value=abs(spec.if_false_amount), currency=ccy)
            if spec.if_false_amount is not None
            else ZeroAmount(currency=ccy, reason="condition_not_met"),
            outstanding_inputs=spec.outstanding_condition_inputs or (f"CONDITION:{spec.condition_expression}",),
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

    chosen_amount = spec.if_true_amount if truth is ConditionTruth.TRUE else spec.if_false_amount
    chosen_payoff = spec.if_true_payoff if truth is ConditionTruth.TRUE else spec.if_false_payoff

    if chosen_amount is None and chosen_payoff is None:
        return CashFlow(
            cashflow_id=CashFlowId(str(spec.cashflow_id)),
            instrument_id=InstrumentId(str(spec.instrument_id)),
            cashflow_type=spec.cashflow_type,
            amount=ZeroAmount(
                currency=ccy,
                reason=f"condition_not_met:{spec.condition_expression}",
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

    if chosen_amount is not None:
        return build_fixed_cashflow(
            FixedCashFlowSpec(
                cashflow_id=spec.cashflow_id,
                instrument_id=spec.instrument_id,
                currency=ccy,
                payer=spec.payer,
                receiver=spec.receiver,
                payment_date=spec.payment_date,
                fixed_amount=chosen_amount,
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

    assert chosen_payoff is not None
    ctx = payoff_context if payoff_context is not None else build_payoff_context_from_inputs(observations=observations)
    res = chosen_payoff.evaluate(ctx)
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

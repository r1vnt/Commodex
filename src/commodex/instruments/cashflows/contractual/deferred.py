"""Deferred contractual payments separating determination date from deferred payment date."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from typing import Any

from ....core.calendar import business_days as bd
from ...payoffs.base import PayoffProtocol
from ...payoffs.context import PayoffContext
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..enums import CashFlowType, CustomCashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from ..resolution import build_payoff_context_from_inputs, resolve_payoff_result_to_cashflow
from ..schedules.base import PaymentConventionKind, PaymentTrigger, TriggerEventDates
from ..schedules.payment_dates import PaymentDateRule, determine_payment_date
from ..schedules.payment_lags import PaymentLag
from .fixed import FixedCashFlowSpec, build_fixed_cashflow

__all__ = (
    "DeferredCashFlowSpec",
    "build_deferred_cashflow",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DeferredCashFlowSpec:
    """Contractual obligation determined on ``determination_date`` and payable on a deferred date."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    payer: PartyReference
    receiver: PartyReference
    determination_date: date | None = None
    deferred_payment_date: date | None = None
    trigger: PaymentTrigger | None = None
    deferral_lag: PaymentLag | None = None
    fixed_amount: Decimal | None = None
    payoff: PayoffProtocol | None = None
    cashflow_type: CashFlowType | CustomCashFlowType = CashFlowType.DEFERRED
    economic_purpose: EconomicPurpose | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        if (self.fixed_amount is None) == (self.payoff is None):
            raise ValueError("DeferredCashFlowSpec requires exactly one of fixed_amount or payoff")
        if self.fixed_amount is not None:
            object.__setattr__(self, "fixed_amount", _exact_decimal(self.fixed_amount, "fixed_amount"))
        if self.trigger is not None and not isinstance(self.trigger, PaymentTrigger):
            object.__setattr__(self, "trigger", PaymentTrigger(str(self.trigger)))


def build_deferred_cashflow(
    spec: DeferredCashFlowSpec,
    *,
    payoff_context: PayoffContext | None = None,
    observations: Mapping[str, Any] | None = None,
    trigger_dates: TriggerEventDates | Mapping[PaymentTrigger, date | None] | None = None,
    calendar: bd.BusinessDayCalendar | None = None,
    trading_calendar: Any = None,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Build a deferred payment :class:`CashFlow` preserving both determination and deferred payment dates."""
    if not isinstance(spec, DeferredCashFlowSpec):
        raise TypeError(f"Expected DeferredCashFlowSpec, got {type(spec).__name__}")

    p_date = spec.deferred_payment_date
    unadj_date: date | None = p_date
    if p_date is None and spec.trigger is not None:
        resolved = determine_payment_date(
            PaymentDateRule(
                trigger=spec.trigger,
                convention=PaymentConventionKind.DEFERRED,
                lag=spec.deferral_lag or PaymentLag.calendar_days(30),
            ),
            trigger_dates=trigger_dates or {},
            calendar=calendar,
            trading_calendar=trading_calendar,
        )
        unadj_date = resolved.unadjusted_date
        p_date = resolved.adjusted_date

    meta = replace(
        spec.metadata,
        original_payment_date=spec.metadata.original_payment_date or unadj_date,
        adjusted_payment_date=spec.metadata.adjusted_payment_date or p_date,
    )

    if spec.fixed_amount is not None:
        return build_fixed_cashflow(
            FixedCashFlowSpec(
                cashflow_id=spec.cashflow_id,
                instrument_id=spec.instrument_id,
                currency=spec.currency,
                payer=spec.payer,
                receiver=spec.receiver,
                payment_date=p_date,
                determination_date=spec.determination_date,
                fixed_amount=spec.fixed_amount,
                cashflow_type=spec.cashflow_type,
                economic_purpose=spec.economic_purpose,
                leg_id=spec.leg_id,
                obligation_id=spec.obligation_id,
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
                metadata=meta,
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
        currency=spec.currency,
        payment_date=p_date,
        nominal_payer=spec.payer,
        nominal_receiver=spec.receiver,
        perspective_party=perspective_party,
        determination_date=spec.determination_date,
        leg_id=spec.leg_id,
        obligation_id=spec.obligation_id,
        economic_purpose=spec.economic_purpose,
        precision_policy=spec.precision_policy,
        provenance=spec.provenance,
        metadata=meta,
        known_inputs=observations,
    )

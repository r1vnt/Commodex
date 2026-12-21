"""Initial contractual consideration cashflows (upfront fees, signing deposits, swap upfronts)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from ....core.calendar import business_days as bd
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..enums import CashFlowType, CustomCashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from ..schedules.base import PaymentConventionKind, PaymentTrigger, TriggerEventDates
from ..schedules.payment_dates import PaymentDateRule, determine_payment_date
from ..schedules.payment_lags import PaymentLag
from .fixed import FixedCashFlowSpec, build_fixed_cashflow

__all__ = (
    "UpfrontCashFlowSpec",
    "build_upfront_cashflow",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class UpfrontCashFlowSpec:
    """Initial contractual consideration anchored to trade/effective date or explicit payment date."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    payer: PartyReference
    receiver: PartyReference
    amount: Decimal
    payment_date: date | None = None
    trigger: PaymentTrigger = PaymentTrigger.TRADE_DATE
    payment_lag: PaymentLag = field(default_factory=lambda: PaymentLag.business_days(2))
    cashflow_type: CashFlowType | CustomCashFlowType = CashFlowType.UPFRONT
    economic_purpose: EconomicPurpose | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        object.__setattr__(self, "amount", _exact_decimal(self.amount, "amount"))
        trig = self.trigger if isinstance(self.trigger, PaymentTrigger) else PaymentTrigger(str(self.trigger))
        object.__setattr__(self, "trigger", trig)


def build_upfront_cashflow(
    spec: UpfrontCashFlowSpec,
    *,
    trigger_dates: TriggerEventDates | Mapping[PaymentTrigger, date | None] | None = None,
    calendar: bd.BusinessDayCalendar | None = None,
    trading_calendar: Any = None,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Build an upfront consideration :class:`CashFlow` with resolved or trigger-pending payment date."""
    if not isinstance(spec, UpfrontCashFlowSpec):
        raise TypeError(f"Expected UpfrontCashFlowSpec, got {type(spec).__name__}")
    p_date = spec.payment_date
    if p_date is None and trigger_dates is not None:
        resolved = determine_payment_date(
            PaymentDateRule(trigger=spec.trigger, convention=PaymentConventionKind.IN_ADVANCE, lag=spec.payment_lag),
            trigger_dates=trigger_dates,
            calendar=calendar,
            trading_calendar=trading_calendar,
        )
        p_date = resolved.adjusted_date

    fixed_spec = FixedCashFlowSpec(
        cashflow_id=spec.cashflow_id,
        instrument_id=spec.instrument_id,
        currency=spec.currency,
        payer=spec.payer,
        receiver=spec.receiver,
        payment_date=p_date,
        fixed_amount=spec.amount,
        cashflow_type=spec.cashflow_type,
        economic_purpose=spec.economic_purpose,
        leg_id=spec.leg_id,
        obligation_id=spec.obligation_id,
        precision_policy=spec.precision_policy,
        provenance=spec.provenance,
        metadata=spec.metadata,
    )
    return build_fixed_cashflow(fixed_spec, perspective_party=perspective_party)

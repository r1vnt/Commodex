"""Cashflow scheduling package backed by ``commodex.core.calendar`` and ``commodex.core.conventions``."""

from __future__ import annotations

from .accrual_periods import AccrualPeriodEntry, generate_accrual_periods
from .amortisation import AmortisationMethod, AmortisationPeriod, generate_amortisation_schedule
from .base import (
    CashFlowSchedule,
    PaymentConventionKind,
    PaymentTrigger,
    ScheduleDateBundle,
    ScheduledCashFlowEntry,
    TriggerEventDates,
)
from .frequencies import FrequencySpec, ScheduleFrequency, advance_by_frequency, generate_unadjusted_dates
from .instalments import (
    InstalmentSpec,
    ScheduledInstalment,
    equal_instalment_specs,
    split_into_instalments,
)
from .invoice_cycles import (
    InvoiceCycleEntry,
    InvoiceCycleFrequency,
    InvoiceCycleRule,
    generate_invoice_cycles,
)
from .irregular import IrregularPaymentSpec, build_irregular_schedule
from .payment_dates import (
    PaymentDateRule,
    ResolvedPaymentDate,
    adjust_payment_date,
    build_date_bundle,
    determine_payment_date,
)
from .payment_lags import PaymentLag, PaymentLagBasis, apply_payment_lag
from .settlement_windows import SettlementWindow, build_settlement_window
from .stubs import PeriodBoundary, StubRule, generate_stub_aware_periods

__all__ = (
    # base
    "PaymentTrigger",
    "PaymentConventionKind",
    "TriggerEventDates",
    "ScheduleDateBundle",
    "ScheduledCashFlowEntry",
    "CashFlowSchedule",
    # payment_lags
    "PaymentLagBasis",
    "PaymentLag",
    "apply_payment_lag",
    # payment_dates
    "PaymentDateRule",
    "ResolvedPaymentDate",
    "adjust_payment_date",
    "determine_payment_date",
    "build_date_bundle",
    # frequencies
    "ScheduleFrequency",
    "FrequencySpec",
    "advance_by_frequency",
    "generate_unadjusted_dates",
    # stubs
    "StubRule",
    "PeriodBoundary",
    "generate_stub_aware_periods",
    # accrual_periods
    "AccrualPeriodEntry",
    "generate_accrual_periods",
    # instalments
    "InstalmentSpec",
    "ScheduledInstalment",
    "equal_instalment_specs",
    "split_into_instalments",
    # amortisation
    "AmortisationMethod",
    "AmortisationPeriod",
    "generate_amortisation_schedule",
    # settlement_windows
    "SettlementWindow",
    "build_settlement_window",
    # invoice_cycles
    "InvoiceCycleFrequency",
    "InvoiceCycleRule",
    "InvoiceCycleEntry",
    "generate_invoice_cycles",
    # irregular
    "IrregularPaymentSpec",
    "build_irregular_schedule",
)

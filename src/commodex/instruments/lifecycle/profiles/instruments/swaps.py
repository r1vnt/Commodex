"""Commodity swap lifecycle profile (Sections 24.1 & 24.2)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ...settlement.types import SettlementMethod
from ..base import (
    DependencyRule,
    InstrumentLifecycleProfile,
    LifecyclePattern,
    TransitionRule,
)

__all__ = ("SWAP_LIFECYCLE_PROFILE",)

SWAP_LIFECYCLE_PROFILE = InstrumentLifecycleProfile(
    profile_id="PROFILE.INST.SWAP",
    instrument_family="swap",
    name="Commodity Swap",
    description="Recurring fixing and periodic cash settlement swap: Formation -> Recurring fixing -> Periodic settlement -> Maturity.",
    supported_settlement_methods=frozenset(
        {
            SettlementMethod.CASH,
            SettlementMethod.NET_CASH,
            SettlementMethod.GROSS_CASH,
            SettlementMethod.HYBRID,
        }
    ),
    event_categories=frozenset(
        {
            LifecycleEventCategory.CREATION,
            LifecycleEventCategory.PRICING,
            LifecycleEventCategory.FIXING,
            LifecycleEventCategory.PUBLICATION,
            LifecycleEventCategory.SETTLEMENT,
            LifecycleEventCategory.PAYMENT,
            LifecycleEventCategory.RECONCILIATION,
            LifecycleEventCategory.EXPIRY,
            LifecycleEventCategory.AMENDMENTS,
            LifecycleEventCategory.TERMINATION,
            LifecycleEventCategory.COMPLETION,
        }
    ),
    required_event_types=frozenset(
        {
            LifecycleEventType.CONTRACT_FORMATION,
            LifecycleEventType.FIXING,
            LifecycleEventType.CASH_SETTLEMENT,
            LifecycleEventType.PAYMENT_DUE,
            LifecycleEventType.MATURITY,
        }
    ),
    dependencies=(
        DependencyRule(LifecycleEventType.CONTRACT_FORMATION, LifecycleEventType.FIRST_FIXING),
        DependencyRule(LifecycleEventType.LAST_FIXING, LifecycleEventType.PRICE_DETERMINATION),
        DependencyRule(LifecycleEventType.PRICE_DETERMINATION, LifecycleEventType.CASH_SETTLEMENT),
        DependencyRule(LifecycleEventType.CASH_SETTLEMENT, LifecycleEventType.PAYMENT_DUE),
        DependencyRule(LifecycleEventType.PAYMENT_DUE, LifecycleEventType.DISCHARGE),
    ),
    permissible_transitions=(
        TransitionRule("created", "active", LifecycleEventType.CONTRACT_FORMATION),
        TransitionRule("active", "fixing_in_progress", LifecycleEventType.FIRST_FIXING),
        TransitionRule("fixing_in_progress", "settlement_pending", LifecycleEventType.PRICE_DETERMINATION),
        TransitionRule("settlement_pending", "active", LifecycleEventType.PAYMENT_RECEIVED),
        TransitionRule("settlement_pending", "completed", LifecycleEventType.MATURITY),
        TransitionRule("active", "terminated", LifecycleEventType.EARLY_TERMINATION),
    ),
    patterns=(
        LifecyclePattern(
            pattern_id="commodity_swap",
            name="Commodity Swap",
            stages=(
                LifecycleEventType.CONTRACT_FORMATION,
                LifecycleEventType.FIRST_FIXING,
                LifecycleEventType.FIXING,
                LifecycleEventType.LAST_FIXING,
                LifecycleEventType.PRICE_DETERMINATION,
                LifecycleEventType.CASH_SETTLEMENT,
                LifecycleEventType.PAYMENT_DUE,
                LifecycleEventType.MATURITY,
            ),
            description="Formation -> Recurring fixing -> Periodic settlement -> Maturity",
        ),
    ),
    supports_recurring_events=True,
    supports_physical_delivery=False,
    supports_cash_settlement=True,
)

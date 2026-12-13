"""Commodity basket lifecycle profile (Section 24.1)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ...settlement.types import SettlementMethod
from ..base import (
    DependencyRule,
    InstrumentLifecycleProfile,
    LifecyclePattern,
    OperationalMilestoneSpec,
    TransitionRule,
)

__all__ = ("BASKET_LIFECYCLE_PROFILE",)

BASKET_LIFECYCLE_PROFILE = InstrumentLifecycleProfile(
    profile_id="PROFILE.INST.BASKET",
    instrument_family="basket",
    name="Commodity Basket",
    description="Weighted multi-commodity basket with component fixing, rebalancing, and cash/hybrid settlement.",
    supported_settlement_methods=frozenset(
        {
            SettlementMethod.CASH,
            SettlementMethod.NET_CASH,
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
            LifecycleEventCategory.EXPIRY,
            LifecycleEventCategory.AMENDMENTS,
            LifecycleEventCategory.TERMINATION,
            LifecycleEventCategory.COMPLETION,
        }
    ),
    required_event_types=frozenset(
        {
            LifecycleEventType.CONTRACT_FORMATION,
            LifecycleEventType.PRICE_DETERMINATION,
            LifecycleEventType.FINAL_SETTLEMENT,
        }
    ),
    dependencies=(
        DependencyRule(LifecycleEventType.LAST_FIXING, LifecycleEventType.PRICE_DETERMINATION),
        DependencyRule(LifecycleEventType.PRICE_DETERMINATION, LifecycleEventType.FINAL_SETTLEMENT),
    ),
    permissible_transitions=(
        TransitionRule("created", "active", LifecycleEventType.CONTRACT_FORMATION),
        TransitionRule("active", "fixing_in_progress", LifecycleEventType.FIRST_FIXING),
        TransitionRule("fixing_in_progress", "settling", LifecycleEventType.FINAL_SETTLEMENT),
        TransitionRule("settling", "completed", LifecycleEventType.COMPLETION),
    ),
    operational_milestones=(
        OperationalMilestoneSpec(
            milestone_code="basket_rebalancing",
            category=LifecycleEventCategory.AMENDMENTS,
            mapped_event_type=LifecycleEventType.AMENDMENT,
            description="Scheduled basket component weight rebalancing event",
        ),
    ),
    patterns=(
        LifecyclePattern(
            pattern_id="commodity_basket",
            name="Commodity Basket",
            stages=(
                LifecycleEventType.CONTRACT_FORMATION,
                LifecycleEventType.FIRST_FIXING,
                LifecycleEventType.LAST_FIXING,
                LifecycleEventType.PRICE_DETERMINATION,
                LifecycleEventType.FINAL_SETTLEMENT,
                LifecycleEventType.PAYMENT_DUE,
            ),
            description="Formation -> Component fixings/rebalancing -> Price determination -> Settlement",
        ),
    ),
    supports_recurring_events=True,
    supports_physical_delivery=False,
    supports_cash_settlement=True,
)

"""Maritime freight commodity lifecycle profile (Sections 24.2 & 24.3)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ..base import (
    CommodityLifecycleProfile,
    DependencyRule,
    LifecyclePattern,
    OperationalMilestoneSpec,
)

__all__ = ("FREIGHT_LIFECYCLE_PROFILE",)

FREIGHT_LIFECYCLE_PROFILE = CommodityLifecycleProfile(
    profile_id="PROFILE.COMM.FREIGHT",
    commodity_sector="freight",
    commodity_group="freight",
    name="Freight & Shipping",
    description="Physical charter and FFA lifecycle: laycan, voyage/service milestones, assessment periods, and cash settlement.",
    event_categories=frozenset(
        {
            LifecycleEventCategory.TRADING,
            LifecycleEventCategory.NOTICES,
            LifecycleEventCategory.DELIVERY,
            LifecycleEventCategory.PRICING,
            LifecycleEventCategory.FIXING,
            LifecycleEventCategory.PUBLICATION,
            LifecycleEventCategory.SETTLEMENT,
            LifecycleEventCategory.INVOICING,
            LifecycleEventCategory.PAYMENT,
            LifecycleEventCategory.RECONCILIATION,
        }
    ),
    dependencies=(
        DependencyRule(LifecycleEventType.FIRST_FIXING, LifecycleEventType.LAST_FIXING, required=False),
        DependencyRule(LifecycleEventType.LAST_FIXING, LifecycleEventType.FINAL_SETTLEMENT, required=False),
    ),
    operational_milestones=(
        OperationalMilestoneSpec(
            milestone_code="laycan_window",
            category=LifecycleEventCategory.DELIVERY,
            mapped_event_type=LifecycleEventType.FIRST_DELIVERY,
            description="Agreed laydays/cancelling (laycan) vessel presentation window",
        ),
        OperationalMilestoneSpec(
            milestone_code="notice_of_readiness",
            category=LifecycleEventCategory.NOTICES,
            mapped_event_type=LifecycleEventType.DELIVERY_NOTICE,
            description="Vessel Notice of Readiness (NOR) commencing laytime calculation",
        ),
        OperationalMilestoneSpec(
            milestone_code="voyage_completion",
            category=LifecycleEventCategory.DELIVERY,
            mapped_event_type=LifecycleEventType.DELIVERY_END,
            description="Completion of charter voyage or time-charter redelivery milestone",
        ),
    ),
    patterns=(
        LifecyclePattern(
            pattern_id="freight_derivative",
            name="Freight Derivative (FFA)",
            stages=(
                LifecycleEventType.FIRST_TRADE,
                LifecycleEventType.FIRST_FIXING,
                LifecycleEventType.FIXING,
                LifecycleEventType.LAST_FIXING,
                LifecycleEventType.PRICE_DETERMINATION,
                LifecycleEventType.FINAL_SETTLEMENT,
            ),
            description="Trading -> Assessment period -> Final fixing -> Settlement",
            is_default=False,
        ),
    ),
    supports_recurring_events=True,
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

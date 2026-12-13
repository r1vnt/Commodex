"""Agricultural commodities lifecycle profile (Section 24.3)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ..base import (
    CommodityLifecycleProfile,
    DependencyRule,
    OperationalMilestoneSpec,
)

__all__ = ("AGRICULTURE_LIFECYCLE_PROFILE",)

AGRICULTURE_LIFECYCLE_PROFILE = CommodityLifecycleProfile(
    profile_id="PROFILE.COMM.AGRICULTURE",
    commodity_sector="agriculture",
    commodity_group="agriculture",
    name="Agriculture",
    description="Grains, oilseeds, softs, livestock, and dairy lifecycle: delivery notices, inspection, grades, and warehouse receipts.",
    event_categories=frozenset(
        {
            LifecycleEventCategory.NOTICES,
            LifecycleEventCategory.DELIVERY,
            LifecycleEventCategory.PRICING,
            LifecycleEventCategory.FIXING,
            LifecycleEventCategory.SETTLEMENT,
            LifecycleEventCategory.INVOICING,
            LifecycleEventCategory.PAYMENT,
            LifecycleEventCategory.RECONCILIATION,
        }
    ),
    dependencies=(
        DependencyRule(LifecycleEventType.FIRST_NOTICE, LifecycleEventType.DELIVERY_NOTICE, required=False),
        DependencyRule(LifecycleEventType.DELIVERY_NOTICE, LifecycleEventType.FIRST_DELIVERY, required=False),
    ),
    operational_milestones=(
        OperationalMilestoneSpec(
            milestone_code="agricultural_grading_inspection",
            category=LifecycleEventCategory.RECONCILIATION,
            mapped_event_type=LifecycleEventType.QUALITY_RECONCILIATION,
            description="Official moisture, protein, foreign material, test weight, and phytosanitary inspection",
        ),
        OperationalMilestoneSpec(
            milestone_code="warehouse_receipt_transfer",
            category=LifecycleEventCategory.DELIVERY,
            mapped_event_type=LifecycleEventType.PHYSICAL_SETTLEMENT,
            description="Transfer of eligible warehouse receipt or shipping certificate",
        ),
    ),
    supports_provisional_pricing=True,
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

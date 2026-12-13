"""Refined petroleum products commodity lifecycle profile (Section 24.3)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ..base import (
    CommodityLifecycleProfile,
    OperationalMilestoneSpec,
)

__all__ = ("REFINED_PRODUCTS_LIFECYCLE_PROFILE",)

REFINED_PRODUCTS_LIFECYCLE_PROFILE = CommodityLifecycleProfile(
    profile_id="PROFILE.COMM.REFINED_PRODUCTS",
    commodity_sector="energy",
    commodity_group="oil",
    name="Refined Products",
    description="Gasoline, diesel, jet fuel, and fuel oil lifecycle: terminal/barge/vessel loading, spec inspection, and invoicing.",
    event_categories=frozenset(
        {
            LifecycleEventCategory.NOMINATIONS,
            LifecycleEventCategory.DELIVERY,
            LifecycleEventCategory.PRICING,
            LifecycleEventCategory.FIXING,
            LifecycleEventCategory.SETTLEMENT,
            LifecycleEventCategory.INVOICING,
            LifecycleEventCategory.PAYMENT,
            LifecycleEventCategory.RECONCILIATION,
        }
    ),
    operational_milestones=(
        OperationalMilestoneSpec(
            milestone_code="terminal_transfer",
            category=LifecycleEventCategory.DELIVERY,
            mapped_event_type=LifecycleEventType.DELIVERY_START,
            description="Tank-to-tank or rack terminal custody transfer",
        ),
        OperationalMilestoneSpec(
            milestone_code="cargo_loading",
            category=LifecycleEventCategory.DELIVERY,
            mapped_event_type=LifecycleEventType.DELIVERY_START,
            description="Barge or vessel refined product loading",
        ),
        OperationalMilestoneSpec(
            milestone_code="spec_conformity_inspection",
            category=LifecycleEventCategory.RECONCILIATION,
            mapped_event_type=LifecycleEventType.QUALITY_RECONCILIATION,
            description="Sulphur, flash point, octane/cetane specification inspection",
        ),
    ),
    supports_provisional_pricing=True,
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

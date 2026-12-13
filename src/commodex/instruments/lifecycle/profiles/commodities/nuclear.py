"""Nuclear fuel (uranium, conversion, enrichment) commodity lifecycle profile (Section 24.3)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ..base import (
    CommodityLifecycleProfile,
    OperationalMilestoneSpec,
)

__all__ = ("NUCLEAR_LIFECYCLE_PROFILE",)

NUCLEAR_LIFECYCLE_PROFILE = CommodityLifecycleProfile(
    profile_id="PROFILE.COMM.NUCLEAR",
    commodity_sector="energy",
    commodity_group="nuclear",
    name="Nuclear Fuel & Services",
    description="Uranium concentrates (U3O8), conversion, and enrichment (SWU): contract-specific material or book-transfer service delivery.",
    event_categories=frozenset(
        {
            LifecycleEventCategory.NOTICES,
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
            milestone_code="converter_book_transfer",
            category=LifecycleEventCategory.DELIVERY,
            mapped_event_type=LifecycleEventType.PHYSICAL_SETTLEMENT,
            description="Approved nuclear conversion/enrichment facility book transfer confirmation",
        ),
        OperationalMilestoneSpec(
            milestone_code="material_service_delivery",
            category=LifecycleEventCategory.DELIVERY,
            mapped_event_type=LifecycleEventType.DELIVERY_END,
            description="Contract-specific UF6/SWU/U3O8 material or enrichment service delivery milestone",
        ),
    ),
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

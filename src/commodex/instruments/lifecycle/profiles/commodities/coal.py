"""Thermal and coking coal commodity lifecycle profile (Section 24.3)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ..base import (
    CommodityLifecycleProfile,
    OperationalMilestoneSpec,
)

__all__ = ("COAL_LIFECYCLE_PROFILE",)

COAL_LIFECYCLE_PROFILE = CommodityLifecycleProfile(
    profile_id="PROFILE.COMM.COAL",
    commodity_sector="energy",
    commodity_group="coal",
    name="Coal",
    description="Bulk coal lifecycle: shipment scheduling, calorific/ash/moisture inspection, quality adjustment, and invoicing.",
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
            milestone_code="coal_cargo_loading",
            category=LifecycleEventCategory.DELIVERY,
            mapped_event_type=LifecycleEventType.DELIVERY_START,
            description="Dry-bulk port loading and weight draught survey",
        ),
        OperationalMilestoneSpec(
            milestone_code="calorific_quality_assay",
            category=LifecycleEventCategory.RECONCILIATION,
            mapped_event_type=LifecycleEventType.QUALITY_RECONCILIATION,
            description="Calorific value, ash, moisture, and sulphur assay confirmation",
        ),
    ),
    supports_provisional_pricing=True,
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

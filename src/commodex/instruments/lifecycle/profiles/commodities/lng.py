"""Liquefied Natural Gas (LNG) commodity lifecycle profile (Section 24.3)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ..base import (
    CommodityLifecycleProfile,
    DependencyRule,
    OperationalMilestoneSpec,
)

__all__ = ("LNG_LIFECYCLE_PROFILE",)

LNG_LIFECYCLE_PROFILE = CommodityLifecycleProfile(
    profile_id="PROFILE.COMM.LNG",
    commodity_sector="energy",
    commodity_group="lng",
    name="LNG",
    description="LNG cargo lifecycle: cargo delivery windows, terminal loading/discharge operations, and energy quantity confirmation.",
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
    dependencies=(
        DependencyRule(LifecycleEventType.DELIVERY_START, LifecycleEventType.DELIVERY_END, required=False),
        DependencyRule(LifecycleEventType.DELIVERY_END, LifecycleEventType.QUANTITY_RECONCILIATION, required=False),
    ),
    operational_milestones=(
        OperationalMilestoneSpec(
            milestone_code="cargo_delivery_window",
            category=LifecycleEventCategory.NOMINATIONS,
            mapped_event_type=LifecycleEventType.NOMINATION,
            description="Agreed LNG cargo arrival/loading window narrowing",
        ),
        OperationalMilestoneSpec(
            milestone_code="terminal_operations",
            category=LifecycleEventCategory.DELIVERY,
            mapped_event_type=LifecycleEventType.DELIVERY_START,
            description="Liquefaction loading or regasification terminal discharge operations",
        ),
        OperationalMilestoneSpec(
            milestone_code="energy_quantity_confirmation",
            category=LifecycleEventCategory.RECONCILIATION,
            mapped_event_type=LifecycleEventType.QUANTITY_RECONCILIATION,
            description="Volume, density, boil-off, and MMBtu energy content confirmation",
        ),
    ),
    supports_provisional_pricing=True,
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

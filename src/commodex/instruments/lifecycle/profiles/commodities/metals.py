"""Base, precious, and ferrous metals commodity lifecycle profile (Section 24.3)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ..base import (
    CommodityLifecycleProfile,
    DependencyRule,
    OperationalMilestoneSpec,
)

__all__ = ("METALS_LIFECYCLE_PROFILE",)

METALS_LIFECYCLE_PROFILE = CommodityLifecycleProfile(
    profile_id="PROFILE.COMM.METALS",
    commodity_sector="metals",
    commodity_group="metals",
    name="Metals",
    description="Industrial and precious metals lifecycle: daily/prompt dates, warehouse warrants, vault transfers, and title transfer.",
    event_categories=frozenset(
        {
            LifecycleEventCategory.NOTICES,
            LifecycleEventCategory.EXPIRY,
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
        DependencyRule(LifecycleEventType.PROMPT_DATE, LifecycleEventType.PHYSICAL_SETTLEMENT, required=False),
    ),
    operational_milestones=(
        OperationalMilestoneSpec(
            milestone_code="prompt_date_resolution",
            category=LifecycleEventCategory.EXPIRY,
            mapped_event_type=LifecycleEventType.PROMPT_DATE,
            description="Daily, 3-month, or substitute prompt-date maturity event (e.g. LME structure)",
        ),
        OperationalMilestoneSpec(
            milestone_code="warrant_transfer",
            category=LifecycleEventCategory.DELIVERY,
            mapped_event_type=LifecycleEventType.PHYSICAL_SETTLEMENT,
            description="Approved warehouse warrant or bullion vault account entitlement transfer",
        ),
        OperationalMilestoneSpec(
            milestone_code="metal_title_transfer",
            category=LifecycleEventCategory.DELIVERY,
            mapped_event_type=LifecycleEventType.DELIVERY_END,
            description="Contractual title transfer at approved warehouse or vault",
        ),
    ),
    supports_provisional_pricing=True,
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

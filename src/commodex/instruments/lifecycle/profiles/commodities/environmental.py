"""Environmental and carbon markets commodity lifecycle profile (Sections 24.2 & 24.3)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ..base import (
    CommodityLifecycleProfile,
    DependencyRule,
    LifecyclePattern,
    OperationalMilestoneSpec,
)

__all__ = ("ENVIRONMENTAL_LIFECYCLE_PROFILE",)

ENVIRONMENTAL_LIFECYCLE_PROFILE = CommodityLifecycleProfile(
    profile_id="PROFILE.COMM.ENVIRONMENTAL",
    commodity_sector="environmental",
    commodity_group="environmental",
    name="Environmental & Carbon",
    description="Carbon allowances, offsets, and RECs: registry transfer, scheme eligibility, surrender/retirement, and settlement.",
    event_categories=frozenset(
        {
            LifecycleEventCategory.NOTICES,
            LifecycleEventCategory.DELIVERY,
            LifecycleEventCategory.SETTLEMENT,
            LifecycleEventCategory.INVOICING,
            LifecycleEventCategory.PAYMENT,
            LifecycleEventCategory.COMPLETION,
        }
    ),
    dependencies=(
        DependencyRule(LifecycleEventType.DELIVERY_NOTICE, LifecycleEventType.PHYSICAL_SETTLEMENT, required=False),
    ),
    operational_milestones=(
        OperationalMilestoneSpec(
            milestone_code="registry_transfer",
            category=LifecycleEventCategory.DELIVERY,
            mapped_event_type=LifecycleEventType.PHYSICAL_SETTLEMENT,
            description="Transfer of carbon allowances or certificates between registry accounts",
        ),
        OperationalMilestoneSpec(
            milestone_code="scheme_eligibility_verification",
            category=LifecycleEventCategory.RECONCILIATION,
            mapped_event_type=LifecycleEventType.QUALITY_RECONCILIATION,
            description="Verification of vintage, methodology, and compliance scheme eligibility",
        ),
        OperationalMilestoneSpec(
            milestone_code="compliance_surrender",
            category=LifecycleEventCategory.COMPLETION,
            mapped_event_type=LifecycleEventType.DISCHARGE,
            description="Regulatory compliance surrender or voluntary offset retirement",
        ),
    ),
    patterns=(
        LifecyclePattern(
            pattern_id="environmental_registry_transfer",
            name="Carbon / Environmental Entitlement",
            stages=(
                LifecycleEventType.CONTRACT_FORMATION,
                LifecycleEventType.DELIVERY_NOTICE,
                LifecycleEventType.PHYSICAL_SETTLEMENT,
                LifecycleEventType.FINAL_SETTLEMENT,
                LifecycleEventType.DISCHARGE,
            ),
            description="Contract -> Transfer instruction -> Registry confirmation -> Settlement",
            is_default=False,
        ),
    ),
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

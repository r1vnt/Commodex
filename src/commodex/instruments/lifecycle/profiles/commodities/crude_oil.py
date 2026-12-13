"""Crude oil commodity lifecycle profile (Section 24.3)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ..base import (
    CommodityLifecycleProfile,
    DependencyRule,
    OperationalMilestoneSpec,
)

__all__ = ("CRUDE_OIL_LIFECYCLE_PROFILE",)

CRUDE_OIL_LIFECYCLE_PROFILE = CommodityLifecycleProfile(
    profile_id="PROFILE.COMM.CRUDE_OIL",
    commodity_sector="energy",
    commodity_group="oil",
    name="Crude Oil",
    description="Crude oil lifecycle support: pipeline transfer, cargo loading, bill-of-lading pricing, and delivery election (EFP/cash).",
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
        DependencyRule(LifecycleEventType.NOMINATION, LifecycleEventType.DELIVERY_START, required=False),
        DependencyRule(LifecycleEventType.DELIVERY_END, LifecycleEventType.QUANTITY_RECONCILIATION, required=False),
    ),
    operational_milestones=(
        OperationalMilestoneSpec(
            milestone_code="pipeline_transfer",
            category=LifecycleEventCategory.DELIVERY,
            mapped_event_type=LifecycleEventType.DELIVERY_START,
            description="Pipeline custody and batch transfer at hub/terminal",
        ),
        OperationalMilestoneSpec(
            milestone_code="cargo_loading",
            category=LifecycleEventCategory.DELIVERY,
            mapped_event_type=LifecycleEventType.DELIVERY_START,
            description="Marine vessel cargo loading and bill-of-lading issuance",
        ),
        OperationalMilestoneSpec(
            milestone_code="delivery_election",
            category=LifecycleEventCategory.NOTICES,
            mapped_event_type=LifecycleEventType.DELIVERY_NOTICE,
            description="Contractual delivery election (e.g. EFP physical delivery vs cash index settlement)",
        ),
        OperationalMilestoneSpec(
            milestone_code="api_sulphur_assay",
            category=LifecycleEventCategory.RECONCILIATION,
            mapped_event_type=LifecycleEventType.QUALITY_RECONCILIATION,
            description="Crude gravity/sulphur quality inspection and differential confirmation",
        ),
    ),
    supports_provisional_pricing=True,
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

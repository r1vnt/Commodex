"""Mineral concentrates commodity lifecycle profile (Sections 24.2 & 24.3)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ..base import (
    CommodityLifecycleProfile,
    DependencyRule,
    LifecyclePattern,
    OperationalMilestoneSpec,
)

__all__ = ("CONCENTRATES_LIFECYCLE_PROFILE",)

CONCENTRATES_LIFECYCLE_PROFILE = CommodityLifecycleProfile(
    profile_id="PROFILE.COMM.CONCENTRATES",
    commodity_sector="metals",
    commodity_group="concentrates",
    name="Mineral Concentrates",
    description="Copper/zinc/lead/iron concentrates lifecycle: shipment, provisional assay/price, final/umpire assay, and true-up.",
    event_categories=frozenset(
        {
            LifecycleEventCategory.DELIVERY,
            LifecycleEventCategory.PRICING,
            LifecycleEventCategory.FIXING,
            LifecycleEventCategory.INVOICING,
            LifecycleEventCategory.SETTLEMENT,
            LifecycleEventCategory.PAYMENT,
            LifecycleEventCategory.RECONCILIATION,
        }
    ),
    dependencies=(
        DependencyRule(LifecycleEventType.DELIVERY_START, LifecycleEventType.PROVISIONAL_INVOICE, required=False),
        DependencyRule(LifecycleEventType.PROVISIONAL_INVOICE, LifecycleEventType.QUALITY_RECONCILIATION, required=False),
        DependencyRule(LifecycleEventType.QUALITY_RECONCILIATION, LifecycleEventType.FINAL_INVOICE, required=False),
        DependencyRule(LifecycleEventType.FINAL_INVOICE, LifecycleEventType.TRUE_UP, required=False),
    ),
    operational_milestones=(
        OperationalMilestoneSpec(
            milestone_code="provisional_assay_and_weight",
            category=LifecycleEventCategory.INVOICING,
            mapped_event_type=LifecycleEventType.PROVISIONAL_INVOICE,
            description="Provisional wet/dry weight, moisture, metal grade assay, and provisional invoice",
        ),
        OperationalMilestoneSpec(
            milestone_code="final_umpire_assay",
            category=LifecycleEventCategory.RECONCILIATION,
            mapped_event_type=LifecycleEventType.QUALITY_RECONCILIATION,
            description="Final agreed or umpire laboratory assay confirming payable metal content",
        ),
        OperationalMilestoneSpec(
            milestone_code="concentrate_true_up",
            category=LifecycleEventCategory.RECONCILIATION,
            mapped_event_type=LifecycleEventType.TRUE_UP,
            description="True-up settlement reconciling final assay & QP pricing against provisional payment",
        ),
    ),
    patterns=(
        LifecyclePattern(
            pattern_id="concentrate_shipment",
            name="Concentrate Contract",
            stages=(
                LifecycleEventType.DELIVERY_START,
                LifecycleEventType.PROVISIONAL_INVOICE,
                LifecycleEventType.QUALITY_RECONCILIATION,
                LifecycleEventType.LAST_FIXING,
                LifecycleEventType.FINAL_INVOICE,
                LifecycleEventType.TRUE_UP,
            ),
            description="Shipment -> Provisional assay/price -> Final assay -> True-up",
            is_default=False,
        ),
    ),
    supports_provisional_pricing=True,
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

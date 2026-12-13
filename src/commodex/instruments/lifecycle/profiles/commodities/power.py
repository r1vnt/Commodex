"""Electricity / Power commodity lifecycle profile (Sections 24.2 & 24.3)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ..base import (
    CommodityLifecycleProfile,
    DependencyRule,
    LifecyclePattern,
    OperationalMilestoneSpec,
)

__all__ = ("POWER_LIFECYCLE_PROFILE",)

POWER_LIFECYCLE_PROFILE = CommodityLifecycleProfile(
    profile_id="PROFILE.COMM.POWER",
    commodity_sector="energy",
    commodity_group="power",
    name="Electricity / Power",
    description="Power contract lifecycle: continuous interval delivery, DST-aware metering, reconciliation, and settlement.",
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
    dependencies=(
        DependencyRule(LifecycleEventType.DELIVERY_START, LifecycleEventType.DELIVERY_END, required=False),
        DependencyRule(LifecycleEventType.DELIVERY_END, LifecycleEventType.QUANTITY_RECONCILIATION, required=False),
        DependencyRule(LifecycleEventType.QUANTITY_RECONCILIATION, LifecycleEventType.FINAL_SETTLEMENT, required=False),
    ),
    operational_milestones=(
        OperationalMilestoneSpec(
            milestone_code="continuous_interval_delivery",
            category=LifecycleEventCategory.DELIVERY,
            mapped_event_type=LifecycleEventType.PARTIAL_DELIVERY,
            description="Hourly/half-hourly/quarter-hourly grid electricity delivery intervals",
        ),
        OperationalMilestoneSpec(
            milestone_code="grid_metering",
            category=LifecycleEventCategory.RECONCILIATION,
            mapped_event_type=LifecycleEventType.QUANTITY_RECONCILIATION,
            description="Externally supplied grid metering and settlement-period reconciliation",
        ),
        OperationalMilestoneSpec(
            milestone_code="power_gate_closure",
            category=LifecycleEventCategory.NOMINATIONS,
            mapped_event_type=LifecycleEventType.NOMINATION_DEADLINE,
            description="Day-ahead or intraday balancing gate closure",
        ),
    ),
    patterns=(
        LifecyclePattern(
            pattern_id="power_contract",
            name="Power Contract",
            stages=(
                LifecycleEventType.CONTRACT_FORMATION,
                LifecycleEventType.DELIVERY_START,
                LifecycleEventType.PARTIAL_DELIVERY,
                LifecycleEventType.DELIVERY_END,
                LifecycleEventType.QUANTITY_RECONCILIATION,
                LifecycleEventType.FINAL_SETTLEMENT,
            ),
            description="Contract -> Delivery intervals -> Metering -> Reconciliation -> Settlement",
            is_default=False,
        ),
    ),
    supports_recurring_events=True,
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

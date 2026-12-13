"""Natural gas commodity lifecycle profile (Sections 24.2 & 24.3)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ..base import (
    CommodityLifecycleProfile,
    DependencyRule,
    LifecyclePattern,
    OperationalMilestoneSpec,
)

__all__ = ("NATURAL_GAS_LIFECYCLE_PROFILE",)

NATURAL_GAS_LIFECYCLE_PROFILE = CommodityLifecycleProfile(
    profile_id="PROFILE.COMM.NATURAL_GAS",
    commodity_sector="energy",
    commodity_group="gas",
    name="Natural Gas",
    description="Natural gas lifecycle support: nominations, renominations, gate closure, allocations, and imbalance reconciliation.",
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
        DependencyRule(LifecycleEventType.NOMINATION_OPEN, LifecycleEventType.NOMINATION, required=False),
        DependencyRule(LifecycleEventType.NOMINATION, LifecycleEventType.DELIVERY_START, required=False),
        DependencyRule(LifecycleEventType.DELIVERY_END, LifecycleEventType.QUANTITY_RECONCILIATION, required=False),
    ),
    operational_milestones=(
        OperationalMilestoneSpec(
            milestone_code="gas_nomination",
            category=LifecycleEventCategory.NOMINATIONS,
            mapped_event_type=LifecycleEventType.NOMINATION,
            description="Gas-day initial shipper nomination",
        ),
        OperationalMilestoneSpec(
            milestone_code="gas_renomination",
            category=LifecycleEventCategory.NOMINATIONS,
            mapped_event_type=LifecycleEventType.RENOMINATION,
            description="Within-day or pre-gate-closure gas renomination",
        ),
        OperationalMilestoneSpec(
            milestone_code="tso_allocation",
            category=LifecycleEventCategory.RECONCILIATION,
            mapped_event_type=LifecycleEventType.QUANTITY_RECONCILIATION,
            description="Pipeline/TSO metered flow allocation to contractual party",
        ),
        OperationalMilestoneSpec(
            milestone_code="gas_imbalance",
            category=LifecycleEventCategory.RECONCILIATION,
            mapped_event_type=LifecycleEventType.TRUE_UP,
            description="Gas-day scheduled vs allocated imbalance evaluation and cash-out",
        ),
    ),
    patterns=(
        LifecyclePattern(
            pattern_id="gas_swing_flow",
            name="Gas Swing / Pipeline Flow",
            stages=(
                LifecycleEventType.CONTRACT_FORMATION,
                LifecycleEventType.NOMINATION_OPEN,
                LifecycleEventType.NOMINATION,
                LifecycleEventType.RENOMINATION,
                LifecycleEventType.DELIVERY_START,
                LifecycleEventType.QUANTITY_RECONCILIATION,
                LifecycleEventType.FINAL_INVOICE,
            ),
            description="Contract -> Recurring nominations -> Delivery -> Periodic reconciliation",
            is_default=False,
        ),
    ),
    supports_recurring_events=True,
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

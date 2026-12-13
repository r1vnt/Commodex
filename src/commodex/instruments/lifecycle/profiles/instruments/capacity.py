"""Transportation, pipeline, grid, and terminal capacity lifecycle profile (Section 24.1)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ...settlement.types import SettlementMethod
from ..base import (
    DependencyRule,
    InstrumentLifecycleProfile,
    LifecyclePattern,
    OperationalMilestoneSpec,
    TransitionRule,
)

__all__ = ("CAPACITY_LIFECYCLE_PROFILE",)

CAPACITY_LIFECYCLE_PROFILE = InstrumentLifecycleProfile(
    profile_id="PROFILE.INST.CAPACITY",
    instrument_family="capacity",
    name="Capacity Contract",
    description="Pipeline, grid interconnector, LNG regasification, or terminal capacity service agreement.",
    supported_settlement_methods=frozenset(
        {
            SettlementMethod.PHYSICAL,
            SettlementMethod.HYBRID,
            SettlementMethod.CASH,
        }
    ),
    event_categories=frozenset(
        {
            LifecycleEventCategory.CREATION,
            LifecycleEventCategory.NOMINATIONS,
            LifecycleEventCategory.DELIVERY,
            LifecycleEventCategory.RECONCILIATION,
            LifecycleEventCategory.INVOICING,
            LifecycleEventCategory.SETTLEMENT,
            LifecycleEventCategory.PAYMENT,
            LifecycleEventCategory.AMENDMENTS,
            LifecycleEventCategory.TERMINATION,
            LifecycleEventCategory.COMPLETION,
        }
    ),
    required_event_types=frozenset(
        {
            LifecycleEventType.CONTRACT_FORMATION,
            LifecycleEventType.NOMINATION,
            LifecycleEventType.QUANTITY_RECONCILIATION,
        }
    ),
    dependencies=(
        DependencyRule(LifecycleEventType.CONTRACT_FORMATION, LifecycleEventType.NOMINATION),
        DependencyRule(LifecycleEventType.NOMINATION, LifecycleEventType.QUANTITY_RECONCILIATION),
        DependencyRule(LifecycleEventType.QUANTITY_RECONCILIATION, LifecycleEventType.FINAL_INVOICE, required=False),
    ),
    permissible_transitions=(
        TransitionRule("created", "active", LifecycleEventType.CONTRACT_FORMATION),
        TransitionRule("active", "reconciling", LifecycleEventType.QUANTITY_RECONCILIATION),
        TransitionRule("reconciling", "active", LifecycleEventType.PAYMENT_RECEIVED),
        TransitionRule("active", "completed", LifecycleEventType.NATURAL_TERMINATION),
    ),
    operational_milestones=(
        OperationalMilestoneSpec(
            milestone_code="capacity_allocation",
            category=LifecycleEventCategory.RECONCILIATION,
            mapped_event_type=LifecycleEventType.QUANTITY_RECONCILIATION,
            description="Operator capacity utilisation and imbalance allocation event",
        ),
        OperationalMilestoneSpec(
            milestone_code="capacity_curtailment",
            category=LifecycleEventCategory.AMENDMENTS,
            mapped_event_type=LifecycleEventType.AMENDMENT,
            description="Operator interruption or curtailment of contracted capacity",
        ),
    ),
    patterns=(
        LifecyclePattern(
            pattern_id="capacity_service",
            name="Capacity Contract",
            stages=(
                LifecycleEventType.CONTRACT_FORMATION,
                LifecycleEventType.NOMINATION,
                LifecycleEventType.RENOMINATION,
                LifecycleEventType.QUANTITY_RECONCILIATION,
                LifecycleEventType.FINAL_INVOICE,
                LifecycleEventType.PAYMENT_DUE,
            ),
            description="Activation -> Recurring nominations -> Allocation/imbalance -> Invoicing -> Termination",
        ),
    ),
    supports_recurring_events=True,
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

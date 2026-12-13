"""Commodity storage contract lifecycle profile (Sections 24.1 & 24.2)."""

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

__all__ = ("STORAGE_LIFECYCLE_PROFILE",)

STORAGE_LIFECYCLE_PROFILE = InstrumentLifecycleProfile(
    profile_id="PROFILE.INST.STORAGE",
    instrument_family="storage",
    name="Storage Contract",
    description="Gas, oil, or metals storage agreement: Activation -> Injection/withdrawal events -> Charges -> Termination.",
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
            LifecycleEventCategory.INVOICING,
            LifecycleEventCategory.SETTLEMENT,
            LifecycleEventCategory.PAYMENT,
            LifecycleEventCategory.RECONCILIATION,
            LifecycleEventCategory.AMENDMENTS,
            LifecycleEventCategory.TERMINATION,
            LifecycleEventCategory.COMPLETION,
        }
    ),
    required_event_types=frozenset(
        {
            LifecycleEventType.CONTRACT_FORMATION,
            LifecycleEventType.NATURAL_TERMINATION,
        }
    ),
    dependencies=(
        DependencyRule(LifecycleEventType.CONTRACT_FORMATION, LifecycleEventType.NOMINATION, required=False),
        DependencyRule(LifecycleEventType.FINAL_INVOICE, LifecycleEventType.PAYMENT_DUE, required=False),
    ),
    permissible_transitions=(
        TransitionRule("created", "active", LifecycleEventType.CONTRACT_FORMATION),
        TransitionRule("active", "terminating", LifecycleEventType.NATURAL_TERMINATION),
        TransitionRule("active", "terminating", LifecycleEventType.EARLY_TERMINATION),
        TransitionRule("terminating", "completed", LifecycleEventType.DISCHARGE),
    ),
    operational_milestones=(
        OperationalMilestoneSpec(
            milestone_code="storage_injection",
            category=LifecycleEventCategory.DELIVERY,
            mapped_event_type=LifecycleEventType.PARTIAL_DELIVERY,
            description="Physical commodity injection into storage facility",
        ),
        OperationalMilestoneSpec(
            milestone_code="storage_withdrawal",
            category=LifecycleEventCategory.DELIVERY,
            mapped_event_type=LifecycleEventType.PARTIAL_DELIVERY,
            description="Physical commodity withdrawal from storage facility",
        ),
        OperationalMilestoneSpec(
            milestone_code="storage_charges",
            category=LifecycleEventCategory.INVOICING,
            mapped_event_type=LifecycleEventType.FINAL_INVOICE,
            description="Periodic storage capacity, injection, and withdrawal fee invoicing",
        ),
    ),
    patterns=(
        LifecyclePattern(
            pattern_id="storage_contract",
            name="Storage Contract",
            stages=(
                LifecycleEventType.CONTRACT_FORMATION,
                LifecycleEventType.NOMINATION,
                LifecycleEventType.PARTIAL_DELIVERY,
                LifecycleEventType.FINAL_INVOICE,
                LifecycleEventType.PAYMENT_DUE,
                LifecycleEventType.NATURAL_TERMINATION,
            ),
            description="Activation -> Injection/withdrawal events -> Charges -> Termination",
        ),
    ),
    supports_recurring_events=True,
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

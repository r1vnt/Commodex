"""Structured commodity instrument lifecycle profile (Section 24.1)."""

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

__all__ = ("STRUCTURED_LIFECYCLE_PROFILE",)

STRUCTURED_LIFECYCLE_PROFILE = InstrumentLifecycleProfile(
    profile_id="PROFILE.INST.STRUCTURED",
    instrument_family="structured",
    name="Structured Commodity Instrument",
    description="Commodity-linked note, barrier/autocallable, or bespoke multi-stage contractual structure.",
    supported_settlement_methods=frozenset(
        {
            SettlementMethod.CASH,
            SettlementMethod.PHYSICAL,
            SettlementMethod.HYBRID,
            SettlementMethod.OPTIONAL,
            SettlementMethod.IN_KIND,
        }
    ),
    event_categories=frozenset(
        {
            LifecycleEventCategory.CREATION,
            LifecycleEventCategory.PRICING,
            LifecycleEventCategory.FIXING,
            LifecycleEventCategory.PUBLICATION,
            LifecycleEventCategory.EXERCISE,
            LifecycleEventCategory.EXPIRY,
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
            LifecycleEventType.PRICE_DETERMINATION,
            LifecycleEventType.FINAL_SETTLEMENT,
        }
    ),
    dependencies=(
        DependencyRule(LifecycleEventType.CONTRACT_FORMATION, LifecycleEventType.PRICE_DETERMINATION),
        DependencyRule(LifecycleEventType.PRICE_DETERMINATION, LifecycleEventType.FINAL_SETTLEMENT),
    ),
    permissible_transitions=(
        TransitionRule("created", "active", LifecycleEventType.CONTRACT_FORMATION),
        TransitionRule("active", "early_terminated", LifecycleEventType.EARLY_TERMINATION),
        TransitionRule("active", "settling", LifecycleEventType.FINAL_SETTLEMENT),
        TransitionRule("early_terminated", "settling", LifecycleEventType.FINAL_SETTLEMENT),
        TransitionRule("settling", "completed", LifecycleEventType.COMPLETION),
    ),
    operational_milestones=(
        OperationalMilestoneSpec(
            milestone_code="barrier_observation",
            category=LifecycleEventCategory.FIXING,
            mapped_event_type=LifecycleEventType.FIXING,
            description="Externally evaluated contractual barrier or autocall observation event",
        ),
    ),
    patterns=(
        LifecyclePattern(
            pattern_id="structured_redemption",
            name="Structured Commodity Redemption",
            stages=(
                LifecycleEventType.CONTRACT_FORMATION,
                LifecycleEventType.FIXING,
                LifecycleEventType.PRICE_DETERMINATION,
                LifecycleEventType.MATURITY,
                LifecycleEventType.FINAL_SETTLEMENT,
                LifecycleEventType.PAYMENT_DUE,
            ),
            description="Formation -> Observations/triggers -> Price determination -> Redemption",
        ),
    ),
    supports_recurring_events=True,
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

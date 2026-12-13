"""Multi-leg commodity spread lifecycle profile (Section 24.1)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ...settlement.types import SettlementMethod
from ..base import (
    DependencyRule,
    InstrumentLifecycleProfile,
    LifecyclePattern,
    TransitionRule,
)

__all__ = ("SPREAD_LIFECYCLE_PROFILE",)

SPREAD_LIFECYCLE_PROFILE = InstrumentLifecycleProfile(
    profile_id="PROFILE.INST.SPREAD",
    instrument_family="spread",
    name="Commodity Spread",
    description="Multi-leg calendar, location, quality, or crack/spark spread supporting partial leg continuation.",
    supported_settlement_methods=frozenset(
        {
            SettlementMethod.CASH,
            SettlementMethod.PHYSICAL,
            SettlementMethod.HYBRID,
            SettlementMethod.NET_CASH,
        }
    ),
    event_categories=frozenset(
        {
            LifecycleEventCategory.CREATION,
            LifecycleEventCategory.LISTING,
            LifecycleEventCategory.TRADING,
            LifecycleEventCategory.EXPIRY,
            LifecycleEventCategory.PRICING,
            LifecycleEventCategory.FIXING,
            LifecycleEventCategory.DELIVERY,
            LifecycleEventCategory.SETTLEMENT,
            LifecycleEventCategory.PAYMENT,
            LifecycleEventCategory.AMENDMENTS,
            LifecycleEventCategory.TERMINATION,
            LifecycleEventCategory.COMPLETION,
        }
    ),
    required_event_types=frozenset(
        {
            LifecycleEventType.EXPIRY,
            LifecycleEventType.FINAL_SETTLEMENT,
        }
    ),
    dependencies=(
        DependencyRule(LifecycleEventType.EXPIRY, LifecycleEventType.FINAL_SETTLEMENT),
    ),
    permissible_transitions=(
        TransitionRule("created", "active", LifecycleEventType.CONTRACT_FORMATION),
        TransitionRule("active", "partially_matured", LifecycleEventType.EXPIRY),
        TransitionRule("partially_matured", "settling", LifecycleEventType.FINAL_SETTLEMENT),
        TransitionRule("settling", "completed", LifecycleEventType.COMPLETION),
    ),
    patterns=(
        LifecyclePattern(
            pattern_id="multi_leg_spread",
            name="Multi-Leg Spread",
            stages=(
                LifecycleEventType.CONTRACT_FORMATION,
                LifecycleEventType.FIRST_FIXING,
                LifecycleEventType.LAST_FIXING,
                LifecycleEventType.EXPIRY,
                LifecycleEventType.FINAL_SETTLEMENT,
                LifecycleEventType.COMPLETION,
            ),
            description="Formation -> Leg fixings -> Leg expiry / partial continuation -> Final settlement",
        ),
    ),
    supports_recurring_events=True,
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

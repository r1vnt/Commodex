"""Commodity and futures option lifecycle profile (Sections 24.1 & 24.2)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ...settlement.types import SettlementMethod
from ..base import (
    DependencyRule,
    InstrumentLifecycleProfile,
    LifecyclePattern,
    TransitionRule,
)

__all__ = ("OPTION_LIFECYCLE_PROFILE",)

OPTION_LIFECYCLE_PROFILE = InstrumentLifecycleProfile(
    profile_id="PROFILE.INST.OPTION",
    instrument_family="option",
    name="Commodity Option",
    description="Listed or OTC option: Listing/Formation -> Trading -> Exercise/lapse -> Applicable outcome.",
    supported_settlement_methods=frozenset(
        {
            SettlementMethod.CASH,
            SettlementMethod.PHYSICAL,
            SettlementMethod.OPTIONAL,
            SettlementMethod.HYBRID,
        }
    ),
    event_categories=frozenset(
        {
            LifecycleEventCategory.CREATION,
            LifecycleEventCategory.LISTING,
            LifecycleEventCategory.TRADING,
            LifecycleEventCategory.NOTICES,
            LifecycleEventCategory.EXPIRY,
            LifecycleEventCategory.EXERCISE,
            LifecycleEventCategory.ASSIGNMENT,
            LifecycleEventCategory.FIXING,
            LifecycleEventCategory.PRICING,
            LifecycleEventCategory.SETTLEMENT,
            LifecycleEventCategory.DELIVERY,
            LifecycleEventCategory.PAYMENT,
            LifecycleEventCategory.AMENDMENTS,
            LifecycleEventCategory.TERMINATION,
            LifecycleEventCategory.COMPLETION,
        }
    ),
    required_event_types=frozenset(
        {
            LifecycleEventType.EXPIRY,
        }
    ),
    dependencies=(
        DependencyRule(LifecycleEventType.EXERCISE_WINDOW_OPEN, LifecycleEventType.EXERCISE, required=False),
        DependencyRule(LifecycleEventType.EXERCISE, LifecycleEventType.ASSIGNMENT, required=False),
        DependencyRule(LifecycleEventType.EXERCISE, LifecycleEventType.POSITION_CREATION, required=False),
    ),
    permissible_transitions=(
        TransitionRule("listed", "trading", LifecycleEventType.FIRST_TRADE),
        TransitionRule("trading", "exercise_eligible", LifecycleEventType.EXERCISE_WINDOW_OPEN),
        TransitionRule("exercise_eligible", "exercised", LifecycleEventType.EXERCISE),
        TransitionRule("exercise_eligible", "lapsed", LifecycleEventType.LAPSE),
        TransitionRule("exercised", "assigned", LifecycleEventType.ASSIGNMENT),
        TransitionRule("exercised", "settling", LifecycleEventType.CASH_SETTLEMENT),
        TransitionRule("exercised", "completed", LifecycleEventType.POSITION_CREATION),
        TransitionRule("lapsed", "completed", LifecycleEventType.COMPLETION),
    ),
    patterns=(
        LifecyclePattern(
            pattern_id="futures_option",
            name="Futures Option",
            stages=(
                LifecycleEventType.LISTING,
                LifecycleEventType.FIRST_TRADE,
                LifecycleEventType.PREMIUM_PAYMENT,
                LifecycleEventType.EXERCISE_WINDOW_OPEN,
                LifecycleEventType.EXPIRY,
                LifecycleEventType.EXERCISE,
                LifecycleEventType.ASSIGNMENT,
                LifecycleEventType.POSITION_CREATION,
            ),
            description="Listing -> Trading -> Exercise/lapse -> Applicable outcome",
        ),
    ),
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

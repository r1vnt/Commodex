"""Exchange-listed futures lifecycle profile supporting cash and physical patterns (Section 24.2)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ...settlement.types import SettlementMethod
from ..base import (
    DependencyRule,
    InstrumentLifecycleProfile,
    LifecyclePattern,
    TransitionRule,
)

__all__ = ("FUTURES_LIFECYCLE_PROFILE",)

FUTURES_LIFECYCLE_PROFILE = InstrumentLifecycleProfile(
    profile_id="PROFILE.INST.FUTURES",
    instrument_family="future",
    name="Commodity Future",
    description="Listed futures supporting both cash-settled and physically deliverable lifecycle patterns.",
    supported_settlement_methods=frozenset(
        {
            SettlementMethod.CASH,
            SettlementMethod.PHYSICAL,
            SettlementMethod.OPTIONAL,
            SettlementMethod.HYBRID,
            SettlementMethod.NET_CASH,
            SettlementMethod.NET_PHYSICAL,
        }
    ),
    event_categories=frozenset(
        {
            LifecycleEventCategory.LISTING,
            LifecycleEventCategory.TRADING,
            LifecycleEventCategory.POSITION_MANAGEMENT,
            LifecycleEventCategory.NOTICES,
            LifecycleEventCategory.EXPIRY,
            LifecycleEventCategory.ASSIGNMENT,
            LifecycleEventCategory.DELIVERY,
            LifecycleEventCategory.FIXING,
            LifecycleEventCategory.PUBLICATION,
            LifecycleEventCategory.SETTLEMENT,
            LifecycleEventCategory.PAYMENT,
            LifecycleEventCategory.AMENDMENTS,
            LifecycleEventCategory.TERMINATION,
            LifecycleEventCategory.COMPLETION,
        }
    ),
    required_event_types=frozenset(
        {
            LifecycleEventType.LISTING,
            LifecycleEventType.FIRST_TRADE,
            LifecycleEventType.LAST_TRADE,
            LifecycleEventType.EXPIRY,
            LifecycleEventType.FINAL_SETTLEMENT,
        }
    ),
    dependencies=(
        DependencyRule(LifecycleEventType.LISTING, LifecycleEventType.FIRST_TRADE),
        DependencyRule(LifecycleEventType.FIRST_TRADE, LifecycleEventType.LAST_TRADE),
        DependencyRule(LifecycleEventType.LAST_TRADE, LifecycleEventType.EXPIRY),
        DependencyRule(LifecycleEventType.EXPIRY, LifecycleEventType.FINAL_SETTLEMENT),
        DependencyRule(LifecycleEventType.FIRST_NOTICE, LifecycleEventType.DELIVERY_NOTICE, required=False),
        DependencyRule(LifecycleEventType.DELIVERY_NOTICE, LifecycleEventType.ASSIGNMENT, required=False),
        DependencyRule(LifecycleEventType.ASSIGNMENT, LifecycleEventType.FIRST_DELIVERY, required=False),
    ),
    permissible_transitions=(
        TransitionRule("not_yet_listed", "listed", LifecycleEventType.LISTING),
        TransitionRule("listed", "trading", LifecycleEventType.FIRST_TRADE),
        TransitionRule("trading", "suspended", LifecycleEventType.SUSPENSION),
        TransitionRule("suspended", "trading", LifecycleEventType.RESUMPTION),
        TransitionRule("trading", "trading_terminated", LifecycleEventType.LAST_TRADE),
        TransitionRule("trading_terminated", "expired", LifecycleEventType.EXPIRY),
        TransitionRule("expired", "delivering", LifecycleEventType.FIRST_DELIVERY),
        TransitionRule("expired", "settling", LifecycleEventType.FINAL_SETTLEMENT),
        TransitionRule("delivering", "settling", LifecycleEventType.LAST_DELIVERY),
        TransitionRule("settling", "completed", LifecycleEventType.COMPLETION),
    ),
    patterns=(
        LifecyclePattern(
            pattern_id="cash_settled_future",
            name="Cash-Settled Future",
            stages=(
                LifecycleEventType.LISTING,
                LifecycleEventType.FIRST_TRADE,
                LifecycleEventType.DAILY_SETTLEMENT,
                LifecycleEventType.LAST_TRADE,
                LifecycleEventType.EXPIRY,
                LifecycleEventType.LAST_FIXING,
                LifecycleEventType.FINAL_SETTLEMENT,
            ),
            description="Listing -> Trading -> Expiry -> Final fixing -> Settlement",
            is_default=True,
        ),
        LifecyclePattern(
            pattern_id="physical_future",
            name="Physical Future",
            stages=(
                LifecycleEventType.LISTING,
                LifecycleEventType.FIRST_TRADE,
                LifecycleEventType.FIRST_NOTICE,
                LifecycleEventType.ASSIGNMENT,
                LifecycleEventType.LAST_TRADE,
                LifecycleEventType.FIRST_DELIVERY,
                LifecycleEventType.LAST_DELIVERY,
                LifecycleEventType.FINAL_SETTLEMENT,
            ),
            description="Listing -> Trading -> Notice/assignment -> Delivery -> Settlement",
            is_default=False,
        ),
    ),
    supports_recurring_events=True,
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

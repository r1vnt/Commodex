"""OTC forward instrument lifecycle profile (Sections 24.1 & 24.2)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ...settlement.types import SettlementMethod
from ..base import (
    DependencyRule,
    InstrumentLifecycleProfile,
    LifecyclePattern,
    TransitionRule,
)

__all__ = ("FORWARD_LIFECYCLE_PROFILE",)

FORWARD_LIFECYCLE_PROFILE = InstrumentLifecycleProfile(
    profile_id="PROFILE.INST.FORWARD",
    instrument_family="forward",
    name="OTC Forward",
    description="Bilateral forward contract: Formation -> Effective period -> Maturity -> Delivery/payment.",
    supported_settlement_methods=frozenset(
        {
            SettlementMethod.PHYSICAL,
            SettlementMethod.CASH,
            SettlementMethod.HYBRID,
            SettlementMethod.OPTIONAL,
        }
    ),
    event_categories=frozenset(
        {
            LifecycleEventCategory.CREATION,
            LifecycleEventCategory.NOTICES,
            LifecycleEventCategory.EXPIRY,
            LifecycleEventCategory.DELIVERY,
            LifecycleEventCategory.NOMINATIONS,
            LifecycleEventCategory.PRICING,
            LifecycleEventCategory.FIXING,
            LifecycleEventCategory.SETTLEMENT,
            LifecycleEventCategory.INVOICING,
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
            LifecycleEventType.MATURITY,
            LifecycleEventType.FINAL_SETTLEMENT,
            LifecycleEventType.PAYMENT_DUE,
        }
    ),
    dependencies=(
        DependencyRule(LifecycleEventType.CONTRACT_FORMATION, LifecycleEventType.MATURITY),
        DependencyRule(LifecycleEventType.MATURITY, LifecycleEventType.FINAL_SETTLEMENT),
        DependencyRule(LifecycleEventType.FINAL_SETTLEMENT, LifecycleEventType.PAYMENT_DUE),
        DependencyRule(LifecycleEventType.PAYMENT_DUE, LifecycleEventType.DISCHARGE),
    ),
    permissible_transitions=(
        TransitionRule("created", "active", LifecycleEventType.CONTRACT_FORMATION),
        TransitionRule("active", "matured", LifecycleEventType.MATURITY),
        TransitionRule("matured", "delivering", LifecycleEventType.DELIVERY_START),
        TransitionRule("matured", "settling", LifecycleEventType.FINAL_SETTLEMENT),
        TransitionRule("delivering", "settling", LifecycleEventType.DELIVERY_END),
        TransitionRule("settling", "completed", LifecycleEventType.DISCHARGE),
        TransitionRule("active", "terminated", LifecycleEventType.EARLY_TERMINATION),
    ),
    patterns=(
        LifecyclePattern(
            pattern_id="otc_forward",
            name="OTC Forward",
            stages=(
                LifecycleEventType.CONTRACT_FORMATION,
                LifecycleEventType.MATURITY,
                LifecycleEventType.DELIVERY_START,
                LifecycleEventType.FINAL_SETTLEMENT,
                LifecycleEventType.PAYMENT_DUE,
                LifecycleEventType.DISCHARGE,
            ),
            description="Formation -> Effective period -> Maturity -> Delivery/payment",
        ),
    ),
    supports_provisional_pricing=True,
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

"""Spot instrument lifecycle profile (Section 24.1)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ...settlement.types import SettlementMethod
from ..base import (
    DependencyRule,
    InstrumentLifecycleProfile,
    LifecyclePattern,
    TransitionRule,
)

__all__ = ("SPOT_LIFECYCLE_PROFILE",)

SPOT_LIFECYCLE_PROFILE = InstrumentLifecycleProfile(
    profile_id="PROFILE.INST.SPOT",
    instrument_family="spot",
    name="Spot Commodity",
    description="Prompt spot transaction with rapid delivery or cash discharge and payment.",
    supported_settlement_methods=frozenset(
        {
            SettlementMethod.PHYSICAL,
            SettlementMethod.CASH,
            SettlementMethod.HYBRID,
            SettlementMethod.IN_KIND,
        }
    ),
    event_categories=frozenset(
        {
            LifecycleEventCategory.CREATION,
            LifecycleEventCategory.DELIVERY,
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
            LifecycleEventType.FINAL_SETTLEMENT,
            LifecycleEventType.PAYMENT_DUE,
            LifecycleEventType.COMPLETION,
        }
    ),
    dependencies=(
        DependencyRule(LifecycleEventType.CONTRACT_FORMATION, LifecycleEventType.FINAL_SETTLEMENT),
        DependencyRule(LifecycleEventType.FINAL_SETTLEMENT, LifecycleEventType.PAYMENT_DUE),
        DependencyRule(LifecycleEventType.PAYMENT_DUE, LifecycleEventType.COMPLETION),
    ),
    permissible_transitions=(
        TransitionRule("created", "active", LifecycleEventType.CONTRACT_FORMATION),
        TransitionRule("active", "settling", LifecycleEventType.FINAL_SETTLEMENT),
        TransitionRule("settling", "completed", LifecycleEventType.COMPLETION),
        TransitionRule("active", "cancelled", LifecycleEventType.CANCELLATION),
    ),
    patterns=(
        LifecyclePattern(
            pattern_id="spot_standard",
            name="Spot Transaction",
            stages=(
                LifecycleEventType.CONTRACT_FORMATION,
                LifecycleEventType.DELIVERY_START,
                LifecycleEventType.FINAL_SETTLEMENT,
                LifecycleEventType.PAYMENT_DUE,
                LifecycleEventType.DISCHARGE,
            ),
            description="Contract formation -> Delivery/settlement -> Payment -> Discharge",
        ),
    ),
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

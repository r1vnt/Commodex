"""Physical commodity contract lifecycle profile (Sections 24.1 & 24.2)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ...settlement.types import SettlementMethod
from ..base import (
    DependencyRule,
    InstrumentLifecycleProfile,
    LifecyclePattern,
    TransitionRule,
)

__all__ = ("PHYSICAL_LIFECYCLE_PROFILE",)

PHYSICAL_LIFECYCLE_PROFILE = InstrumentLifecycleProfile(
    profile_id="PROFILE.INST.PHYSICAL",
    instrument_family="physical",
    name="Physical Commodity Contract",
    description="Commercial physical supply, cargo, swing, or concentrate agreement with delivery, invoicing, and true-up.",
    supported_settlement_methods=frozenset(
        {
            SettlementMethod.PHYSICAL,
            SettlementMethod.HYBRID,
            SettlementMethod.OPTIONAL,
            SettlementMethod.NET_PHYSICAL,
            SettlementMethod.GROSS_PHYSICAL,
        }
    ),
    event_categories=frozenset(
        {
            LifecycleEventCategory.CREATION,
            LifecycleEventCategory.NOTICES,
            LifecycleEventCategory.NOMINATIONS,
            LifecycleEventCategory.DELIVERY,
            LifecycleEventCategory.PRICING,
            LifecycleEventCategory.FIXING,
            LifecycleEventCategory.PUBLICATION,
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
            LifecycleEventType.DELIVERY_START,
            LifecycleEventType.DELIVERY_END,
            LifecycleEventType.FINAL_INVOICE,
            LifecycleEventType.PAYMENT_DUE,
        }
    ),
    dependencies=(
        DependencyRule(LifecycleEventType.CONTRACT_FORMATION, LifecycleEventType.DELIVERY_START),
        DependencyRule(LifecycleEventType.DELIVERY_START, LifecycleEventType.DELIVERY_END),
        DependencyRule(LifecycleEventType.DELIVERY_END, LifecycleEventType.FINAL_INVOICE),
        DependencyRule(LifecycleEventType.FINAL_INVOICE, LifecycleEventType.PAYMENT_DUE),
        DependencyRule(LifecycleEventType.PAYMENT_DUE, LifecycleEventType.DISCHARGE),
    ),
    permissible_transitions=(
        TransitionRule("created", "active", LifecycleEventType.CONTRACT_FORMATION),
        TransitionRule("active", "nominated", LifecycleEventType.NOMINATION),
        TransitionRule("nominated", "delivering", LifecycleEventType.DELIVERY_START),
        TransitionRule("active", "delivering", LifecycleEventType.DELIVERY_START),
        TransitionRule("delivering", "delivered", LifecycleEventType.DELIVERY_END),
        TransitionRule("delivered", "provisional_invoiced", LifecycleEventType.PROVISIONAL_INVOICE),
        TransitionRule("provisional_invoiced", "final_invoiced", LifecycleEventType.FINAL_INVOICE),
        TransitionRule("delivered", "final_invoiced", LifecycleEventType.FINAL_INVOICE),
        TransitionRule("final_invoiced", "completed", LifecycleEventType.DISCHARGE),
    ),
    patterns=(
        LifecyclePattern(
            pattern_id="physical_cargo",
            name="Physical Cargo",
            stages=(
                LifecycleEventType.CONTRACT_FORMATION,
                LifecycleEventType.NOMINATION,
                LifecycleEventType.DELIVERY_START,
                LifecycleEventType.DELIVERY_END,
                LifecycleEventType.FINAL_INVOICE,
                LifecycleEventType.PAYMENT_DUE,
            ),
            description="Contract -> Nomination -> Loading -> Discharge -> Invoice -> Payment",
            is_default=True,
        ),
        LifecyclePattern(
            pattern_id="gas_swing_contract",
            name="Gas Swing Contract",
            stages=(
                LifecycleEventType.CONTRACT_FORMATION,
                LifecycleEventType.NOMINATION,
                LifecycleEventType.RENOMINATION,
                LifecycleEventType.DELIVERY_START,
                LifecycleEventType.QUANTITY_RECONCILIATION,
                LifecycleEventType.FINAL_INVOICE,
            ),
            description="Contract -> Recurring nominations -> Delivery -> Periodic reconciliation",
            is_default=False,
        ),
        LifecyclePattern(
            pattern_id="concentrate_contract",
            name="Concentrate Contract",
            stages=(
                LifecycleEventType.DELIVERY_START,
                LifecycleEventType.PROVISIONAL_INVOICE,
                LifecycleEventType.QUALITY_RECONCILIATION,
                LifecycleEventType.FINAL_INVOICE,
                LifecycleEventType.TRUE_UP,
            ),
            description="Shipment -> Provisional assay/price -> Final assay -> True-up",
            is_default=False,
        ),
    ),
    supports_recurring_events=True,
    supports_provisional_pricing=True,
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

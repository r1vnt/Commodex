"""Registry entitlement and certificate lifecycle profile (Sections 24.1 & 24.2)."""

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

__all__ = ("ENTITLEMENT_LIFECYCLE_PROFILE",)

ENTITLEMENT_LIFECYCLE_PROFILE = InstrumentLifecycleProfile(
    profile_id="PROFILE.INST.ENTITLEMENT",
    instrument_family="entitlement",
    name="Registry Entitlement / Certificate",
    description="Carbon allowance, REC, or registry entitlement: Contract -> Transfer instruction -> Registry confirmation -> Settlement.",
    supported_settlement_methods=frozenset(
        {
            SettlementMethod.PHYSICAL,
            SettlementMethod.IN_KIND,
            SettlementMethod.HYBRID,
            SettlementMethod.CASH,
        }
    ),
    event_categories=frozenset(
        {
            LifecycleEventCategory.CREATION,
            LifecycleEventCategory.NOTICES,
            LifecycleEventCategory.DELIVERY,
            LifecycleEventCategory.SETTLEMENT,
            LifecycleEventCategory.INVOICING,
            LifecycleEventCategory.PAYMENT,
            LifecycleEventCategory.AMENDMENTS,
            LifecycleEventCategory.TERMINATION,
            LifecycleEventCategory.COMPLETION,
        }
    ),
    required_event_types=frozenset(
        {
            LifecycleEventType.CONTRACT_FORMATION,
            LifecycleEventType.DELIVERY_NOTICE,
            LifecycleEventType.PHYSICAL_SETTLEMENT,
            LifecycleEventType.FINAL_SETTLEMENT,
        }
    ),
    dependencies=(
        DependencyRule(LifecycleEventType.CONTRACT_FORMATION, LifecycleEventType.DELIVERY_NOTICE),
        DependencyRule(LifecycleEventType.DELIVERY_NOTICE, LifecycleEventType.PHYSICAL_SETTLEMENT),
        DependencyRule(LifecycleEventType.PHYSICAL_SETTLEMENT, LifecycleEventType.FINAL_SETTLEMENT),
        DependencyRule(LifecycleEventType.FINAL_SETTLEMENT, LifecycleEventType.DISCHARGE),
    ),
    permissible_transitions=(
        TransitionRule("created", "active", LifecycleEventType.CONTRACT_FORMATION),
        TransitionRule("active", "transfer_instructed", LifecycleEventType.DELIVERY_NOTICE),
        TransitionRule("transfer_instructed", "registry_confirmed", LifecycleEventType.PHYSICAL_SETTLEMENT),
        TransitionRule("registry_confirmed", "completed", LifecycleEventType.DISCHARGE),
    ),
    operational_milestones=(
        OperationalMilestoneSpec(
            milestone_code="transfer_instruction",
            category=LifecycleEventCategory.NOTICES,
            mapped_event_type=LifecycleEventType.DELIVERY_NOTICE,
            description="Registry account entitlement transfer instruction",
            required=True,
        ),
        OperationalMilestoneSpec(
            milestone_code="registry_confirmation",
            category=LifecycleEventCategory.SETTLEMENT,
            mapped_event_type=LifecycleEventType.PHYSICAL_SETTLEMENT,
            description="Official registry confirmation of allowance/certificate transfer",
            required=True,
        ),
    ),
    patterns=(
        LifecyclePattern(
            pattern_id="carbon_entitlement",
            name="Carbon Entitlement",
            stages=(
                LifecycleEventType.CONTRACT_FORMATION,
                LifecycleEventType.DELIVERY_NOTICE,
                LifecycleEventType.PHYSICAL_SETTLEMENT,
                LifecycleEventType.FINAL_SETTLEMENT,
                LifecycleEventType.DISCHARGE,
            ),
            description="Contract -> Transfer instruction -> Registry confirmation -> Settlement",
        ),
    ),
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

"""Chemicals and specialised user-defined physical commodity lifecycle profiles (Section 24.3)."""

from __future__ import annotations

from collections.abc import Iterable

from ...enums import LifecycleEventCategory, LifecycleEventType
from ..base import (
    CommodityLifecycleProfile,
    DependencyRule,
    OperationalMilestoneSpec,
)

__all__ = (
    "CHEMICALS_LIFECYCLE_PROFILE",
    "OTHER_COMMODITY_LIFECYCLE_PROFILE",
    "create_custom_commodity_profile",
)

CHEMICALS_LIFECYCLE_PROFILE = CommodityLifecycleProfile(
    profile_id="PROFILE.COMM.CHEMICALS",
    commodity_sector="other",
    commodity_group="chemicals",
    name="Chemicals & Petrochemicals",
    description="Chemicals lifecycle: batch deliveries, laboratory sampling, specification conformity, and invoice adjustment.",
    event_categories=frozenset(
        {
            LifecycleEventCategory.NOMINATIONS,
            LifecycleEventCategory.DELIVERY,
            LifecycleEventCategory.PRICING,
            LifecycleEventCategory.INVOICING,
            LifecycleEventCategory.SETTLEMENT,
            LifecycleEventCategory.PAYMENT,
            LifecycleEventCategory.RECONCILIATION,
        }
    ),
    operational_milestones=(
        OperationalMilestoneSpec(
            milestone_code="batch_delivery",
            category=LifecycleEventCategory.DELIVERY,
            mapped_event_type=LifecycleEventType.PARTIAL_DELIVERY,
            description="Individual batch/parcel tank, isotank, or parcel-tanker delivery",
        ),
        OperationalMilestoneSpec(
            milestone_code="chemical_sampling",
            category=LifecycleEventCategory.RECONCILIATION,
            mapped_event_type=LifecycleEventType.QUALITY_RECONCILIATION,
            description="Batch chemical purity sampling and certificate of analysis confirmation",
        ),
        OperationalMilestoneSpec(
            milestone_code="chemical_invoice_adjustment",
            category=LifecycleEventCategory.INVOICING,
            mapped_event_type=LifecycleEventType.INVOICE_ADJUSTMENT,
            description="Post-sampling purity/density invoice price adjustment",
        ),
    ),
    supports_recurring_events=True,
    supports_provisional_pricing=True,
    supports_physical_delivery=True,
    supports_cash_settlement=True,
)

OTHER_COMMODITY_LIFECYCLE_PROFILE = CommodityLifecycleProfile(
    profile_id="PROFILE.COMM.OTHER",
    commodity_sector="other",
    commodity_group="specialised",
    name="Specialised / Other Physical Commodities",
    description="Extensible commodity profile for forestry, water, seafood, gemstones, and user-defined operational events.",
    event_categories=frozenset(LifecycleEventCategory),
    operational_milestones=(
        OperationalMilestoneSpec(
            milestone_code="custom_operational_event",
            category=LifecycleEventCategory.DELIVERY,
            mapped_event_type=LifecycleEventType.DELIVERY_START,
            description="User-defined operational milestone for specialised physical markets",
        ),
    ),
    supports_recurring_events=True,
    supports_provisional_pricing=True,
    supports_physical_delivery=True,
    supports_cash_settlement=True,
    allows_custom_operational_events=True,
)


def create_custom_commodity_profile(
    *,
    profile_id: str,
    name: str,
    commodity_sector: str = "other",
    commodity_group: str = "custom",
    description: str = "",
    operational_milestones: Iterable[OperationalMilestoneSpec] = (),
    dependencies: Iterable[DependencyRule] = (),
    event_categories: Iterable[LifecycleEventCategory | str] = (),
    supports_recurring_events: bool = False,
    supports_provisional_pricing: bool = False,
    supports_physical_delivery: bool = True,
    supports_cash_settlement: bool = True,
) -> CommodityLifecycleProfile:
    """Create a user-defined commodity lifecycle profile for specialised physical markets."""
    cats = frozenset(LifecycleEventCategory(c) for c in event_categories) or frozenset(
        {
            LifecycleEventCategory.CREATION,
            LifecycleEventCategory.DELIVERY,
            LifecycleEventCategory.SETTLEMENT,
            LifecycleEventCategory.INVOICING,
            LifecycleEventCategory.PAYMENT,
            LifecycleEventCategory.COMPLETION,
        }
    )
    return CommodityLifecycleProfile(
        profile_id=profile_id,
        commodity_sector=commodity_sector,
        commodity_group=commodity_group,
        name=name,
        description=description or f"User-defined lifecycle profile for {name}",
        event_categories=cats,
        dependencies=tuple(dependencies),
        operational_milestones=tuple(operational_milestones),
        supports_recurring_events=supports_recurring_events,
        supports_provisional_pricing=supports_provisional_pricing,
        supports_physical_delivery=supports_physical_delivery,
        supports_cash_settlement=supports_cash_settlement,
        allows_custom_operational_events=True,
    )

"""Weather derivative commodity lifecycle profile (Sections 24.2 & 24.3)."""

from __future__ import annotations

from ...enums import LifecycleEventCategory, LifecycleEventType
from ..base import (
    CommodityLifecycleProfile,
    DependencyRule,
    LifecyclePattern,
    OperationalMilestoneSpec,
)

__all__ = ("WEATHER_LIFECYCLE_PROFILE",)

WEATHER_LIFECYCLE_PROFILE = CommodityLifecycleProfile(
    profile_id="PROFILE.COMM.WEATHER",
    commodity_sector="other",
    commodity_group="weather",
    name="Weather",
    description="Weather derivative lifecycle: observation period, station data verification, index finalisation, and cash settlement.",
    event_categories=frozenset(
        {
            LifecycleEventCategory.PRICING,
            LifecycleEventCategory.FIXING,
            LifecycleEventCategory.PUBLICATION,
            LifecycleEventCategory.SETTLEMENT,
            LifecycleEventCategory.PAYMENT,
            LifecycleEventCategory.COMPLETION,
        }
    ),
    dependencies=(
        DependencyRule(LifecycleEventType.FIRST_FIXING, LifecycleEventType.LAST_FIXING, required=False),
        DependencyRule(LifecycleEventType.LAST_FIXING, LifecycleEventType.PRICE_DETERMINATION, required=False),
        DependencyRule(LifecycleEventType.PRICE_DETERMINATION, LifecycleEventType.CASH_SETTLEMENT, required=False),
    ),
    operational_milestones=(
        OperationalMilestoneSpec(
            milestone_code="weather_observation_period",
            category=LifecycleEventCategory.FIXING,
            mapped_event_type=LifecycleEventType.FIXING,
            description="Daily meteorological station measurement (HDD/CDD/precipitation/wind)",
        ),
        OperationalMilestoneSpec(
            milestone_code="weather_index_finalisation",
            category=LifecycleEventCategory.PRICING,
            mapped_event_type=LifecycleEventType.PRICE_DETERMINATION,
            description="Official station data cleaning and final weather index determination",
        ),
    ),
    patterns=(
        LifecyclePattern(
            pattern_id="weather_derivative",
            name="Weather Derivative",
            stages=(
                LifecycleEventType.PRICING_START,
                LifecycleEventType.FIRST_FIXING,
                LifecycleEventType.LAST_FIXING,
                LifecycleEventType.PRICE_DETERMINATION,
                LifecycleEventType.CASH_SETTLEMENT,
                LifecycleEventType.PAYMENT_DUE,
            ),
            description="Observation period -> Index determination -> Cash settlement",
            is_default=False,
        ),
    ),
    supports_recurring_events=True,
    supports_physical_delivery=False,
    supports_cash_settlement=True,
)

"""Fixing schedules, publication availability, partial-period states, and assessment series conventions."""

from __future__ import annotations

from dataclasses import replace

from .benchmark_calendars.providers import (
    AssessmentSeriesRegistry,
    AssessmentSeriesSpec,
    default_assessment_series_registry,
    get_assessment_series,
    list_assessment_series,
    list_provider_series,
    register_assessment_series,
)
from .benchmark_calendars.publication_schedules import expected_publication_timestamp
from .periods.enums import (
    FixingAvailabilityState,
    FixingStatus,
    FixingWeightingBasis,
    HolidayCollisionPolicy,
    HolidayTreatment,
    PeriodPurpose,
)
from .periods.fixings import (
    FixingSchedule,
    FixingScheduleResult,
    InMemoryPricingObservationProvider,
    LegacyPricingObservationProviderAdapter,
    PartialFixingEntry,
    PartialFixingSummary,
    PriceReference,
    PricingObservation,
    ResolvedFixing,
    ScheduledFixing,
    generate_arithmetic_average_schedule,
    generate_fixing_schedule,
    generate_monthly_fixing_schedule,
    generate_settlement_fixing_schedule,
    generate_weighted_average_schedule,
    get_elapsed_pricing_observations,
    get_historical_fixing_dates,
    get_known_pricing_observations,
    get_period_observation_schedule_as_of,
    get_remaining_fixing_dates,
    get_remaining_pricing_observations,
    get_remaining_unfixed_fixings,
    observation_availability,
    partition_fixing_schedule_as_of,
    summarise_fixing_schedule_result,
)
from .periods.resolution import resolve_pricing_period
from .periods.weights.base import calculate_period_weights


def resolve_fixing_period(value, **options):
    return resolve_pricing_period(value, purpose=PeriodPurpose.FIXING, **options)


def get_fixing_weights(
    parent_period, components, schedule, *, use_authorised_exclusions=False, **options
):
    fixings = schedule
    if use_authorised_exclusions and isinstance(schedule, FixingScheduleResult):
        fixings = schedule.effective_fixings
    result = calculate_period_weights(
        parent_period, components, "fixing_count", fixings=fixings, **options
    )
    if isinstance(schedule, FixingScheduleResult):
        result = replace(result, warnings=result.warnings + schedule.warnings)
    return result


__all__ = (
    "AssessmentSeriesRegistry",
    "AssessmentSeriesSpec",
    "FixingAvailabilityState",
    "FixingSchedule",
    "FixingScheduleResult",
    "FixingStatus",
    "FixingWeightingBasis",
    "HolidayCollisionPolicy",
    "HolidayTreatment",
    "InMemoryPricingObservationProvider",
    "LegacyPricingObservationProviderAdapter",
    "PartialFixingEntry",
    "PartialFixingSummary",
    "PriceReference",
    "PricingObservation",
    "ResolvedFixing",
    "ScheduledFixing",
    "default_assessment_series_registry",
    "expected_publication_timestamp",
    "generate_arithmetic_average_schedule",
    "generate_fixing_schedule",
    "generate_monthly_fixing_schedule",
    "generate_settlement_fixing_schedule",
    "generate_weighted_average_schedule",
    "get_assessment_series",
    "get_elapsed_pricing_observations",
    "get_fixing_weights",
    "get_historical_fixing_dates",
    "get_known_pricing_observations",
    "get_period_observation_schedule_as_of",
    "get_remaining_fixing_dates",
    "get_remaining_pricing_observations",
    "get_remaining_unfixed_fixings",
    "list_assessment_series",
    "list_provider_series",
    "observation_availability",
    "partition_fixing_schedule_as_of",
    "register_assessment_series",
    "resolve_fixing_period",
    "summarise_fixing_schedule_result",
)

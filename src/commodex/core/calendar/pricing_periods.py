"""Public temporal and weighting engine. Forward-price fitting belongs to curves."""
from .periods.enums import *
from .periods.types import (PricingPeriod,PricingPeriodContext,PricingPeriodProfile,DeliveryProfile,
    OperationalYearDefinition,PeriodWeight,PeriodWeightSet,QuantityInterval)
from .periods.exceptions import *
from .periods.registry import (PeriodRegistry,PeriodRegistrySnapshot,register_pricing_period_profile,
    get_pricing_period_profile,list_pricing_period_profiles)
from .periods.resolution import (parse_pricing_period,format_pricing_period,resolve_pricing_period,
    resolve_relative_period,resolve_spot_period,resolve_prompt_period,resolve_balance_of_period,
    resolve_season,resolve_operational_year)
from .periods.arithmetic import (intersect_periods,union_periods,subtract_periods,symmetric_difference_periods,
    merge_periods,normalise_periods,clip_period,truncate_period,extend_period,shift_period,split_period,
    complement_period,get_period_gaps,period_contains,period_overlaps,period_is_contiguous,period_is_disjoint,
    compare_periods,get_period_duration,get_period_overlap,compose_period,compose_strip,PeriodComposition,
    split_period_as_of,get_elapsed_period,get_remaining_period)
from .periods.decomposition import (decompose_period,iter_decompose_period,expand_period,partition_period,
    validate_period_partition,PeriodDecomposition)
from .periods.weights.base import (calculate_period_weight,calculate_period_weights,normalise_period_weights,
    validate_period_weights,explain_period_weights)
from .periods.alignment import (PeriodMatrix,build_atomic_period_grid,build_period_coverage_matrix,
    build_period_weight_matrix,build_period_aggregation_matrix,validate_aggregation_matrix,
    get_sparse_aggregation_matrix,get_atomic_period_coverage,get_uncovered_atomic_intervals,
    get_period_membership_matrix,align_period_boundaries,align_overlapping_periods,partition_overlapping_periods,align_periods)
from .periods.alignment import (get_uncovered_periods,get_partially_covered_periods,reconstruct_period_from_atoms,
    get_period_overlap_matrix,get_common_period_resolution,align_delivery_profiles,align_pricing_calendars,
    align_quantity_profiles,get_period_weight_matrix,clear_period_grid_cache,period_grid_cache_statistics)
from .periods.quotational import (QuotationalPeriodSpec,PeriodElection,resolve_quotational_period,
    get_quotational_period_candidates,apply_quotational_period_election,validate_quotational_period)
from .periods.batch import (parse_pricing_periods_batch,resolve_pricing_periods_batch,decompose_periods_batch,
    compose_periods_batch,intersect_periods_batch,calculate_period_weights_batch,calculate_delivery_hours_batch,
    calculate_pricing_days_batch,get_remaining_periods_batch,build_aggregation_matrices_batch,validate_pricing_periods_batch)
from .periods.policies import period_profile_from_mapping,load_period_profile,load_packaged_period_profile


def _relative(symbol):
    def resolve(**options):return resolve_pricing_period(symbol,**options)
    return resolve


resolve_cash_period=_relative('CASH')
resolve_today_period=_relative('TOD')
resolve_tomorrow_period=_relative('TOM')
resolve_within_day_period=_relative('WD')
resolve_day_ahead_period=_relative('DA')
resolve_weekend_period=_relative('WE')
resolve_next_weekend_period=_relative('NWE')
resolve_balance_of_day=_relative('BOD')
get_balance_of_day=resolve_balance_of_day
get_balance_of_week=_relative('BOW')
get_balance_of_month=_relative('BOM')
get_balance_of_quarter=_relative('BOQ')
get_balance_of_half_year=_relative('BOH')
get_balance_of_season=_relative('BOS')
get_balance_of_year=_relative('BOY')
get_balance_of_gas_year=_relative('BOGY')
get_remaining_delivery_period=get_remaining_period
get_remaining_pricing_period=get_remaining_period
def is_empty_balance_period(period):return period.eligible_intervals.is_empty()
def validate_balance_period(period):
    if period.period_type!=PeriodType.BALANCE_OF_PERIOD:raise InvalidPricingPeriodError('Expected a balance-of-period result.')
    return validate_pricing_period(period)


def _weights(method):
    def calculate(parent_period,components,**options):return calculate_period_weights(parent_period,components,method,**options)
    return calculate


calculate_calendar_day_weights=_weights('calendar_days')
calculate_business_day_weights=_weights('business_days')
calculate_trading_day_weights=_weights('trading_days')
calculate_delivery_hour_weights=_weights('delivery_hours')
get_delivery_hour_weights=calculate_delivery_hour_weights
calculate_delivery_interval_weights=_weights('delivery_intervals')
calculate_peakload_weights=_weights('peakload_hours')
calculate_offpeak_weights=_weights('offpeak_hours')
calculate_pricing_day_weights=_weights('pricing_days')
get_pricing_day_weights=calculate_pricing_day_weights
calculate_fixing_weights=_weights('fixing_count')
get_fixing_weights=calculate_fixing_weights
calculate_quantity_weights=_weights('contractual_quantity')
get_contractual_quantity_weights=calculate_quantity_weights
calculate_energy_weights=_weights('energy')
calculate_volume_weights=_weights('physical_volume')
calculate_balance_period_weights=calculate_period_weights
decompose_period_weights=calculate_period_weights


def _split(frequency=None,resolution=None):
    def split(period,**options):return decompose_period(period,frequency=frequency or PeriodType.MONTHLY,resolution=resolution,**options)
    return split


split_into_years=_split('annual')
split_into_seasons=_split('seasonal')
split_into_quarters=_split('quarterly')
split_into_months=_split('monthly')
split_into_weeks=_split('weekly')
split_into_days=_split('daily')
split_into_delivery_days=split_into_days
def split_into_hours(period,**options):
    from datetime import timedelta
    return decompose_period(period,resolution=timedelta(hours=1),**options)
def split_into_half_hours(period,**options):
    from datetime import timedelta
    return decompose_period(period,resolution=timedelta(minutes=30),**options)
def split_into_quarter_hours(period,**options):
    from datetime import timedelta
    return decompose_period(period,resolution=timedelta(minutes=15),**options)


def validate_pricing_period(period):
    from .periods.types import period_hash
    if not isinstance(period,PricingPeriod) or period.content_hash!=period_hash(period):raise InvalidPricingPeriodError('Pricing-period integrity failure.')
    return True
def explain_pricing_period(period):return {'period_id':period.period_id,'purpose':period.purpose,'nominal':(period.start,period.end),
    'eligible_intervals':period.eligible_intervals,'profile':(period.profile_id,period.profile_version),'as_of':period.as_of,
    'projected':period.is_projected,'trace':period.trace,'content_hash':period.content_hash}
def get_pricing_period_coverage(period):return {'period_id':period.period_id,'empty':period.eligible_intervals.is_empty(),
    'duration':get_period_duration(period),'is_projected':period.is_projected,'profile_version':period.profile_version,'calendar_versions':period.calendar_versions}
def get_pricing_period_as_of(value,as_of,*,context=None,**options):
    from dataclasses import replace
    from .lifecycle.types import instant
    if context is None:return resolve_pricing_period(value,as_of=as_of,**options)
    return resolve_pricing_period(value,context=replace(context,as_of=instant(as_of)),**options)
get_period_profile_as_of=get_pricing_period_profile
reconstruct_historical_period=get_pricing_period_as_of
explain_historical_resolution=explain_pricing_period
compare_period_versions=compare_periods
def compare_weight_versions(first,second):return {'before':first,'after':second,'same_weights':first.component_weights==second.component_weights}


def calculate_period_completion_ratio(period,reference,method='delivery_hours',**measure):
    from fractions import Fraction
    from .periods.weights.base import as_decimal
    elapsed=get_elapsed_period(period,reference)
    total=calculate_period_weight(period,method,**measure).raw_weight
    if total==0:raise ZeroTotalWeightError('Empty period has no completion ratio.')
    done=calculate_period_weight(period,method,intervals=elapsed.eligible_intervals,**measure).raw_weight
    return as_decimal(Fraction(done)/Fraction(total))


def calculate_elapsed_period_weight(period,reference,method=None,**measure):
    return calculate_period_weight(period,method,intervals=get_elapsed_period(period,reference).eligible_intervals,**measure)


def calculate_remaining_period_weight(period,reference,method=None,**measure):
    return calculate_period_weight(period,method,intervals=get_remaining_period(period,reference).eligible_intervals,**measure)


def get_delivery_profile_as_of(profile_id,*,as_of,on_date,registry=None,version=None):
    from .periods.registry import snapshot
    return snapshot(registry).get_delivery_profile(profile_id,as_of=as_of,on_date=on_date,version=version)


def get_weighting_policy_as_of(profile_id,*,as_of,on_date,registry=None,version=None):
    selected=get_pricing_period_profile(profile_id,as_of=as_of,on_date=on_date,registry=registry,version=version)
    if selected.default_weighting_method is None:raise MissingPeriodContextError('Selected profile has no published default weighting policy.')
    return selected.default_weighting_method

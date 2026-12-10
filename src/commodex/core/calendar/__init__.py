"""Calendar primitives plus lazy exchange/commodity-market and contract/tenor facades."""
from importlib import import_module

_EXCHANGE = ('list_exchanges', 'get_exchange', 'list_execution_venues', 'get_execution_venue', 'list_product_groups', 'list_exchange_products',
    'get_exchange_calendar', 'get_venue_calendar', 'get_product_calendar', 'get_trading_schedule', 'get_trading_session', 'get_trading_intervals',
    'get_trade_date', 'get_trade_dates', 'is_scheduled_open', 'is_trading_scheduled', 'get_scheduled_permissions', 'next_scheduled_open',
    'next_scheduled_close', 'get_clearing_windows', 'get_settlement_windows', 'get_special_sessions', 'get_interruptions',
    'get_exchange_coverage', 'get_product_coverage', 'get_schedule_as_of', 'explain_schedule')
_MARKET = ('list_markets', 'list_commodity_markets', 'get_markets_for_commodity', 'get_market_calendar', 'get_physical_market_calendar',
    'get_auction_calendar', 'get_procurement_calendar', 'get_tender_calendar', 'get_benchmark_calendar', 'get_assessment_calendar',
    'get_environmental_calendar', 'get_registry_calendar', 'get_gate_closure_schedule', 'get_required_commodity_calendars',
    'get_commodity_calendar_coverage', 'get_unmapped_commodities', 'get_unverified_markets')
_TENORS = ('YearMonth', 'YearQuarter', 'YearHalf', 'CalendarYear', 'ISOWeek', 'Season', 'GasYear', 'CropYear',
    'MarketingYear', 'VintageYear', 'DailyTenor', 'RelativeTenor', 'PromptDateTenor', 'ContractStrip',
    'parse_tenor', 'format_tenor', 'offset_tenor', 'resolve_tenor', 'compare_tenors', 'expand_tenor')
_PROMPTS = ('parse_prompt_code', 'format_prompt_code', 'resolve_prompt_code', 'encode_month', 'decode_month',
    'encode_year', 'resolve_contract_year', 'validate_prompt_code', 'normalise_prompt_code',
    'get_prompt_candidates', 'explain_prompt_resolution')
_CYCLES = ('get_contract_cycle', 'register_contract_cycle', 'generate_contract_tenors', 'get_eligible_contracts',
    'get_listed_contracts', 'get_active_contracts', 'get_projected_contracts', 'get_contract_chain',
    'get_front_contract', 'get_nth_contract', 'get_next_eligible_contract', 'get_previous_eligible_contract',
    'generate_lme_prompts', 'get_contract_cycle_as_of', 'get_contract_chain_as_of', 'get_cycle_coverage',
    'explain_contract_listing')
_LIFECYCLE = ('ContractReference', 'ContractEventType', 'InstrumentType', 'ContractDateRule', 'ContractAnchor',
    'AnchorType', 'CutoffRule', 'CutoffType', 'EventReference', 'EventRelationship', 'EventApplicability',
    'EventResolutionStatus', 'AmendmentPolicy', 'SettlementMethod', 'PositionSide', 'LifecycleDefinition',
    'LifecycleContext', 'LifecycleWindowRule', 'LifecycleWindowType', 'EventConstraint', 'ExternalEventRecord',
    'ContractOverride', 'ListingSnapshot', 'get_contract_lifecycle', 'get_contract_lifecycle_as_of',
    'get_contract_event', 'get_contract_events', 'get_contract_event_window', 'get_contract_window_set',
    'get_first_trade_date', 'get_last_trade_date', 'get_last_trade_timestamp', 'get_first_notice_date',
    'get_last_notice_date', 'get_first_position_date', 'get_last_position_date', 'get_first_delivery_date',
    'get_last_delivery_date', 'get_expiration', 'get_exercise_schedule', 'get_assignment_date',
    'get_fixing_schedule', 'get_final_settlement_date', 'get_payment_date', 'get_nomination_schedule',
    'get_lifecycle_state', 'get_next_lifecycle_event', 'get_lifecycle_coverage', 'time_to_expiry',
    'time_to_last_trade', 'time_to_first_notice', 'time_to_last_notice', 'time_to_payment',
    'time_to_event', 'calendar_days_to_event', 'business_days_to_event', 'trading_days_to_event',
    'trading_hours_to_event', 'remaining_event_window', 'get_elapsed_lifecycle_duration', 'notice_risk')
_LIFECYCLE += ('ContractLifecycle', 'ContractEvent', 'LifecycleWindow', 'LifecycleState', 'LifecycleCompleteness',
    'TemporalPrecision', 'LifecycleError', 'MissingLifecycleInput', 'validate_contract_lifecycle',
    'build_lifecycle_graph', 'evaluate_lifecycle_graph', 'validate_lifecycle_graph', 'resolve_event_dependencies',
    'resolve_external_dependencies', 'topological_sort_events', 'detect_circular_dependencies',
    'evaluate_contract_event', 'get_event_dependencies', 'get_event_dependants', 'invalidate_dependent_events',
    'recalculate_affected_events', 'explain_event_dependency', 'trace_lifecycle_evaluation',
    'time_to_first_delivery', 'time_to_last_delivery', 'time_to_exercise_cutoff', 'time_to_assignment',
    'time_to_final_fixing', 'time_to_final_settlement')
_EXPIRY = ('ExpiryRuleRegistry', 'ExpiryRegistrySnapshot', 'register_expiry_rule', 'get_expiry_rule',
    'list_expiry_rules', 'get_expiry_rule_as_of', 'evaluate_expiry_rule', 'evaluate_contract_date_rule',
    'calculate_last_trading_date', 'calculate_expiration_timestamp', 'calculate_first_notice_date',
    'calculate_last_notice_date', 'calculate_first_delivery_date', 'calculate_last_delivery_date',
    'calculate_exercise_date', 'calculate_final_settlement_date', 'validate_expiry_rule',
    'validate_expiry_dependencies', 'explain_expiry_rule', 'trace_expiry_calculation', 'get_expiry_rule_coverage',
    'build_product_rule_template', 'list_product_rule_templates', 'product_rule_context')
_LIFECYCLE_BATCH = ('calculate_expiry_dates_batch', 'calculate_notice_dates_batch', 'calculate_delivery_dates_batch',
    'calculate_settlement_dates_batch', 'calculate_exercise_dates_batch', 'get_contract_events_batch',
    'get_contract_lifecycles_batch', 'get_lifecycle_states_batch', 'get_times_to_expiry_batch',
    'get_times_to_notice_batch', 'get_lifecycle_coverage_batch', 'validate_contract_lifecycles_batch')
_ROLLING = ('RollStrategySpec','RollTriggerSpec','ContractSelectionSpec','RollWindowSpec','WeightProfileSpec',
    'RollTriggerType','RollWeightProfile','RollExposureBasis','RollContract','ContractWeight','ContractExposureSpec',
    'RollMarketObservation','ObservationType','ObservationSettings','ObservationPolicy','RollConstraint',
    'RollConstraintSeverity','InfeasibleRollPolicy','RollWindowPolicy','RollSchedule','RollStep','RollFill',
    'RollExecutionSchedule','register_roll_strategy','get_roll_strategy','list_roll_strategies','get_eligible_roll_contracts',
    'validate_roll_eligibility','select_roll_contract','select_roll_contracts','evaluate_roll_trigger','detect_volume_crossover',
    'detect_open_interest_crossover','get_roll_deadline','get_roll_constraints','generate_roll_window','validate_roll_window',
    'generate_roll_weights','calculate_roll_transfers','validate_roll_weights','generate_roll_schedule',
    'generate_weighted_roll_schedule','generate_constant_maturity_schedule','generate_multi_contract_roll',
    'generate_multi_leg_roll','get_roll_schedule_as_of','reconstruct_roll_schedule','get_roll_state','get_roll_progress',
    'get_remaining_roll_exposure','validate_roll_schedule','explain_roll_schedule','map_roll_exposure',
    'RollOverride','apply_roll_override','revise_interrupted_roll','list_roll_revisions','compare_roll_revisions',
    'IndexRollMethodology','IndexMethodologyRegistry','validate_index_methodology','build_index_roll_strategy')
_PERIODS=('PricingPeriod','PricingPeriodContext','PricingPeriodProfile','DeliveryProfile','OperationalYearDefinition',
    'PeriodPurpose','PeriodType','WeightingMethod','QuantityBasis','BalancePeriodType','OperationalYearType',
    'PeriodWeight','PeriodWeightSet','QuantityInterval','PeriodRegistry','PeriodRegistrySnapshot',
    'parse_pricing_period','format_pricing_period','resolve_pricing_period','resolve_relative_period','resolve_spot_period',
    'resolve_prompt_period','resolve_balance_of_period','resolve_season','resolve_operational_year','resolve_quotational_period',
    'intersect_periods','union_periods','subtract_periods','split_period','partition_period','decompose_period','compose_period',
    'align_periods','get_period_duration','get_period_overlap','get_elapsed_period','get_remaining_period',
    'calculate_period_weights','get_delivery_hour_weights','get_pricing_day_weights','get_fixing_weights',
    'get_contractual_quantity_weights','build_atomic_period_grid','build_period_coverage_matrix','build_period_aggregation_matrix',
    'validate_period_weights','register_pricing_period_profile','get_pricing_period_profile','list_pricing_period_profiles',
    'get_pricing_period_as_of','get_pricing_period_coverage','validate_pricing_period','explain_pricing_period',
    'resolve_pricing_periods_batch','parse_pricing_periods_batch','calculate_period_weights_batch')
_DELIVERY=('resolve_delivery_period','parse_period','delivery_schedule','list_delivery_conventions','get_period_delivery_hours','get_period_delivery_intervals','get_period_elapsed_seconds',
    'get_period_delivery_day_count','get_period_peakload_hours','get_period_offpeak_hours','get_period_capacity_hours','get_period_energy_weight')
_FIXINGS=('ScheduledFixing','FixingSchedule','PricingObservation','InMemoryPricingObservationProvider','PriceReference',
    'FixingAvailabilityState','HolidayTreatment','HolidayCollisionPolicy','FixingWeightingBasis','AssessmentSeriesSpec',
    'generate_fixing_schedule','generate_monthly_fixing_schedule','generate_settlement_fixing_schedule',
    'generate_arithmetic_average_schedule','generate_weighted_average_schedule','partition_fixing_schedule_as_of',
    'get_historical_fixing_dates','get_remaining_fixing_dates','get_remaining_unfixed_fixings',
    'get_period_observation_schedule_as_of','resolve_fixing_period')
_PHYSICAL=('DeliveryConvention','DeliveryInterval','DeliverySchedule','build_delivery_schedule','gas_day','gas_month',
    'european_gas_convention','uk_gas_convention','create_gas_convention','create_power_convention',
    'gb_settlement_convention','resolve_power_delivery','delivered_energy','ProfilePoint','LoadProfile','apply_load_profile',
    'NominationRule','resolve_nomination_deadline','PhysicalWindow','resolve_storage_period','resolve_production_period')
_REFERENCE=('ReferenceSource','ReferenceRecord','ReferenceLedger','ReferenceResolution','load_reference_records','load_packaged_reference_ledger','lookup_reference_rule')
_REFERENCE_ADAPTERS=('ReferenceCalculation','resolve_reference_session','calculate_reference_expiry','resolve_reference_delivery_convention','resolve_reference_fixing_schedule')
_SETTLEMENT=('SettlementAnchorKind','SettlementCountingBasis','SettlementEventType','LatePublicationPolicy',
    'SettlementAnchor','SettlementLagRule','SettlementRuleSpec','SettlementPaymentEvent','SettlementSchedule',
    'resolve_settlement_anchor','resolve_payment_date','resolve_final_cash_settlement','resolve_invoice_due_date',
    'generate_settlement_schedule','generate_periodic_swap_settlement_schedule','resolve_reference_settlement_rule')
__all__ = (*_EXCHANGE, *_MARKET, *_TENORS, *_PROMPTS, *_CYCLES, *_LIFECYCLE, *_EXPIRY, *_LIFECYCLE_BATCH, *_ROLLING,*_PERIODS,*_DELIVERY,*_FIXINGS,*_PHYSICAL,*_REFERENCE,*_REFERENCE_ADAPTERS,*_SETTLEMENT)


def __getattr__(name):
    if name in _MARKET: module = '.market_calendars'
    elif name in _EXCHANGE: module = '.exchange_calendars'
    elif name in _TENORS: module = '.tenors'
    elif name in _PROMPTS: module = '.prompt_codes'
    elif name in _CYCLES: module = '.contract_cycles'
    elif name in _LIFECYCLE: module = '.contract_dates'
    elif name in _EXPIRY: module = '.expiry_rules'
    elif name in _LIFECYCLE_BATCH: module = '.lifecycle.batch'
    elif name in _ROLLING: module = '.roll_schedules'
    elif name in _PERIODS: module = '.pricing_periods'
    elif name in _DELIVERY: module = '.delivery_periods'
    elif name in _FIXINGS: module = '.fixing_schedules'
    elif name in _PHYSICAL: module = '.physical'
    elif name in _REFERENCE: module = '.reference'
    elif name in _REFERENCE_ADAPTERS: module = '.reference_adapters'
    elif name in _SETTLEMENT: module = '.settlement_calendars'
    else: raise AttributeError(name)
    value = getattr(import_module(module, __name__), name)
    globals()[name] = value
    return value


def __dir__(): return sorted(set(globals()) | set(__all__))

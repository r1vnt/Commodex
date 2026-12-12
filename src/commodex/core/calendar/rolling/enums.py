"""Independent classifications for triggers, selections, allocations and execution state."""

from ..enums import CalendarEnum


class RollTriggerType(CalendarEnum):
    FIXED_DATE = "fixed_date"
    CALENDAR_ORDINAL = "calendar_ordinal"
    BUSINESS_DAY_ORDINAL = "business_day_ordinal"
    TRADING_DAY_ORDINAL = "trading_day_ordinal"
    CONTRACT_EVENT = "contract_event"
    REMAINING_MATURITY = "remaining_maturity"
    VOLUME_CROSSOVER = "volume_crossover"
    OPEN_INTEREST_CROSSOVER = "open_interest_crossover"
    LIQUIDITY_THRESHOLD = "liquidity_threshold"
    SPREAD_THRESHOLD = "spread_threshold"
    DEPTH_THRESHOLD = "depth_threshold"
    SEASONAL = "seasonal"
    INDEX_METHODOLOGY = "index_methodology"
    CONDITIONAL = "conditional"
    COMPOSITE = "composite"
    CUSTOM = "custom"
    OBSERVATION_THRESHOLD = "observation_threshold"
    FIXED_HOLDING_PERIOD = "fixed_holding_period"
    EARLIEST_DEADLINE = "earliest_deadline"


class RollWeightProfile(CalendarEnum):
    IMMEDIATE = "immediate"
    LINEAR = "linear"
    FRONT_LOADED = "front_loaded"
    BACK_LOADED = "back_loaded"
    EXPONENTIAL = "exponential"
    COSINE = "cosine"
    LOGISTIC = "logistic"
    POWER = "power"
    SMOOTHSTEP = "smoothstep"
    SMOOTHERSTEP = "smootherstep"
    CUSTOM = "custom"
    LIQUIDITY_WEIGHTED = "liquidity_weighted"
    CONSTANT_MATURITY = "constant_maturity"
    ADAPTIVE = "adaptive"


class ContractSelectionType(CalendarEnum):
    NEXT_CALENDAR_MATURITY = "next_calendar_maturity"
    NEXT_ELIGIBLE_MATURITY = "next_eligible_maturity"
    NEXT_LISTED_CONTRACT = "next_listed_contract"
    NEXT_ACTIVE_CONTRACT = "next_active_contract"
    NTH_DEFERRED = "nth_deferred"
    MOST_LIQUID = "most_liquid"
    HIGHEST_VOLUME = "highest_volume"
    HIGHEST_OPEN_INTEREST = "highest_open_interest"
    MINIMUM_SPREAD = "minimum_spread"
    MAXIMUM_DEPTH = "maximum_depth"
    NEAREST_TARGET_MATURITY = "nearest_target_maturity"
    SAME_SEASON = "same_season"
    SAME_DELIVERY_MONTH = "same_delivery_month"
    BENCHMARK_DESIGNATED = "benchmark_designated"
    CURVE_SCORE = "curve_score"
    CARRY_SCORE = "carry_score"
    MULTI_TARGET = "multi_target"
    CUSTOM = "custom"


class RollWindowPolicy(CalendarEnum):
    FIXED_LENGTH = "fixed_length"
    FIXED_END = "fixed_end"
    FIXED_START = "fixed_start"
    COMPRESS = "compress"
    EXTEND = "extend"
    SKIP_INELIGIBLE = "skip_ineligible"
    REDISTRIBUTE = "redistribute"
    DEFER = "defer"
    REJECT = "reject"


class RollConstraintSeverity(CalendarEnum):
    HARD = "hard"
    SOFT = "soft"
    INFORMATIONAL = "informational"


class InfeasibleRollPolicy(CalendarEnum):
    RAISE = "raise"
    RETURN_INFEASIBLE = "return_infeasible"
    COMPRESS_WINDOW = "compress_window"
    SELECT_ALTERNATIVE = "select_alternative"
    REDUCE_TARGET_EXPOSURE = "reduce_target_exposure"
    REQUEST_EXTERNAL_DECISION = "request_external_decision"


class ObservationType(CalendarEnum):
    VOLUME = "volume"
    OPEN_INTEREST = "open_interest"
    BID = "bid"
    ASK = "ask"
    BID_SIZE = "bid_size"
    ASK_SIZE = "ask_size"
    SPREAD = "spread"
    MARKET_DEPTH = "market_depth"
    TRADE_COUNT = "trade_count"
    LAST_PRICE = "last_price"
    SETTLEMENT_PRICE = "settlement_price"
    VOLATILITY = "volatility"
    LIQUIDITY_SCORE = "liquidity_score"
    CARRY_SCORE = "carry_score"
    CURVE_SCORE = "curve_score"
    ESTIMATED_ROLL_COST = "estimated_roll_cost"
    TRADING_STATUS = "trading_status"
    AVAILABLE_POSITION_CAPACITY = "available_position_capacity"


class ObservationPolicy(CalendarEnum):
    RAISE = "raise"
    SKIP_DECISION = "skip_decision"
    USE_LAST_AVAILABLE = "use_last_available"
    REQUIRE_COMPLETE_WINDOW = "require_complete_window"
    USE_CONFIGURED_FALLBACK = "use_configured_fallback"
    FALLBACK_TO_CALENDAR_ROLL = "fallback_to_calendar_roll"


class AvailabilityPolicy(CalendarEnum):
    PUBLISHED = "published"
    RECEIVED = "received"
    LATER = "later"


class TieBreakCriterion(CalendarEnum):
    MATURITY = "maturity"
    VOLUME = "volume"
    OPEN_INTEREST = "open_interest"
    SPREAD = "spread"
    MARKET_DEPTH = "market_depth"
    EXISTING_ALLOCATION = "existing_allocation"
    PRIORITY = "priority"
    CONTRACT_ID = "contract_id"


class RollExposureBasis(CalendarEnum):
    CONTRACT_COUNT = "contract_count"
    PHYSICAL_QUANTITY = "physical_quantity"
    MASS = "mass"
    VOLUME = "volume"
    ENERGY = "energy"
    POWER_CAPACITY = "power_capacity"
    MONETARY_NOTIONAL = "monetary_notional"
    DELTA_EQUIVALENT = "delta_equivalent"
    RISK_EQUIVALENT = "risk_equivalent"
    CUSTOM = "custom"


class MultiLegRollPolicy(CalendarEnum):
    SYNCHRONISED = "synchronised"
    INDEPENDENT = "independent"
    ALL_OR_NONE = "all_or_none"
    STAGGERED = "staggered"
    PRESERVE_HEDGE_RATIO = "preserve_hedge_ratio"
    PRESERVE_NET_EXPOSURE = "preserve_net_exposure"
    CUSTOM = "custom"


class RollScheduleStatus(CalendarEnum):
    PLANNED = "planned"
    PROJECTED = "projected"
    ELIGIBLE = "eligible"
    INELIGIBLE = "ineligible"
    TRIGGERED = "triggered"
    IN_PROGRESS = "in_progress"
    PAUSED = "paused"
    DEFERRED = "deferred"
    REVISED = "revised"
    INFEASIBLE = "infeasible"
    CANCELLED = "cancelled"
    SUPERSEDED = "superseded"
    COMPLETED = "completed"
    UNKNOWN = "unknown"


class RollStepStatus(CalendarEnum):
    PLANNED = "planned"
    ELIGIBLE = "eligible"
    INFEASIBLE = "infeasible"
    PAUSED = "paused"
    CANCELLED = "cancelled"
    FILLED = "filled"


ROLL_ENUMS = tuple(
    value
    for value in tuple(globals().values())
    if isinstance(value, type)
    and issubclass(value, CalendarEnum)
    and value is not CalendarEnum
)

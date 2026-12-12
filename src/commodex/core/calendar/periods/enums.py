from ..enums import CalendarEnum


class PeriodPurpose(CalendarEnum):
    PRICING = "pricing"
    DELIVERY = "delivery"
    FIXING = "fixing"
    QUOTATIONAL = "quotational"
    AVERAGING = "averaging"
    OBSERVATION = "observation"
    SETTLEMENT = "settlement"
    PRODUCTION = "production"
    PROCUREMENT = "procurement"
    OPERATIONAL = "operational"
    COMPLIANCE = "compliance"
    VINTAGE = "vintage"
    CUSTOM = "custom"


class PeriodType(CalendarEnum):
    SPOT = "spot"
    INTRADAY = "intraday"
    DAILY = "daily"
    WEEKEND = "weekend"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    HALF_YEARLY = "half_yearly"
    SEASONAL = "seasonal"
    ANNUAL = "annual"
    MULTI_YEAR = "multi_year"
    BALANCE_OF_PERIOD = "balance_of_period"
    QUOTATIONAL = "quotational"
    EVENT_RELATIVE = "event_relative"
    IRREGULAR = "irregular"
    COMPOSITE = "composite"
    CUSTOM = "custom"


class WeightingMethod(CalendarEnum):
    EQUAL = "equal"
    CALENDAR_DAYS = "calendar_days"
    BUSINESS_DAYS = "business_days"
    TRADING_DAYS = "trading_days"
    PRICING_DAYS = "pricing_days"
    FIXING_COUNT = "fixing_count"
    ELAPSED_SECONDS = "elapsed_seconds"
    DELIVERY_HOURS = "delivery_hours"
    DELIVERY_INTERVALS = "delivery_intervals"
    PEAKLOAD_HOURS = "peakload_hours"
    OFFPEAK_HOURS = "offpeak_hours"
    PHYSICAL_VOLUME = "physical_volume"
    PHYSICAL_MASS = "physical_mass"
    ENERGY = "energy"
    CONTRACTUAL_QUANTITY = "contractual_quantity"
    FLOW_WEIGHTED = "flow_weighted"
    CAPACITY_WEIGHTED = "capacity_weighted"
    PRODUCTION_WEIGHTED = "production_weighted"
    CONSUMPTION_WEIGHTED = "consumption_weighted"
    MARKET_VOLUME = "market_volume"
    CUSTOM = "custom"


class QuantityBasis(CalendarEnum):
    TOTAL_QUANTITY = "total_quantity"
    QUANTITY_PER_DAY = "quantity_per_day"
    QUANTITY_PER_HOUR = "quantity_per_hour"
    CONTINUOUS_RATE = "continuous_rate"
    CAPACITY = "capacity"
    OBSERVED_VOLUME = "observed_volume"
    CUSTOM = "custom"


class BalancePeriodType(CalendarEnum):
    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    QUARTER = "quarter"
    HALF_YEAR = "half_year"
    SEASON = "season"
    CALENDAR_YEAR = "calendar_year"
    GAS_YEAR = "gas_year"
    FINANCIAL_YEAR = "financial_year"
    DELIVERY_PERIOD = "delivery_period"
    PRICING_PERIOD = "pricing_period"
    CUSTOM = "custom"


class OperationalYearType(CalendarEnum):
    GAS = "gas"
    CROP = "crop"
    MARKETING = "marketing"
    FINANCIAL = "financial"
    WATER = "water"
    HYDROLOGICAL = "hydrological"
    COMPLIANCE = "compliance"
    VINTAGE = "vintage"
    DELIVERY = "delivery"
    PRODUCTION = "production"
    REGULATORY = "regulatory"
    AGRICULTURAL = "agricultural"
    CAPACITY = "capacity"


class FixingStatus(CalendarEnum):
    SCHEDULED = "scheduled"
    PENDING = "pending"
    ELAPSED = "elapsed"
    PUBLISHED = "published"
    CORRECTED = "corrected"
    UNAVAILABLE = "unavailable"
    SUBSTITUTED = "substituted"


class FixingAvailabilityState(CalendarEnum):
    AVAILABLE = "available"
    DUE_AWAITING_DATA = "due_awaiting_data"
    SCHEDULED = "scheduled"

    @property
    def label(self) -> str:
        return {
            FixingAvailabilityState.AVAILABLE: "Available",
            FixingAvailabilityState.DUE_AWAITING_DATA: "Due, awaiting data",
            FixingAvailabilityState.SCHEDULED: "Scheduled",
        }[self]


class HolidayTreatment(CalendarEnum):
    SKIP = "skip"
    FOLLOWING = "following"
    PRECEDING = "preceding"
    MODIFIED_FOLLOWING = "modified_following"
    MODIFIED_PRECEDING = "modified_preceding"
    NEAREST = "nearest"


class HolidayCollisionPolicy(CalendarEnum):
    KEEP_BOTH = "keep_both"
    MERGE = "merge"
    COLLAPSE_EQUAL = "collapse_equal"


class FixingWeightingBasis(CalendarEnum):
    EQUAL = "equal"
    DAY_COUNT = "day_count"
    VOLUME = "volume"
    EXPLICIT = "explicit"


PERIOD_ENUMS = tuple(
    value
    for value in tuple(globals().values())
    if isinstance(value, type)
    and issubclass(value, CalendarEnum)
    and value is not CalendarEnum
)

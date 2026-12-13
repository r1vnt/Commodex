"""Contract-selected weighting of observations in comparable units.

Calendar determines eligibility. Supply quantities and transaction volumes
in a common unit, and prices in a common quotation, before averaging.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

from ...calendar.business_days import business_days_between
from ...calendar.periods.enums import WeightingMethod
from ...calendar.periods.types import PeriodWeightSet, PricingPeriod
from ...calendar.periods.weights.base import calculate_period_weight, validate_period_weights
from ...calendar.physical.common import DeliverySchedule as PhysicalSchedule
from ...calendar.trading_days import TradingDayPolicy, count_trading_days
from ...calendar.types import DateRange, TimeInterval
from .accrual import _Number, _decimal, _number
from .delivery import _eligible
from .flow import FlowCountingMode, FlowExposure, flow_from_schedule
from .trading import TradingExposure


__all__ = [
    "WeightingMethod",
    "weighted_average",
    "normalise_weights",
    "exposure_weights",
    "exposure_weighted_average",
    "delivery_hour_weighted_average",
]


def _weights(weights: Iterable[_Number] | PeriodWeightSet) -> tuple[Fraction, ...]:
    if isinstance(weights, (Mapping, str, bytes)):
        raise TypeError("Supply weights in observation order")
    if isinstance(weights, PeriodWeightSet):
        validate_period_weights(weights)
        if not weights.is_complete:
            raise ValueError("Cannot silently renormalise an incomplete Calendar weight set")
        weights = (component.raw_weight for component in weights.component_weights)
    result = tuple(_number(w, "weight") for w in weights)
    if any(w < 0 for w in result):
        raise ValueError("Weights must be nonnegative")
    if not any(result):
        raise ValueError("Total weight must be positive")
    return result


def normalise_weights(weights: Iterable[_Number] | PeriodWeightSet) -> tuple[Decimal, ...]:
    """Return each component's share of the total exposure."""
    raw = _weights(weights)
    total = sum(raw, Fraction())
    return tuple(_decimal(w / total) for w in raw)


def weighted_average(
    values: Iterable[_Number], weights: Iterable[_Number] | PeriodWeightSet | None = None
) -> Decimal:
    """Average aligned values using raw weights. Omit weights for an arithmetic mean."""
    if isinstance(values, (Mapping, str, bytes)):
        raise TypeError("Supply observations in weight order")
    observations = tuple(_number(x, "observation") for x in values)
    if not observations:
        raise ValueError("At least one observation is required")
    if weights is None:
        return _decimal(sum(observations, Fraction()) / len(observations))
    raw = _weights(weights)
    if len(raw) != len(observations):
        raise ValueError("Each observation requires exactly one weight")
    total = sum((x * w for x, w in zip(observations, raw)), Fraction())
    return _decimal(total / sum(raw, Fraction()))


_DAY_METHODS = {
    WeightingMethod.CALENDAR_DAYS, WeightingMethod.BUSINESS_DAYS, WeightingMethod.TRADING_DAYS,
}
_AMOUNT_METHODS = {
    WeightingMethod.MARKET_VOLUME, WeightingMethod.PHYSICAL_VOLUME,
    WeightingMethod.CONTRACTUAL_QUANTITY, WeightingMethod.FLOW_WEIGHTED,
}


def _days(item, method: WeightingMethod, calendar, trading_policy: TradingDayPolicy | None) -> _Number:
    if trading_policy is not None and not isinstance(item, DateRange) and type(item) is not date:
        raise ValueError("trading_policy applies only to dates and DateRanges")
    if isinstance(item, PricingPeriod):
        return calculate_period_weight(item, method, calendar=calendar).raw_weight
    if method == WeightingMethod.TRADING_DAYS and isinstance(item, TradingExposure):
        return item.trading_dates
    if type(item) is date:
        item = DateRange(item, item + timedelta(days=1))
    if not isinstance(item, DateRange):
        raise TypeError("Day weights require dates, DateRanges or resolved periods")
    if method == WeightingMethod.CALENDAR_DAYS:
        return item.calendar_days()
    if calendar is None:
        raise ValueError("Business or trading dates require an explicit calendar")
    if method == WeightingMethod.BUSINESS_DAYS:
        return business_days_between(item, calendar=calendar)
    return count_trading_days(
        item, calendar=calendar, policy=trading_policy, return_result=True
    ).value


def _hours(item) -> Fraction:
    if isinstance(item, (int, float, Fraction, Decimal)):
        return _number(item, "hours")
    if isinstance(item, TimeInterval):
        duration = item.duration
    elif isinstance(item, FlowExposure):
        duration = item.elapsed_duration
    elif isinstance(item, TradingExposure):
        duration = item.trading_duration
    else:
        duration = _eligible(item).total_duration()
    return Fraction(duration // timedelta.resolution, 3_600_000_000)


def _measure(
    exposures: Iterable, method: WeightingMethod | str, *, calendar=None,
    trading_policy: TradingDayPolicy | None = None,
    flow_mode: FlowCountingMode | str | None = None,
    custom_measure: Callable[[object], _Number] | None = None,
) -> tuple[Fraction, ...]:
    method = WeightingMethod.from_wire(method)
    if trading_policy is not None and method != WeightingMethod.TRADING_DAYS:
        raise ValueError("trading_policy requires trading-day weighting")
    if calendar is not None and method not in (WeightingMethod.BUSINESS_DAYS, WeightingMethod.TRADING_DAYS):
        raise ValueError("calendar applies only to business or trading days")
    if custom_measure is not None and method != WeightingMethod.CUSTOM:
        raise ValueError("custom_measure requires custom weighting")
    if flow_mode is not None and method != WeightingMethod.FLOW_WEIGHTED:
        raise ValueError("flow_mode requires flow_weighted")
    if isinstance(exposures, (Mapping, str, bytes)):
        raise TypeError("Supply exposures in observation order")
    raw = []
    for item in exposures:
        if method == WeightingMethod.EQUAL:
            weight = 1
        elif method in _DAY_METHODS:
            weight = _days(item, method, calendar, trading_policy)
        elif method == WeightingMethod.DELIVERY_HOURS:
            weight = _hours(item)
        elif method == WeightingMethod.FLOW_WEIGHTED and isinstance(item, FlowExposure):
            if flow_mode is None:
                raise ValueError("Select a flow_mode for flow schedules")
            mode = FlowCountingMode(flow_mode)
            weight = _hours(item) / 24 if mode == FlowCountingMode.ELAPSED else item.flow_days(mode)
        elif method in _AMOUNT_METHODS:
            if flow_mode is not None:
                raise TypeError("flow_mode requires FlowExposure records")
            weight = item
        elif method == WeightingMethod.CUSTOM:
            weight = item if custom_measure is None else custom_measure(item)
        else:
            raise ValueError(f"Unsupported averaging method {method}")
        raw.append(weight)
    return _weights(raw)


def exposure_weights(exposures: Iterable, method: WeightingMethod | str, **options) -> tuple[Decimal, ...]:
    """Return raw exposure per observation, in input order.

    Day methods accept dates, DateRanges or Calendar periods. Delivery hours
    use elapsed eligible time. For flow schedules select flow_mode, or supply
    already integrated flow amounts. Volume and quantity use numeric totals.
    Custom weights can be supplied directly or via custom_measure(item).
    """
    return tuple(_decimal(w) for w in _measure(exposures, method, **options))


def exposure_weighted_average(
    values: Iterable[_Number], exposures: Iterable, method: WeightingMethod | str, **options
) -> Decimal:
    """Calculate a contract-selected average without rounding intermediate shares."""
    return weighted_average(values, _measure(exposures, method, **options))


def delivery_hour_weighted_average(
    daily_prices: Mapping[date, _Number], schedule,
) -> Decimal:
    """Constant-rate delivery average keyed by contractual delivery date.

    Require a price for every eligible label. Dates without eligible delivery
    have no weight, even if the price feed includes them.
    """
    if not isinstance(daily_prices, Mapping):
        raise TypeError("Expected daily prices keyed by delivery date")
    if not isinstance(schedule, FlowExposure):
        kind = None if isinstance(schedule, PhysicalSchedule) else "custom"
        schedule = flow_from_schedule(schedule, convention=kind)
    durations: dict[date, int] = {}
    for record in schedule.periods:
        label = record.delivery_date
        if label not in daily_prices:
            raise ValueError(f"Missing price for delivery date {label}")
        durations[label] = durations.get(label, 0) + record.interval.duration // timedelta.resolution
    return weighted_average((daily_prices[d] for d in durations), durations.values())

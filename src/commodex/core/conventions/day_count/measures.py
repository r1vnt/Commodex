"""Adapters from Calendar schedules to structured day-count results."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from ...calendar.business_days import business_days_between
from ...calendar.delivery_periods import delivery_schedule
from ...calendar.periods.profiles import (
    construct_delivery_intervals, operational_boundary, operational_day, require_profile,
)
from ...calendar.periods.types import (
    DeliveryProfile, PricingPeriod, PricingPeriodContext, PricingPeriodProfile,
)
from ...calendar.physical.common import DeliveryConvention
from ...calendar.types import DateRange, DeliveryPeriod, TimeInterval
from .actual import actual_days
from .delivery import _Source, _eligible, _weighted_microseconds, count_delivery_days
from .enums import CountBasis
from .flow import _decimal, _labelled_intervals
from .trading import scheduled_trading_exposure
from .types import DayCountResult


def _duration(duration):
    micros = Decimal(duration // timedelta.resolution)
    return dict(elapsed_seconds=micros / 1_000_000, hours=micros / 3_600_000_000)


def _window(start, end, profile, source):
    if type(start) is date and type(end) is date:
        if profile is None:
            return DeliveryPeriod(DateRange(start, end), timezone=source.timezone).to_utc_time_interval()
        return TimeInterval(operational_boundary(start, profile), operational_boundary(end, profile))
    return TimeInterval(start, end)


def _bound_intervals(window, profile, context):
    if context is None:
        # A directly supplied version is measured at its own availability cutoff.
        stamps = [
            stamp for item in (profile, profile.delivery_profile) if item is not None
            for stamp in (item.published_at, item.recorded_at) if stamp is not None
        ]
        if not stamps:
            raise ValueError("A published Calendar profile is required")
        cutoff = max(stamps)
        context = PricingPeriodContext(
            cutoff, cutoff, strict=False, commodity_id=profile.commodity_id,
            product_id=profile.product_id, market_id=profile.market_id,
        )
    require_profile(profile, context, on_date=operational_day(window.start, profile))
    if not window.is_empty():
        last = operational_day(window.end - timedelta.resolution, profile)
        require_profile(profile, context, on_date=last)
    return construct_delivery_intervals(window.start, window.end, profile, context)


def _delivery(start, end, basis, calendar, profile, pricing_context, weights):
    if not isinstance(calendar, (DeliveryConvention, PricingPeriodProfile, _Source)):
        raise TypeError("Expected a Calendar delivery convention, profile, period or schedule")
    if profile is not None and not isinstance(profile, DeliveryProfile):
        raise TypeError("Expected a Calendar DeliveryProfile")
    market = getattr(calendar, "convention", calendar)
    period = getattr(calendar, "period", None) or calendar
    clock = market if isinstance(market, PricingPeriodProfile) else getattr(period, "profile", None)
    if isinstance(market, DeliveryConvention):
        if basis == CountBasis.POWER_HOURS and market.kind != "power":
            raise ValueError("POWER_HOURS requires a power convention")
        if basis == CountBasis.GAS_FLOW_DAYS and market.kind != "gas":
            raise ValueError("GAS_FLOW_DAYS requires a gas convention")
    window = _window(start, end, clock, period)
    if isinstance(calendar, (DeliveryConvention, PricingPeriodProfile)):
        if profile is not None:
            clock = replace(clock, delivery_profile=profile)
        active = _bound_intervals(window, clock, pricing_context)
        days = len({slot.delivery_date for slot in _labelled_intervals(active, clock)})
    else:
        eligible = None
        if pricing_context is not None:
            raise ValueError("Resolved schedules already have a pricing context")
        if profile is not None:
            if not isinstance(period, PricingPeriod):
                raise ValueError("A delivery profile requires a versioned Calendar period")
            eligible = delivery_schedule(period, profile=profile).eligible_intervals
        active = _eligible(calendar, window=window, eligible=eligible)
        days = count_delivery_days(calendar, window=window, eligible=eligible)
    weighted = None
    if weights is not None:
        weighted = _decimal(_weighted_microseconds(active, weights) / 3_600_000_000)
    identifier = getattr(market, "convention_id", None) or getattr(clock, "profile_id", None)
    return DayCountResult(
        identifier or basis.value, start, end, basis=basis, eligible_days=days,
        calendar_id=getattr(clock, "calendar_id", None) or identifier,
        calendar_version=getattr(clock, "version", None),
        weighted_exposure=weighted, **_duration(active.total_duration()),
    )


def measure(start, end, basis, *, calendar, profile, pricing_context, weights=None):
    if basis in (CountBasis.DELIVERY_HOURS, CountBasis.DELIVERY_DAYS,
                 CountBasis.POWER_HOURS, CountBasis.GAS_FLOW_DAYS):
        if calendar is None:
            raise ValueError(f"{basis} requires a Calendar delivery convention or schedule")
        return _delivery(start, end, basis, calendar, profile, pricing_context, weights)
    if profile is not None or weights is not None:
        raise ValueError("Delivery profiles and weight bands require a delivery basis")
    if basis == CountBasis.CALENDAR_DAYS:
        return DayCountResult(basis.value, start, end, basis=basis, actual_days=actual_days(start, end))
    if basis == CountBasis.ELAPSED_HOURS:
        window = TimeInterval(start, end)
        return DayCountResult(basis.value, start, end, basis=basis,
                              **_duration(window.end - window.start))
    if calendar is None:
        raise ValueError(f"{basis} requires a calendar")
    metadata = dict(calendar_id=getattr(calendar, "calendar_id", None),
                    calendar_version=getattr(calendar, "version", None))
    if basis == CountBasis.BUSINESS_DAYS:
        days = business_days_between(start, end, calendar=calendar)
        return DayCountResult(basis.value, start, end, basis=basis, eligible_days=days, **metadata)
    trading = scheduled_trading_exposure(start, end, calendar=calendar)
    return DayCountResult(basis.value, start, end, basis=basis,
                          eligible_days=trading.trading_dates, **metadata,
                          **_duration(trading.trading_duration))

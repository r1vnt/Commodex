"""Resolve spot dates offline. A failed stage leaves independent milestones intact."""

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

from ....core.calendar.business_days import add_business_days, next_business_day
from ....core.calendar.exceptions import CommodityCalendarError
from ....core.calendar.periods.profiles import local_boundary, operational_day
from ....core.calendar.periods.resolution import resolve_pricing_period
from ....core.calendar.periods.types import PricingPeriod, PricingPeriodProfile
from ....core.calendar.tenors import CustomTenor
from ....core.calendar.timezones import get_timezone
from ....core.calendar.types import UTCTimestamp
from ...cashflows.schedules.base import PaymentTrigger
from ...cashflows.schedules.payment_dates import determine_payment_date
from ...cashflows.schedules.payment_lags import PaymentLagBasis
from ..context import SpotContext
from ..conventions import SpotConvention, select_spot_convention
from ..delivery.dates import SpotDates
from ..enums import DeliveryTiming
from ..exceptions import MissingSpotInputError, SpotResolutionError, SpotValidationError


@dataclass(frozen=True, slots=True)
class SpotDateResolution:
    dates: SpotDates
    convention: SpotConvention | None = None
    delivery_period: PricingPeriod | None = None
    unresolved: tuple[str, ...] = ()

    @property
    def is_resolved(self):
        return not self.unresolved

    @property
    def is_spot(self) -> bool | None:
        return self.convention.is_spot if self.convention else None


def _calendar(ref, context, day):
    if ref is None or context.calendar_resolver is None:
        raise MissingSpotInputError("Calendar reference and resolver required")
    calendar = context.calendar_resolver.resolve(
        ref.calendar_id, version=ref.version, effective_date=day, as_of=context.as_of,
    )
    if calendar is None:
        raise MissingSpotInputError(f"Unavailable calendar {ref.calendar_id}")
    return calendar


def _period(value, profile, dates, context, purpose):
    if context.as_of is None:
        raise MissingSpotInputError("Period resolution requires knowledge time")
    reference = dates.execution_timestamp
    if reference is None:
        if isinstance(value, str):
            raise MissingSpotInputError("Relative periods require an execution timestamp")
        reference = local_boundary(dates.trade_date, profile.day_boundary, profile)
    # Customer profiles need visible provenance but need not be independently verified.
    return resolve_pricing_period(
        value, profile=profile, reference_timestamp=reference, as_of=context.as_of,
        purpose=purpose, strict=False, commodity_id=context.commodity_id,
        market_id=context.market_id, product_id=context.product_id,
    )


def _delivery(rule, dates, context, cycle):
    spec = rule.delivery_rule
    timing = spec.timing
    if type(cycle) is not int or cycle < 0 or (cycle and timing != DeliveryTiming.ROLLING_SPOT):
        raise SpotValidationError("Invalid rolling cycle")
    if dates.delivery_commencement is not None and dates.delivery_completion is not None:
        return dates, None
    profile = rule.delivery_profile
    day = dates.trade_date
    execution = dates.execution_timestamp
    if profile and execution:
        day = operational_day(UTCTimestamp(execution), profile)
    if rule.trade_cutoff:
        if not execution or not rule.timezone:
            raise MissingSpotInputError("Trade cutoff requires execution time and timezone")
        clock = PricingPeriodProfile(profile_id=rule.convention_id, timezone=rule.timezone)
        cutoff = local_boundary(dates.trade_date, rule.trade_cutoff.local_time, clock)
        if UTCTimestamp(execution).value >= cutoff.value:
            day = next_business_day(dates.trade_date, _calendar(rule.trading_calendar, context, dates.trade_date))
            if timing in (DeliveryTiming.WITHIN_DAY, DeliveryTiming.IMMEDIATE, DeliveryTiming.WEEKEND):
                raise SpotResolutionError("Execution outside the configured delivery cutoff")
    period = None
    if timing == DeliveryTiming.IMMEDIATE:
        start = end = dates.acceptance_date if spec.on_acceptance else execution
        if start is None:
            raise MissingSpotInputError("Immediate delivery requires its execution or acceptance event")
    elif timing in (DeliveryTiming.CARGO_WINDOW, DeliveryTiming.CUSTOM):
        window = spec.window
        if timing == DeliveryTiming.CARGO_WINDOW and window is None:
            window = dates.loading_window
        if window:
            start, end = window.start.value, window.end.value
        elif spec.delivery_date:
            start = end = spec.delivery_date
        else:
            raise MissingSpotInputError("Missing contractual delivery date or window")
    elif timing in (DeliveryTiming.WEEKEND, DeliveryTiming.WITHIN_DAY):
        if not profile:
            raise MissingSpotInputError("A delivery period profile is required")
        code = "WE" if timing == DeliveryTiming.WEEKEND else "WD"
        period = _period(code, profile, dates, context, "delivery")
        start, end = period.start.value, period.end.value
    else:
        offset = spec.offset_days
        if timing == DeliveryTiming.SAME_DAY:
            offset = 0
        elif timing in (DeliveryTiming.NEXT_DAY, DeliveryTiming.NEXT_BUSINESS_DAY):
            offset = 1
        elif timing == DeliveryTiming.DAY_AHEAD and offset is None:
            offset = 1
        elif timing == DeliveryTiming.ROLLING_SPOT:
            if spec.renewal_days is None:
                raise MissingSpotInputError("Missing rolling renewal interval")
            if offset is not None:
                offset += cycle * spec.renewal_days
        if offset is None:
            raise MissingSpotInputError("Missing contractual delivery offset")
        if timing == DeliveryTiming.NEXT_BUSINESS_DAY or spec.business_days:
            start = add_business_days(day, offset, _calendar(rule.delivery_calendar, context, day))
        else:
            start = day + timedelta(days=offset)
        # Date-only completion is the final delivery label. Instants use Calendar's exclusive end.
        end = start + timedelta(days=spec.duration_days - 1)
        if profile:
            period = _period(CustomTenor(start, end + timedelta(days=1)), profile, dates, context, "delivery")
            start, end = period.start.value, period.end.value
    for supplied, computed in ((dates.delivery_commencement, start), (dates.delivery_completion, end)):
        if supplied is not None and supplied != computed:
            raise SpotResolutionError("Partial delivery dates conflict with the convention")
    return replace(dates, delivery_commencement=start, delivery_completion=end), period


def _payment(rule, dates, context, triggers):
    def local_date(value):
        if isinstance(value, datetime):
            zone = rule.timezone or (rule.delivery_profile and rule.delivery_profile.timezone)
            if not zone:
                raise MissingSpotInputError("Timestamp payment trigger requires a timezone")
            return value.astimezone(get_timezone(zone)).date()
        return value

    anchors = {
        PaymentTrigger.TRADE_DATE: dates.trade_date,
        PaymentTrigger.CONTRACT_EFFECTIVE_DATE: dates.contract_effective_date,
        PaymentTrigger.DELIVERY_COMMENCEMENT: dates.delivery_commencement,
        PaymentTrigger.DELIVERY_COMPLETION: dates.delivery_completion,
        PaymentTrigger.QUALITY_INSPECTION: dates.inspection_date,
        PaymentTrigger.CONTRACT_ACCEPTANCE: dates.acceptance_date,
        PaymentTrigger.INVOICE_RECEIPT: dates.invoice_receipt_date,
    }
    trigger = rule.payment_rule.trigger
    anchor = triggers.get(trigger, anchors.get(trigger))
    if anchor is None:
        raise MissingSpotInputError(f"Missing payment trigger {trigger.value}")
    calendar = _calendar(rule.payment_calendar, context, dates.trade_date)
    trading = None
    if rule.payment_rule.lag.basis == PaymentLagBasis.TRADING_DAYS:
        trading = _calendar(rule.trading_calendar, context, dates.trade_date)
    result = determine_payment_date(
        rule.payment_rule, trigger_dates={trigger: local_date(anchor)}, calendar=calendar, trading_calendar=trading,
    )
    return replace(dates, payment_due_date=result.adjusted_date)


_FAILURES = (SpotResolutionError, CommodityCalendarError, LookupError, ValueError)


def resolve_spot_dates(dates: SpotDates, *, conventions=(), context: SpotContext,
                       convention_id=None, version=None, cycle=0, payment_triggers=None) -> SpotDateResolution:
    """Select one eligible convention, then resolve independent dates without using system time."""
    if isinstance(conventions, SpotConvention):
        conventions = (conventions,)
    try:
        rule = select_spot_convention(conventions, dates.trade_date, context, convention_id=convention_id, version=version)
    except SpotResolutionError as exc:
        return SpotDateResolution(dates, unresolved=(str(exc),))
    if not rule.is_spot:
        return SpotDateResolution(dates, rule, unresolved=("Market convention excludes spot classification",))
    errors = []
    period = None
    if dates.pricing_period and (context.as_of is None or dates.pricing_period.as_of.value > context.as_of.value):
        dates = replace(dates, pricing_period=None)
        if not rule.pricing_rule:
            errors.append("pricing: supplied period unavailable at the knowledge cutoff")
    if rule.pricing_rule and dates.pricing_period is None:
        try:
            pricing = _period(rule.pricing_rule.period, rule.pricing_rule.profile, dates, context, "pricing")
            dates = replace(dates, pricing_period=pricing)
        except _FAILURES as exc:
            errors.append(f"pricing: {exc}")
    try:
        dates, period = _delivery(rule, dates, context, cycle)
    except _FAILURES as exc:
        errors.append(f"delivery: {exc}")
    if rule.payment_rule and dates.payment_due_date is None:
        try:
            dates = _payment(rule, dates, context, payment_triggers or {})
        except _FAILURES as exc:
            errors.append(f"payment: {exc}")
    return SpotDateResolution(dates, rule, period, tuple(errors))

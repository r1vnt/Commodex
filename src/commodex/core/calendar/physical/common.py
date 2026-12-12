"""Shared physical delivery labels and UTC settlement intervals."""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from datetime import date, timedelta
from fractions import Fraction

from ..delivery_periods import resolve_delivery_period
from ..periods.exceptions import (
    IncompatiblePeriodError,
    IncompatibleResolutionError,
    InvalidPeriodBoundaryError,
)
from ..periods.profiles import operational_boundary, operational_day
from ..periods.types import PricingPeriod, PricingPeriodProfile, period_hash, text
from ..periods.weights.base import as_decimal, microseconds
from ..types import IntervalSet, TimeInterval


@dataclass(frozen=True, slots=True)
class DeliveryConvention:
    convention_id: str
    profile: PricingPeriodProfile
    kind: str
    resolution: timedelta = timedelta(hours=1)
    system_id: str | None = None
    region_id: str | None = None

    def __post_init__(self):
        text(self.convention_id)
        text(self.kind)
        if not isinstance(self.profile, PricingPeriodProfile):
            raise TypeError("Expected a versioned PricingPeriodProfile.")
        if not isinstance(self.resolution, timedelta) or self.resolution <= timedelta():
            raise IncompatibleResolutionError("Settlement resolution must be positive.")

    @property
    def version(self):
        return self.profile.version


@dataclass(frozen=True, slots=True)
class DeliveryInterval:
    interval: TimeInterval
    delivery_date: date
    settlement_period: int
    timezone: str
    convention_id: str
    convention_version: str

    def __post_init__(self):
        if not isinstance(self.interval, TimeInterval) or self.interval.is_empty():
            raise InvalidPeriodBoundaryError("Delivery intervals must be nonempty.")
        if type(self.delivery_date) is not date:
            raise TypeError("Delivery labels must be dates.")
        if type(self.settlement_period) is not int or self.settlement_period < 1:
            raise IncompatibleResolutionError("Settlement numbering begins at one.")
        text(self.convention_id)
        text(self.convention_version)

    @property
    def start(self):
        return self.interval.start

    @property
    def end(self):
        return self.interval.end

    @property
    def duration(self):
        return self.interval.duration

    @property
    def hours(self):
        return as_decimal(Fraction(microseconds(self.duration), 3600000000))

    @property
    def local_start(self):
        return self.start.to_local(self.timezone)

    @property
    def local_end(self):
        return self.end.to_local(self.timezone)


@dataclass(frozen=True, slots=True)
class DeliverySchedule:
    period: PricingPeriod
    convention: DeliveryConvention
    intervals: tuple[DeliveryInterval, ...]
    resolution: timedelta
    content_hash: str = field(init=False)

    def __post_init__(self):
        object.__setattr__(self, "intervals", tuple(self.intervals))
        if self.period.purpose.value != "delivery":
            raise IncompatiblePeriodError(
                "Physical schedules need delivery-purpose periods."
            )
        if not isinstance(self.resolution, timedelta) or self.resolution <= timedelta():
            raise IncompatibleResolutionError("Settlement resolution must be positive.")
        if any(a.end > b.start for a, b in zip(self.intervals, self.intervals[1:])):
            raise InvalidPeriodBoundaryError(
                "Delivery intervals must be ordered and disjoint."
            )
        if any(
            i.convention_id != self.convention.convention_id
            or i.convention_version != self.convention.version
            for i in self.intervals
        ):
            raise IncompatiblePeriodError("Settlement convention metadata conflicts.")
        if (
            IntervalSet(i.interval for i in self.intervals)
            != self.period.eligible_intervals
        ):
            raise InvalidPeriodBoundaryError(
                "Schedule must cover exactly the eligible delivery mask."
            )
        object.__setattr__(self, "content_hash", period_hash(self))

    @property
    def hours(self):
        return elapsed_hours(self.period)

    @property
    def is_projected(self):
        return self.period.is_projected


def resolve_physical_period(value, convention, *, context):
    if not isinstance(convention, DeliveryConvention):
        raise TypeError("Expected DeliveryConvention.")
    if isinstance(value, PricingPeriod):
        if value.as_of != context.as_of:
            raise IncompatiblePeriodError(
                "Resolve pricing and delivery at the same information cutoff."
            )
        for key in ("commodity_id", "product_id", "market_id"):
            if getattr(value, key) is not None and getattr(value, key) != getattr(
                context, key
            ):
                raise IncompatiblePeriodError(
                    "Physical context conflicts with the pricing-period identity."
                )
        value = value.tenor
    return resolve_delivery_period(value, context=context, profile=convention.profile)


def elapsed_hours(value):
    period = value.period if isinstance(value, DeliverySchedule) else value
    return as_decimal(
        Fraction(
            sum(microseconds(i.duration) for i in period.eligible_intervals), 3600000000
        )
    )


def iter_delivery_intervals(
    period,
    convention,
    *,
    resolution=None,
    partial_policy="raise",
    max_intervals=1000000,
):
    """Number UTC slots within each labelled operational day, retaining DST folds."""
    resolution = convention.resolution if resolution is None else resolution
    if not isinstance(resolution, timedelta) or resolution <= timedelta():
        raise IncompatibleResolutionError("Resolution must be a positive timedelta.")
    if partial_policy not in ("raise", "clip"):
        raise IncompatibleResolutionError(
            "Partial slots require explicit clip or raise policy."
        )
    if type(max_intervals) is not int or not 1 <= max_intervals <= 1000000:
        raise IncompatibleResolutionError("Invalid interval materialisation bound.")
    if period.profile != convention.profile:
        raise IncompatiblePeriodError("Period and convention profiles differ.")
    if period.eligible_intervals.is_empty():
        return
    eligible = tuple(period.eligible_intervals)
    starts = [i.start for i in eligible]
    ends = [i.end for i in eligible]
    label = operational_day(period.start, convention.profile)
    count = 0
    scanned = 0
    while operational_boundary(label, convention.profile) < period.end:
        beginning = operational_boundary(label, convention.profile)
        ending = operational_boundary(label + timedelta(days=1), convention.profile)
        current = beginning
        ordinal = 1
        while current < ending:
            scanned += 1
            if scanned > max_intervals:
                raise IncompatibleResolutionError(
                    "Settlement grid exceeds its bounded size."
                )
            stop = min(current + resolution, ending)
            slot = TimeInterval(current, stop)
            for index in range(bisect_right(ends, current), bisect_left(starts, stop)):
                piece = eligible[index].intersection(slot)
                if partial_policy == "raise" and (
                    piece != slot or stop - current != resolution
                ):
                    raise IncompatibleResolutionError(
                        "A delivery boundary cuts a settlement slot; explicitly authorise clipping."
                    )
                count += 1
                if count > max_intervals:
                    raise IncompatibleResolutionError(
                        "Settlement schedule exceeds its bounded size."
                    )
                yield DeliveryInterval(
                    piece,
                    label,
                    ordinal,
                    period.timezone,
                    convention.convention_id,
                    convention.version,
                )
            current = stop
            ordinal += 1
        label += timedelta(days=1)


def build_delivery_schedule(
    value,
    convention,
    *,
    context,
    resolution=None,
    partial_policy="raise",
    max_intervals=1000000,
):
    period = resolve_physical_period(value, convention, context=context)
    resolution = convention.resolution if resolution is None else resolution
    intervals = tuple(
        iter_delivery_intervals(
            period,
            convention,
            resolution=resolution,
            partial_policy=partial_policy,
            max_intervals=max_intervals,
        )
    )
    return DeliverySchedule(period, convention, intervals, resolution)

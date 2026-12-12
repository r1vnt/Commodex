"""Rate integration and fixed-total allocation over the shared delivery mask.

Profiles use absolute intervals. Ambiguous repeated local hours must be resolved
before constructing a point; they cannot overwrite one another in a clock map.
"""

import itertools
from dataclasses import dataclass
from decimal import Decimal, localcontext
from fractions import Fraction

from ..lifecycle.types import instant
from ..periods.exceptions import (
    HistoricalPeriodCoverageError,
    InvalidPeriodWeightError,
    MissingQuantityProfileError,
)
from ..periods.types import decimal, text
from ..periods.weights.base import as_decimal, day_measure, microseconds
from ..types import IntervalSet, TimeInterval, UTCTimestamp
from .common import DeliverySchedule


def _quantity(value):
    from ...units.registry import get_active_registry, validate_registry_quantity

    validate_registry_quantity(value, allow_unit=False)
    if not hasattr(value, "magnitude") or not hasattr(value, "units"):
        raise TypeError("Supply a scalar Commodex quantity.")
    magnitude = value.magnitude
    if isinstance(magnitude, bool) or not isinstance(magnitude, (int, float, Decimal)):
        raise TypeError("Physical profiles require scalar real quantities.")
    magnitude = decimal(str(magnitude))
    return get_active_registry().Quantity(magnitude, value.units)


def _period(value):
    return value.period if isinstance(value, DeliverySchedule) else value


def integrate_constant_rate(value, rate, *, target_unit=None):
    from ...units.registry import get_active_registry

    period = _period(value)
    rate = _quantity(rate)
    hours = as_decimal(
        Fraction(
            sum(microseconds(i.duration) for i in period.eligible_intervals), 3600000000
        )
    )
    with localcontext() as ctx:
        ctx.prec = 50
        result = rate * get_active_registry().Quantity(hours, "hour")
        return result if target_unit is None else result.to(target_unit)


def allocate_daily_quantity(
    value, quantity, *, target_unit=None, allow_partial_days=False
):
    """A fixed full-day amount stays fixed on 23/25-hour gas delivery days."""
    period = _period(value)
    quantity = _quantity(quantity)
    if not allow_partial_days:
        from ..periods.decomposition import decompose_period

        for day in decompose_period(period, frequency="daily"):
            if day.is_partial or day_measure(day, day.eligible_intervals) != 1:
                raise InvalidPeriodWeightError(
                    "A partial gas day needs an explicit allocation policy."
                )
    days = as_decimal(day_measure(period, period.eligible_intervals))
    with localcontext() as ctx:
        ctx.prec = 50
        result = quantity * days
        return result if target_unit is None else result.to(target_unit)


@dataclass(frozen=True, slots=True)
class ProfilePoint:
    interval: TimeInterval
    magnitude: Decimal
    unit: str
    published_at: UTCTimestamp
    recorded_at: UTCTimestamp
    is_projected: bool = False

    def __post_init__(self):
        if not isinstance(self.interval, TimeInterval) or self.interval.is_empty():
            raise InvalidPeriodWeightError(
                "Profile points require nonempty UTC intervals."
            )
        object.__setattr__(self, "magnitude", decimal(self.magnitude))
        text(self.unit)
        for key in ("published_at", "recorded_at"):
            object.__setattr__(self, key, instant(getattr(self, key)))
        if type(self.is_projected) is not bool:
            raise TypeError("Projection status must be bool.")


@dataclass(frozen=True, slots=True)
class LoadProfile:
    profile_id: str
    points: tuple[ProfilePoint, ...]
    basis: str
    weight_basis: str | None = None
    version: str = "1"

    def __post_init__(self):
        text(self.profile_id)
        text(self.version)
        supplied = tuple(self.points)
        if any(not isinstance(p, ProfilePoint) for p in supplied):
            raise TypeError("Load profile points must be ProfilePoint records.")
        points = tuple(sorted(supplied, key=lambda p: p.interval.start))
        object.__setattr__(self, "points", points)
        if any(
            a.interval.end > b.interval.start for a, b in itertools.pairwise(points)
        ):
            raise InvalidPeriodWeightError(
                "Profile points overlap; repeated hours need distinct absolute intervals."
            )
        if self.basis not in ("rate", "relative_weights"):
            raise InvalidPeriodWeightError(
                "Profile basis must be rate or relative_weights."
            )
        if self.basis == "relative_weights":
            if self.weight_basis not in ("elapsed", "per_interval"):
                raise InvalidPeriodWeightError(
                    "Specify elapsed or per_interval relative weights."
                )
            if any(p.magnitude < 0 or p.unit != "1" for p in points):
                raise InvalidPeriodWeightError(
                    "Allocation weights must be nonnegative and dimensionless."
                )


@dataclass(frozen=True, slots=True)
class ProfileQuantity:
    interval: TimeInterval
    magnitude: Decimal
    unit: str

    def __post_init__(self):
        if not isinstance(self.interval, TimeInterval) or self.interval.is_empty():
            raise InvalidPeriodWeightError(
                "Allocated quantities require nonempty absolute intervals."
            )
        object.__setattr__(self, "magnitude", decimal(self.magnitude))
        text(self.unit)


@dataclass(frozen=True, slots=True)
class AppliedLoadProfile:
    profile_id: str
    profile_version: str
    period_id: str
    quantities: tuple[ProfileQuantity, ...]
    total_magnitude: Decimal
    unit: str
    as_of: UTCTimestamp
    is_projected: bool

    def __post_init__(self):
        object.__setattr__(self, "quantities", tuple(self.quantities))
        object.__setattr__(self, "total_magnitude", decimal(self.total_magnitude))
        object.__setattr__(self, "as_of", instant(self.as_of))
        text(self.unit)
        if any(q.unit != self.unit for q in self.quantities) or sum(
            (Fraction(q.magnitude) for q in self.quantities), Fraction(0)
        ) != Fraction(self.total_magnitude):
            raise InvalidPeriodWeightError(
                "Allocated quantities must conserve the stated total in one unit."
            )

    def total_quantity(self):
        from ...units.registry import get_active_registry

        return get_active_registry().Quantity(self.total_magnitude, self.unit)


def apply_load_profile(
    value,
    profile,
    *,
    target_unit,
    total_quantity=None,
    missing="raise",
    allow_projected=False,
):
    from ...units.registry import get_active_registry

    period = _period(value)
    if missing not in ("raise", "zero"):
        raise InvalidPeriodWeightError(
            "Missing profile policy must be raise or explicit zero."
        )
    if profile.basis == "rate" and total_quantity is not None:
        raise InvalidPeriodWeightError(
            "A rate profile does not allocate a fixed total."
        )
    if profile.basis == "relative_weights" and total_quantity is None:
        raise MissingQuantityProfileError(
            "Relative weights need an explicit fixed quantity."
        )
    covered = IntervalSet()
    entries = []
    projected = period.is_projected
    for point in profile.points:
        selected = period.eligible_intervals.intersection(point.interval)
        if selected.is_empty():
            continue
        if max(point.published_at, point.recorded_at) > period.as_of:
            raise HistoricalPeriodCoverageError(
                "Profile point was unavailable at the decision timestamp."
            )
        if point.is_projected and not allow_projected:
            raise HistoricalPeriodCoverageError(
                "Projected profile values require permission."
            )
        projected |= point.is_projected
        covered = covered.union(selected)
        for interval in selected:
            if profile.basis == "rate":
                rate = get_active_registry().Quantity(point.magnitude, point.unit)
                with localcontext() as ctx:
                    ctx.prec = 50
                    amount = (
                        (
                            rate
                            * get_active_registry().Quantity(
                                as_decimal(
                                    Fraction(
                                        microseconds(interval.duration), 3600000000
                                    )
                                ),
                                "hour",
                            )
                        )
                        .to(target_unit)
                        .magnitude
                    )
                entries.append((interval, Fraction(amount)))
            else:
                if (
                    profile.weight_basis == "per_interval"
                    and interval != point.interval
                ):
                    raise InvalidPeriodWeightError(
                        "Per-interval weights must align with complete eligible profile points."
                    )
                weight = Fraction(point.magnitude) * (
                    microseconds(interval.duration)
                    if profile.weight_basis == "elapsed"
                    else 1
                )
                entries.append((interval, weight))
    if period.eligible_intervals.difference(covered) and missing == "raise":
        raise MissingQuantityProfileError(
            "Profile does not cover every eligible delivery interval."
        )
    entries.sort(key=lambda pair: pair[0].start)
    if profile.basis == "relative_weights":
        total = _quantity(total_quantity).to(target_unit).magnitude
        denominator = sum((weight for interval, weight in entries), Fraction(0))
        if denominator <= 0:
            raise InvalidPeriodWeightError(
                "Fixed-total allocation has zero eligible weight."
            )
        entries = [
            (interval, Fraction(total) * weight / denominator)
            for interval, weight in entries
        ]
    else:
        total = as_decimal(sum((amount for interval, amount in entries), Fraction(0)))
    amounts = [as_decimal(amount) for interval, amount in entries]
    # Compute the residual exactly, including digits beyond the ordinary public
    # precision, so an arbitrary allocation count cannot change the fixed total.
    if amounts:
        correction = max(range(len(amounts)), key=lambda index: abs(entries[index][1]))
        amounts[correction] = as_decimal(
            Fraction(total)
            - sum(
                (Fraction(a) for index, a in enumerate(amounts) if index != correction),
                Fraction(0),
            ),
            precision=1100,
        )
    quantities = tuple(
        ProfileQuantity(interval, amount, target_unit)
        for (interval, raw), amount in zip(entries, amounts)
    )
    return AppliedLoadProfile(
        profile.profile_id,
        profile.version,
        period.period_id,
        quantities,
        total,
        target_unit,
        period.as_of,
        projected,
    )


def profile_from_local_times(
    profile_id,
    values,
    *,
    timezone,
    basis,
    published_at,
    recorded_at,
    ambiguous="raise",
    nonexistent="raise",
    weight_basis=None,
):
    """Resolve explicit local start/end pairs; folds require explicit policies.

    Each input is (naive_start, naive_end, magnitude, unit). For individually
    folded hours, construct ProfilePoint using explicit aware UTC instants.
    """
    from ..types import LocalTimestamp

    points = []
    for start, end, magnitude, unit in values:
        a = LocalTimestamp(start, timezone).to_utc(
            ambiguous=ambiguous, nonexistent=nonexistent
        )
        b = LocalTimestamp(end, timezone).to_utc(
            ambiguous=ambiguous, nonexistent=nonexistent
        )
        points.append(
            ProfilePoint(TimeInterval(a, b), magnitude, unit, published_at, recorded_at)
        )
    return LoadProfile(profile_id, tuple(points), basis, weight_basis)

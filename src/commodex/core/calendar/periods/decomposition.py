from dataclasses import dataclass, replace
from datetime import timedelta

from ..calendar_days import (
    add_months,
    start_of_half_year,
    start_of_month,
    start_of_quarter,
    start_of_week,
    start_of_year,
)
from ..types import IntervalSet, TimeInterval
from .arithmetic import compatible, derive_period
from .enums import PeriodType
from .exceptions import *
from .profiles import operational_boundary, operational_day


@dataclass(frozen=True, slots=True)
class PeriodDecomposition:
    components: tuple[object, ...]
    residuals: tuple[object, ...]
    is_complete: bool

    def __post_init__(self):
        object.__setattr__(self, "components", tuple(self.components))
        object.__setattr__(self, "residuals", tuple(self.residuals))


def validate_period_partition(parent, components, *, require_complete=True):
    components = tuple(components)
    compatible(parent, *components)
    if len({p.period_id for p in components}) != len(components):
        raise OverlappingComponentsError("Duplicate partition components.")
    seen = IntervalSet()
    for component in sorted(components, key=lambda p: p.start):
        if not component.eligible_intervals.difference(
            parent.eligible_intervals
        ).is_empty():
            raise InvalidPartitionError(
                "Component includes time outside its parent eligibility."
            )
        if not seen.intersection(component.eligible_intervals).is_empty():
            raise OverlappingComponentsError(
                "Partition components overlap in eligible time."
            )
        seen = seen.union(component.eligible_intervals)
    if require_complete and seen != parent.eligible_intervals:
        raise MissingComponentError(
            "Components do not cover the complete parent eligibility."
        )
    return True


def iter_decompose_period(
    period,
    *,
    frequency=PeriodType.MONTHLY,
    resolution=None,
    partial_policy="preserve",
    max_components=100000,
):
    if partial_policy not in ("preserve", "full_only", "reject", "explicit_residual"):
        raise InvalidPartitionError("Unknown partial-component policy.")
    if type(max_components) is not int or not 1 <= max_components <= 1000000:
        raise InvalidPartitionError("Invalid materialisation bound.")
    if resolution is not None:
        if not isinstance(resolution, timedelta) or resolution <= timedelta():
            raise IncompatibleResolutionError(
                "Fixed decomposition resolution must be a positive timedelta."
            )
        current = period.start
        count = 0
        while current < period.end:
            end = min(current + resolution, period.end)
            partial = end - current != resolution
            if partial and partial_policy == "reject":
                raise InvalidPartitionError(
                    "A partial fixed-duration component remains."
                )
            if partial_policy != "full_only" or not partial:
                count += 1
                if count > max_components:
                    raise InvalidPartitionError(
                        "Decomposition exceeds its component bound."
                    )
                yield replace(
                    derive_period(
                        period,
                        current,
                        end,
                        period.eligible_intervals.intersection(
                            TimeInterval(current, end)
                        ),
                        operation="fixed_partition",
                        period_type=PeriodType.INTRADAY,
                    ),
                    is_partial=partial,
                )
            current = end
        return
    kind = PeriodType.from_wire(frequency)
    if period.profile is None:
        raise MissingPeriodContextError(
            "Calendar decomposition needs the original operational boundary profile."
        )
    profile = period.profile
    label = operational_day(period.start, profile)
    if kind == PeriodType.MONTHLY:
        day = start_of_month(label)
        step = lambda d: add_months(d, 1)
    elif kind == PeriodType.QUARTERLY:
        day = start_of_quarter(label)
        step = lambda d: add_months(d, 3)
    elif kind == PeriodType.HALF_YEARLY:
        day = start_of_half_year(label)
        step = lambda d: add_months(d, 6)
    elif kind == PeriodType.ANNUAL:
        day = start_of_year(label)
        step = lambda d: add_months(d, 12)
    elif kind == PeriodType.WEEKLY:
        day = start_of_week(label, week_start=profile.week_start)
        step = lambda d: d + timedelta(days=7)
    elif kind == PeriodType.DAILY:
        day = label
        step = lambda d: d + timedelta(days=1)
    elif kind == PeriodType.SEASONAL:
        from ..tenors import Season

        spans = sorted(
            (
                s.to_date_range()
                for definition in profile.seasons
                for year in range(
                    max(1, label.year - 1),
                    min(9999, operational_day(period.end, profile).year + 1) + 1,
                )
                for s in (Season(year, definition.name, definition),)
            ),
            key=lambda r: r.start,
        )
        seen = IntervalSet()
        count = 0
        for span in spans:
            a, b = (
                operational_boundary(span.start, profile),
                operational_boundary(span.end, profile),
            )
            if a >= period.end or b <= period.start:
                continue
            start, end = max(a, period.start), min(b, period.end)
            selected = period.eligible_intervals.intersection(TimeInterval(start, end))
            if seen.intersection(selected):
                raise OverlappingComponentsError(
                    "Season definitions overlap in the parent period."
                )
            seen = seen.union(selected)
            partial = start != a or end != b
            if partial and partial_policy == "reject":
                raise InvalidPartitionError("Partial seasonal component.")
            if partial_policy == "full_only" and partial:
                continue
            count += 1
            if count > max_components:
                raise InvalidPartitionError("Season decomposition exceeds its bound.")
            yield replace(
                derive_period(
                    period,
                    start,
                    end,
                    selected,
                    operation="season_partition",
                    period_type=kind,
                ),
                tenor=span,
                is_partial=partial,
            )
        return
    else:
        raise UnsupportedPeriodTypeError(
            "This decomposition needs explicit durations or contractual component boundaries."
        )
    count = 0
    while operational_boundary(day, profile) < period.end:
        following = step(day)
        a, b = (
            operational_boundary(day, profile),
            operational_boundary(following, profile),
        )
        start, end = max(a, period.start), min(b, period.end)
        partial = start != a or end != b
        if start < end:
            if partial and partial_policy == "reject":
                raise InvalidPartitionError(
                    "Period does not align to complete calendar components."
                )
            if partial_policy != "full_only" or not partial:
                count += 1
                if count > max_components:
                    raise InvalidPartitionError(
                        "Decomposition exceeds its component bound."
                    )
                from .. import tenors as canonical

                identity = TimeInterval(start, end)
                if not partial:
                    if kind == PeriodType.MONTHLY:
                        identity = canonical.YearMonth(day.year, day.month)
                    elif kind == PeriodType.QUARTERLY:
                        identity = canonical.YearQuarter(
                            day.year, (day.month - 1) // 3 + 1
                        )
                    elif kind == PeriodType.HALF_YEARLY:
                        identity = canonical.YearHalf(
                            day.year, (day.month - 1) // 6 + 1
                        )
                    elif kind == PeriodType.ANNUAL:
                        identity = canonical.CalendarYear(day.year)
                    elif kind == PeriodType.DAILY:
                        identity = canonical.DailyTenor(day)
                    elif kind == PeriodType.WEEKLY:
                        iso = day.isocalendar()
                        if profile.week_start == 0:
                            identity = canonical.ISOWeek(iso.year, iso.week)
                yield replace(
                    derive_period(
                        period,
                        start,
                        end,
                        period.eligible_intervals.intersection(
                            TimeInterval(start, end)
                        ),
                        operation=f"{kind.value}_partition",
                        period_type=kind,
                    ),
                    tenor=identity,
                    is_partial=partial,
                )
        day = following


def decompose_period(
    period,
    *,
    frequency=PeriodType.MONTHLY,
    resolution=None,
    partial_policy="preserve",
    max_components=100000,
    return_result=False,
):
    # Preserve partials internally so omitted coverage is explicit in the result.
    internal = (
        "preserve"
        if partial_policy in ("full_only", "explicit_residual")
        else partial_policy
    )
    values = tuple(
        iter_decompose_period(
            period,
            frequency=frequency,
            resolution=resolution,
            partial_policy=internal,
            max_components=max_components,
        )
    )
    validate_period_partition(period, values)
    if partial_policy in ("full_only", "explicit_residual"):
        components = tuple(p for p in values if not p.is_partial)
        residuals = tuple(p for p in values if p.is_partial)
        return PeriodDecomposition(components, residuals, not residuals)
    return PeriodDecomposition(values, (), True) if return_result else values


def expand_period(period, **options):
    return iter_decompose_period(period, **options)


partition_period = decompose_period

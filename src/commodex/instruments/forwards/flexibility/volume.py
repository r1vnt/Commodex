"""Volume flexibility: per-period and cumulative quantity limits at several levels at once.

``Q_min,t <= Q_t <= Q_max,t`` at each level (hourly, daily, weekly, monthly,
quarterly, seasonal, annual, contract lifetime) is checked simultaneously,
so a quantity that satisfies a daily limit but breaks an annual one is
reported. Maximums are checked at once. A minimum is checked once its
period has ended; while it is open, it is reported as infeasible if even
taking the per-interval capacity in every remaining interval could not
reach it.

Elections are supplied records (:func:`resolve_volume_elections` applies
them in order and rejects any that would break a limit). Choosing optimal
volumes belongs to later options and optimisation code.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

from ....core.calendar.types import TimeInterval
from ....core.conventions.contract import SwingPeriodUnit, SwingRightsRule
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from ..quantities.flow_based import IntervalQuantity
from .rights import aware

__all__ = [
    "VolumeCheck",
    "VolumeElection",
    "VolumeElectionResult",
    "VolumeFlexibility",
    "VolumeLevel",
    "VolumeLimit",
    "VolumeViolation",
    "resolve_volume_elections",
    "validate_volumes",
]


class VolumeLevel(StrEnum):
    HOURLY = "hourly"
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    SEASONAL = "seasonal"
    ANNUAL = "annual"
    LIFETIME = "lifetime"


_FROM_SWING = {
    SwingPeriodUnit.HOURLY: VolumeLevel.HOURLY, SwingPeriodUnit.DAILY: VolumeLevel.DAILY,
    SwingPeriodUnit.WEEKLY: VolumeLevel.WEEKLY, SwingPeriodUnit.MONTHLY: VolumeLevel.MONTHLY,
    SwingPeriodUnit.QUARTERLY: VolumeLevel.QUARTERLY, SwingPeriodUnit.SEASONAL: VolumeLevel.SEASONAL,
    SwingPeriodUnit.ANNUAL: VolumeLevel.ANNUAL, SwingPeriodUnit.CONTRACT_PERIOD: VolumeLevel.LIFETIME,
}


@dataclass(frozen=True, slots=True)
class VolumeLimit:
    """Bounds for every period of one level; ``overrides`` gives period-specific bounds (by label)."""

    level: VolumeLevel
    minimum: QuantityAmount | None = None
    maximum: QuantityAmount | None = None
    overrides: Mapping[str, tuple[QuantityAmount | None, QuantityAmount | None]] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "level", VolumeLevel(self.level))
        if self.minimum is None and self.maximum is None and not self.overrides:
            raise ForwardValidationError("A volume limit needs a minimum, a maximum or period overrides")
        object.__setattr__(self, "overrides", dict(self.overrides))
        for low, high in [(self.minimum, self.maximum), *self.overrides.values()]:
            if low is not None and high is not None and low.compatible(high).exact > high.exact:
                raise ForwardValidationError("A volume minimum cannot exceed its maximum")

    def bounds(self, label: str) -> tuple[QuantityAmount | None, QuantityAmount | None]:
        return self.overrides.get(label, (self.minimum, self.maximum))


@dataclass(frozen=True, slots=True)
class VolumeFlexibility:
    """Volume limits at several levels for one right.

    ``day_start`` shifts the day boundary (06:00 for gas days); ``seasons``
    defines seasonal periods as ``(label, start_date, end_exclusive)``;
    ``contract_start``/``contract_end`` bound the lifetime level; ``capacity``
    is the most one delivery interval can take, used to test whether open
    minimums are still reachable.
    """

    right_id: str
    holder: str
    unit: str
    limits: tuple[VolumeLimit, ...]
    timezone: str = "UTC"
    day_start: timedelta = timedelta()
    seasons: tuple[tuple[str, date, date], ...] = ()
    contract_start: datetime | None = None
    contract_end: datetime | None = None
    capacity: QuantityAmount | None = None

    def __post_init__(self):
        object.__setattr__(self, "right_id", _text(self.right_id, "right_id"))
        object.__setattr__(self, "holder", _text(self.holder, "holder"))
        limits = tuple(self.limits)
        if not limits or not all(isinstance(lim, VolumeLimit) for lim in limits):
            raise ForwardValidationError("Volume flexibility needs VolumeLimit records")
        for limit in limits:
            for bound in [limit.minimum, limit.maximum, *[b for pair in limit.overrides.values() for b in pair]]:
                if bound is not None and bound.unit != self.unit:
                    raise ForwardValidationError(f"Volume limits must be in {self.unit}")
        object.__setattr__(self, "limits", limits)
        ZoneInfo(self.timezone)
        levels = {lim.level for lim in limits}
        if VolumeLevel.SEASONAL in levels and not self.seasons:
            raise ForwardValidationError("Seasonal limits need season definitions")
        if VolumeLevel.LIFETIME in levels and (self.contract_start is None or self.contract_end is None):
            raise ForwardValidationError("Lifetime limits need the contract start and end")
        if self.capacity is not None and self.capacity.unit != self.unit:
            raise ForwardValidationError(f"Interval capacity must be in {self.unit}")

    @classmethod
    def from_swing_rule(cls, rule: SwingRightsRule, *, right_id: str, holder: str, **options) -> VolumeFlexibility:
        """Period and aggregate bounds from the core :class:`SwingRightsRule`."""
        unit = rule.quantity_unit

        def amount(value):
            return QuantityAmount(value, unit) if value is not None else None

        limits = [VolumeLimit(_FROM_SWING[SwingPeriodUnit(rule.period_unit)], amount(rule.min_period_quantity),
                              amount(rule.max_period_quantity))]
        if rule.min_aggregate_quantity is not None or rule.max_aggregate_quantity is not None:
            aggregate = _FROM_SWING[SwingPeriodUnit(rule.aggregate_period_unit)] if rule.aggregate_period_unit \
                else VolumeLevel.LIFETIME
            limits.append(VolumeLimit(aggregate, amount(rule.min_aggregate_quantity), amount(rule.max_aggregate_quantity)))
        return cls(right_id, holder, unit, tuple(limits), **options)

    # -- periods -----------------------------------------------------------

    def period(self, level: VolumeLevel, at: datetime) -> tuple[str, datetime, datetime] | None:
        """The label and UTC bounds of the ``level`` period containing ``at``."""
        zone = ZoneInfo(self.timezone)
        local = at.astimezone(zone) - self.day_start
        day = local.date()

        def bounds(start: date, end: date):
            begin = datetime.combine(start, datetime.min.time(), zone) + self.day_start
            finish = datetime.combine(end, datetime.min.time(), zone) + self.day_start
            return begin, finish

        level = VolumeLevel(level)
        if level is VolumeLevel.HOURLY:
            start = at.replace(minute=0, second=0, microsecond=0)
            return start.isoformat(), start, start + timedelta(hours=1)
        if level is VolumeLevel.DAILY:
            return (day.isoformat(), *bounds(day, day + timedelta(days=1)))
        if level is VolumeLevel.WEEKLY:
            monday = day - timedelta(days=day.weekday())
            year, week, _ = day.isocalendar()
            return (f"{year}-W{week:02d}", *bounds(monday, monday + timedelta(days=7)))
        if level is VolumeLevel.MONTHLY:
            first = day.replace(day=1)
            following = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
            return (f"{first:%Y-%m}", *bounds(first, following))
        if level is VolumeLevel.QUARTERLY:
            quarter = (day.month - 1) // 3
            first = date(day.year, quarter * 3 + 1, 1)
            following = date(day.year + (quarter == 3), (quarter * 3 + 3) % 12 + 1, 1)
            return (f"{day.year}-Q{quarter + 1}", *bounds(first, following))
        if level is VolumeLevel.SEASONAL:
            for label, start, end in self.seasons:
                if start <= day < end:
                    return (label, *bounds(start, end))
            return None
        if level is VolumeLevel.ANNUAL:
            return (str(day.year), *bounds(date(day.year, 1, 1), date(day.year + 1, 1, 1)))
        if self.contract_start <= at < self.contract_end:
            return "lifetime", self.contract_start, self.contract_end
        return None


@dataclass(frozen=True, slots=True)
class VolumeViolation:
    level: VolumeLevel
    period: str
    kind: str
    actual: QuantityAmount
    bound: QuantityAmount

    def describe(self) -> str:
        words = {"above_maximum": "above the maximum", "below_minimum": "below the minimum",
                 "infeasible_minimum": "unable to reach the minimum"}
        return (f"{self.level.value} {self.period}: {self.actual.magnitude} {self.actual.unit} is "
                f"{words[self.kind]} of {self.bound.magnitude}")


@dataclass(frozen=True, slots=True)
class VolumeCheck:
    totals: dict[VolumeLevel, dict[str, QuantityAmount]]
    violations: tuple[VolumeViolation, ...]

    @property
    def valid(self) -> bool:
        return not self.violations

    def at_level(self, level: VolumeLevel) -> tuple[VolumeViolation, ...]:
        return tuple(v for v in self.violations if v.level is VolumeLevel(level))


def _items(quantities) -> list[tuple[TimeInterval, QuantityAmount]]:
    if isinstance(quantities, Mapping):
        quantities = quantities.items()
    items = []
    for item in quantities:
        if isinstance(item, IntervalQuantity):
            items.append((item.interval, item.amount))
        else:
            interval, amount = item
            items.append((interval, amount))
    return items


def validate_volumes(flex: VolumeFlexibility, quantities, *, as_of: datetime | None = None,
                     intervals: Sequence[TimeInterval] = ()) -> VolumeCheck:
    """Check quantities per delivery interval against every limit at every level.

    ``quantities`` is a mapping or sequence of ``(TimeInterval, QuantityAmount)``
    or :class:`IntervalQuantity` records. Each interval belongs to the period
    containing its start. ``intervals`` (all contract delivery intervals)
    with ``flex.capacity`` enables the infeasible-minimum check for open
    periods.
    """
    items = _items(quantities)
    elected = {(i.start.value, i.end.value) for i, _ in items}
    totals: dict[VolumeLevel, dict[str, QuantityAmount]] = {}
    ends: dict[tuple[VolumeLevel, str], datetime] = {}
    for interval, amount in items:
        if amount.unit != flex.unit:
            raise ForwardValidationError(f"Quantities must be in {flex.unit}")
        for limit in flex.limits:
            period = flex.period(limit.level, interval.start.value)
            if period is None:
                continue
            label, _, end = period
            level_totals = totals.setdefault(limit.level, {})
            level_totals[label] = level_totals.get(label, QuantityAmount.zero(flex.unit)) + amount
            ends[(limit.level, label)] = end
    remaining: dict[tuple[VolumeLevel, str], int] = {}
    for interval in intervals:
        if (interval.start.value, interval.end.value) in elected:
            continue
        for limit in flex.limits:
            period = flex.period(limit.level, interval.start.value)
            if period is not None:
                key = (limit.level, period[0])
                remaining[key] = remaining.get(key, 0) + 1
                ends.setdefault(key, period[2])
                totals.setdefault(limit.level, {}).setdefault(period[0], QuantityAmount.zero(flex.unit))
    violations = []
    for limit in flex.limits:
        for label, total in sorted(totals.get(limit.level, {}).items()):
            low, high = limit.bounds(label)
            if high is not None and total.exact > high.exact:
                violations.append(VolumeViolation(limit.level, label, "above_maximum", total, high))
            if low is None or total.exact >= low.exact:
                continue
            closed = as_of is None or ends[(limit.level, label)] <= as_of
            if closed:
                violations.append(VolumeViolation(limit.level, label, "below_minimum", total, low))
            elif flex.capacity is not None and intervals:
                potential = total + flex.capacity.scaled(remaining.get((limit.level, label), 0))
                if potential.exact < low.exact:
                    violations.append(VolumeViolation(limit.level, label, "infeasible_minimum", total, low))
    return VolumeCheck(totals, tuple(violations))


@dataclass(frozen=True, slots=True)
class VolumeElection:
    """An elected quantity for one delivery interval; a later election for it replaces the earlier one."""

    election_id: str
    party: str
    made_at: datetime
    interval: TimeInterval
    quantity: QuantityAmount

    def __post_init__(self):
        object.__setattr__(self, "election_id", _text(self.election_id, "election_id"))
        aware(self.made_at, "made_at")


@dataclass(frozen=True, slots=True)
class VolumeElectionResult:
    quantities: dict[TimeInterval, QuantityAmount]
    history: tuple[tuple[VolumeElection, str], ...]
    check: VolumeCheck

    @property
    def rejected(self) -> tuple[tuple[VolumeElection, str], ...]:
        return tuple(item for item in self.history if item[1])


def resolve_volume_elections(flex: VolumeFlexibility, elections: Iterable[VolumeElection], *, as_of: datetime,
                             intervals: Sequence[TimeInterval] = (), notice: timedelta = timedelta(),
                             base: Mapping[TimeInterval, QuantityAmount] | None = None) -> VolumeElectionResult:
    """Apply elections known at ``as_of`` in order; reject any that would break a limit at any level.

    ``notice`` is the minimum lead time between an election and the start of
    its interval. ``base`` gives quantities already fixed (e.g. defaults).
    """
    as_of = aware(as_of, "as_of")
    quantities = dict(base or {})
    history = []
    for election in sorted((e for e in elections if e.made_at <= as_of), key=lambda e: (e.made_at, e.election_id)):
        reason = ""
        if election.party != flex.holder:
            reason = f"only {flex.holder} holds this right"
        elif election.made_at > election.interval.start.value - notice:
            reason = "made inside the notice period"
        elif intervals and election.interval not in intervals:
            reason = "not a contractual delivery interval"
        else:
            def keys(check):
                return {(v.level, v.period, v.kind): v for v in check.violations}

            before = keys(validate_volumes(flex, quantities, as_of=election.made_at, intervals=intervals))
            trial = {**quantities, election.interval: election.quantity}
            after = keys(validate_volumes(flex, trial, as_of=election.made_at, intervals=intervals))
            introduced = [v for k, v in after.items() if k not in before]
            if introduced:
                reason = "; ".join(v.describe() for v in introduced)
        history.append((election, reason))
        if not reason:
            quantities[election.interval] = election.quantity
    return VolumeElectionResult(quantities, tuple(history), validate_volumes(flex, quantities, as_of=as_of,
                                                                             intervals=intervals))

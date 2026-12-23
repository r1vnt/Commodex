"""Contractual average prices: which days count, how fixings are weighted, and when an average is final.

Eligible schedules come from Calendar. Running statistics never create consideration.

* :func:`basis_average` builds an average over calendar, trading, business,
  publication or delivery days, an explicit fixing schedule, or a selected
  pricing window (:class:`AveragingBasis`). :func:`flow_average` weights
  fixings by actual flow intervals or flowed volumes.
* :func:`running_average` reports the average of the fixings known so far.
* :func:`determine_average` decides whether the average is final. Missing
  fixings stay unresolved unless an explicit :class:`AverageFallbackPolicy`
  applies, and then only once each missing fixing was due. A partial average
  never carries a unit price.
* :func:`revise_average` redetermines a final average after benchmark
  corrections and reports the change.
"""

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from ....core.calendar.benchmark_calendars.providers import AssessmentSeriesSpec
from ....core.calendar.periods.fixings import FixingSchedule, generate_fixing_schedule
from ....core.calendar.types import TimeInterval, UTCTimestamp
from ...cashflows.money import _exact_decimal
from ...payoffs.expressions import (
    Constant,
    Maximum,
    Minimum,
    WeightedMean,
    deserialise_expression,
    evaluate_expression,
    partially_evaluate_expression,
)
from ...payoffs.primitives.dimensional import DimensionalValue
from ...specifications.identifiers import _text
from ...spot.pricing import (
    PriceFixing,
    SpotPricingResult,
    average_price,
    get_fixings,
    resolve_spot_price,
    scheduled_average,
)
from ..exceptions import ForwardValidationError

__all__ = [
    "AverageDetermination", "AverageFallback", "AverageFallbackPolicy", "AverageFixingValue", "AverageProgress",
    "AverageStatus", "AveragingBasis", "FlowInterval", "RevisedAverage", "average_price", "basis_average",
    "determine_average", "flow_average", "period_average", "revise_average", "running_average",
    "scheduled_average",
]


# --------------------------------------------------------------------------- which days count


class AveragingBasis(StrEnum):
    """The contractual set of days or intervals an average runs over."""

    CALENDAR_DAYS = "calendar_days"
    TRADING_DAYS = "trading_days"
    BUSINESS_DAYS = "business_days"
    PUBLICATION_DAYS = "publication_days"
    DELIVERY_DAYS = "delivery_days"
    FIXING_SCHEDULE = "fixing_schedule"
    PRICING_WINDOW = "pricing_window"
    FLOW_INTERVALS = "flow_intervals"


_FREQUENCY = {
    AveragingBasis.CALENDAR_DAYS: "calendar",
    AveragingBasis.BUSINESS_DAYS: "business",
    AveragingBasis.TRADING_DAYS: "trading",
    AveragingBasis.PUBLICATION_DAYS: "daily",
}


def period_average(period, *, frequency, benchmark_id, schedule_options=None, **terms):
    schedule = generate_fixing_schedule(period, frequency=frequency, benchmark_id=benchmark_id,
                                        **(schedule_options or {}))
    return scheduled_average(schedule, period=period, **terms)


def _tag(terms, basis, **extra):
    return replace(terms, parameters={**terms.parameters, "averaging_basis": basis.value, **extra})


def basis_average(period, basis, *, benchmark_id, local_times=None, calendar=None, delivery_dates=(),
                  window: TimeInterval | None = None, window_frequency=None, schedule: FixingSchedule | None = None,
                  schedule_options=None, reference=None, substitutes=(), **terms):
    """An average over the days named by ``basis`` within ``period``.

    * calendar days need only fixing times; business and trading days need the
      pricing ``calendar`` (trading days one with exchange sessions);
      publication days need the benchmark's ``AssessmentSeriesSpec`` as ``calendar``;
    * delivery days average over ``delivery_dates`` (each a scheduled delivery date);
    * a fixing schedule is used verbatim (``schedule``);
    * a pricing window keeps the fixings of ``window_frequency`` (default:
      business days with a calendar, else calendar days) that fall inside ``window``.

    Flow-interval averages have no period schedule: use :func:`flow_average`.
    """
    b = AveragingBasis(basis)
    options = dict(schedule_options or {})
    common = dict(period=period, reference=reference, substitutes=substitutes, **terms)
    if b is AveragingBasis.FLOW_INTERVALS:
        raise ForwardValidationError("Flow-interval averages are built with flow_average")
    if b is AveragingBasis.FIXING_SCHEDULE:
        if not isinstance(schedule, FixingSchedule):
            raise ForwardValidationError("A fixing-schedule average needs the agreed FixingSchedule")
        return _tag(scheduled_average(schedule, **common), b)
    if schedule is not None:
        raise ForwardValidationError("Only a fixing-schedule average takes an explicit schedule")
    if b in (AveragingBasis.BUSINESS_DAYS, AveragingBasis.TRADING_DAYS) and calendar is None:
        raise ForwardValidationError(f"Averaging over {b.value.replace('_', ' ')} requires the pricing calendar")
    if b is AveragingBasis.PUBLICATION_DAYS and not isinstance(calendar, AssessmentSeriesSpec):
        raise ForwardValidationError("Averaging over publication days requires the benchmark's publication calendar")
    if calendar is not None:
        options["calendar"] = calendar
    if local_times is not None:
        options["local_times"] = local_times
    if b is AveragingBasis.DELIVERY_DAYS:
        days = tuple(delivery_dates)
        if not days or len(set(days)) != len(days):
            raise ForwardValidationError("Supply each scheduled delivery day once")
        built = generate_fixing_schedule(period, frequency="explicit", explicit=days, benchmark_id=benchmark_id,
                                         **options)
        return _tag(scheduled_average(built, **common), b, delivery_days=tuple(d.isoformat() for d in days))
    if b is AveragingBasis.PRICING_WINDOW:
        if not isinstance(window, TimeInterval) or window.is_empty():
            raise ForwardValidationError("A pricing-window average needs a non-empty selected window")
        frequency = window_frequency or ("business" if calendar is not None else "calendar")
        full = generate_fixing_schedule(period, frequency=frequency, benchmark_id=benchmark_id, **options)
        kept = tuple(f for f in full.fixings if window.contains(f.observation_timestamp))
        if not kept:
            raise ForwardValidationError("No eligible fixing falls inside the selected pricing window")
        selected = replace(full, schedule_id=f"{full.schedule_id}:window", fixings=kept, total_weight=None)
        return _tag(scheduled_average(selected, **common), b, pricing_window=(
            window.start.value.isoformat(), window.end.value.isoformat()))
    if window is not None or delivery_dates:
        raise ForwardValidationError(f"A {b.value.replace('_', ' ')} average takes no window or delivery dates")
    built = generate_fixing_schedule(period, frequency=_FREQUENCY[b], benchmark_id=benchmark_id, **options)
    return _tag(scheduled_average(built, **common), b)


@dataclass(frozen=True, slots=True)
class FlowInterval:
    """One fixing and the interval (and optionally volume) of actual flow it prices."""

    fixing: PriceFixing
    interval: TimeInterval
    volume: Decimal | None = None

    def __post_init__(self):
        if not isinstance(self.fixing, PriceFixing) or not isinstance(self.interval, TimeInterval):
            raise ForwardValidationError("A flow interval needs a fixing and a Calendar interval")
        if self.volume is not None:
            object.__setattr__(self, "volume", _exact_decimal(self.volume, "flow volume"))
            if self.volume < 0:
                raise ForwardValidationError("Flow volume must be non-negative")


def flow_average(flows, *, weighting="duration", **terms):
    """Weight each fixing by its flow interval's duration or by the volume that actually flowed."""
    items = tuple(flows)
    if not items or not all(isinstance(f, FlowInterval) for f in items):
        raise ForwardValidationError("Supply one or more flow intervals")
    if weighting == "duration":
        result = average_price([f.fixing for f in items], intervals=[f.interval for f in items], **terms)
    elif weighting == "volume":
        if any(f.volume is None for f in items):
            raise ForwardValidationError("Volume weighting needs the flowed volume of every interval")
        result = average_price([f.fixing for f in items], volumes=[f.volume for f in items], **terms)
    else:
        raise ForwardValidationError("Flow weighting must be 'duration' or 'volume'")
    return _tag(result, AveragingBasis.FLOW_INTERVALS)


# --------------------------------------------------------------------------- running and final averages


@dataclass(frozen=True, slots=True)
class AverageProgress:
    """Raw index average before commercial adjustments and bounds."""
    running_price: Decimal | None
    accepted_weight: Decimal
    total_weight: Decimal
    determination: SpotPricingResult

    @property
    def final_price(self):
        return self.determination.unit_price if self.determination.is_resolved else None


def _weighted_fixings(terms):
    """``(fixing, weight)`` in contractual order, for an average-price rule."""
    if terms.parameters.get("pricing_method") != "average":
        raise ForwardValidationError("Expected an average-price determination")
    mean = deserialise_expression(terms.parameters["spot_expression"])
    # Shared builders wrap the mean with additive commercial adjustments.
    for _ in terms.parameters.get("adjustments", ()):
        mean = mean.children()[0]
    if not isinstance(mean, WeightedMean):
        raise ForwardValidationError("Expected a weighted fixing schedule")
    return tuple((f, w.value.value) for f, w in zip(get_fixings(terms), mean.weights, strict=True))


def weighted_fixings(terms):
    """``(fixing, weight)`` pairs of an average-price rule, in contractual order."""
    return _weighted_fixings(terms)


def _observed(result, unit):
    values = {}
    for item in result.resolutions:
        if item.is_resolved:
            values[item.requirement_id] = DimensionalValue(item.value.value, item.value.unit or unit).to_unit(unit).value
    return values


def _mean(pairs, unit):
    prices, weights = zip(*((Constant(v, unit), w) for v, w in pairs))
    return evaluate_expression(WeightedMean(prices, weights)).to_unit(unit).value


def running_average(terms, **inputs):
    if inputs.get("provisional"):
        raise ForwardValidationError("Expected an average-price determination")
    weighted = _weighted_fixings(terms)
    result = resolve_spot_price(terms, **inputs)
    weights = {f.name: w for f, w in weighted}
    values = _observed(result, terms.quotation_unit)
    accepted = [(values[name], weights[name]) for name in weights if name in values]
    running = _mean(accepted, terms.quotation_unit) if accepted else None
    return AverageProgress(running, sum((w for _, w in accepted), Decimal(0)), sum(weights.values()), result)


class AverageStatus(StrEnum):
    FINAL = "final"
    PARTIAL = "partial"
    UNRESOLVED = "unresolved"


class AverageFallback(StrEnum):
    """What replaces a fixing that was due but never published."""

    UNRESOLVED = "unresolved"
    PREVIOUS_FIXING = "previous_fixing"
    EXCLUDE = "exclude"


@dataclass(frozen=True, slots=True, kw_only=True)
class AverageFallbackPolicy:
    """The contract's explicit missing-fixing rule.

    ``PREVIOUS_FIXING`` uses the latest earlier observed fixing of the average;
    ``EXCLUDE`` drops the fixing and renormalises the remaining weights.
    A fallback applies to a fixing only once it was due: after its expected
    publication time, or after ``applies_after`` for fixings without one.
    ``max_missing`` caps how many fixings may be replaced.
    """

    method: AverageFallback = AverageFallback.UNRESOLVED
    max_missing: int | None = None
    applies_after: datetime | None = None
    reference: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "method", AverageFallback(self.method))
        if self.max_missing is not None and (type(self.max_missing) is not int or self.max_missing < 0):
            raise ForwardValidationError("max_missing must be a non-negative integer")
        if self.applies_after is not None:
            object.__setattr__(self, "applies_after", UTCTimestamp(self.applies_after).value)
        if self.reference is not None:
            object.__setattr__(self, "reference", _text(self.reference, "fallback reference"))


@dataclass(frozen=True, slots=True)
class AverageFixingValue:
    """One fixing of an average: its weight, the value used, and where that value came from."""

    name: str
    weight: Decimal
    value: Decimal | None
    source: str | None = None
    filled_from: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class AverageDetermination:
    """An average-price determination. Only a FINAL one carries a contractual unit price."""

    status: AverageStatus
    currency: str
    quotation_unit: str
    fixings: tuple[AverageFixingValue, ...]
    running_price: Decimal | None
    unit_price: Decimal | None
    outstanding: tuple[str, ...]
    policy: AverageFallbackPolicy
    determination: SpotPricingResult

    @property
    def is_final(self):
        return self.status is AverageStatus.FINAL

    @property
    def accepted_weight(self):
        return sum((f.weight for f in self.fixings if f.source == "observed"), Decimal(0))

    @property
    def total_weight(self):
        return sum((f.weight for f in self.fixings), Decimal(0))

    @property
    def fallbacks(self):
        return tuple(f for f in self.fixings if f.source not in (None, "observed"))


def _cutoff(inputs):
    context = inputs.get("context")
    found = []
    if inputs.get("as_of") is not None:
        found.append(UTCTimestamp(inputs["as_of"]).value)
    if context is not None:
        if getattr(context, "as_of", None) is not None:
            found.append(context.as_of.value)
        for view in (getattr(context, "observation_context", None), getattr(context, "observation_snapshot", None)):
            if view is not None and view.as_of is not None:
                found.append(view.as_of)
    snapshot = inputs.get("snapshot")
    if snapshot is not None and snapshot.as_of is not None:
        found.append(snapshot.as_of)
    return min(found, default=None)


def determine_average(terms, *, fallback: AverageFallbackPolicy | None = None, **inputs) -> AverageDetermination:
    """Decide the average: FINAL with a unit price, or PARTIAL / UNRESOLVED without one.

    The final price applies the contract's commercial adjustments and bounds
    to the completed average, exactly as an ordinary resolution would.
    """
    policy = fallback or AverageFallbackPolicy()
    if not isinstance(policy, AverageFallbackPolicy):
        raise ForwardValidationError("Expected an AverageFallbackPolicy")
    if inputs.get("provisional"):
        raise ForwardValidationError("A provisional price is not an average determination")
    weighted = _weighted_fixings(terms)
    unit = terms.quotation_unit
    result = resolve_spot_price(terms, **inputs)
    observed = _observed(result, unit)
    accepted = [(observed[f.name], w) for f, w in weighted if f.name in observed]
    running = _mean(accepted, unit) if accepted else None
    info = {"currency": terms.currency, "quotation_unit": unit, "running_price": running, "policy": policy,
            "determination": result}
    if result.is_resolved:
        rows = tuple(AverageFixingValue(f.name, w, observed.get(f.name), "observed" if f.name in observed else None)
                     for f, w in weighted)
        return AverageDetermination(status=AverageStatus.FINAL, fixings=rows, unit_price=result.unit_price,
                                    outstanding=(), **info)

    cutoff = _cutoff(inputs)
    missing = [f for f, _ in weighted if f.name not in observed]
    blocked = [f.name for f in missing if not (cutoff and (
        (f.publication is not None and f.publication <= cutoff)
        or (policy.applies_after is not None and policy.applies_after <= cutoff)))]
    rows, filled, outstanding = [], {}, list(blocked)
    if policy.method is not AverageFallback.UNRESOLVED and not blocked:
        if policy.max_missing is not None and len(missing) > policy.max_missing:
            outstanding = [f.name for f in missing] + ["average_fallback_limit"]
        else:
            last = None
            for f, _ in weighted:
                if f.name in observed:
                    last = f.name
                elif policy.method is AverageFallback.PREVIOUS_FIXING:
                    if last is None:
                        outstanding.append(f.name)
                    else:
                        filled[f.name] = (observed[last], last)
                elif accepted:
                    filled[f.name] = (running, None)
                else:
                    outstanding.append(f.name)
    elif policy.method is AverageFallback.UNRESOLVED or blocked:
        outstanding = [f.name for f in missing]
    for f, w in weighted:
        if f.name in observed:
            rows.append(AverageFixingValue(f.name, w, observed[f.name], "observed"))
        elif f.name in filled:
            rows.append(AverageFixingValue(f.name, w, filled[f.name][0], policy.method.value, filled[f.name][1]))
        else:
            rows.append(AverageFixingValue(f.name, w, None))
    if outstanding or not missing:
        status = AverageStatus.PARTIAL if accepted else AverageStatus.UNRESOLVED
        pending = tuple(dict.fromkeys(outstanding)) or result.outstanding
        return AverageDetermination(status=status, fixings=tuple(rows), unit_price=None, outstanding=pending, **info)

    expression = deserialise_expression(terms.parameters["spot_expression"])
    if terms.floor_price is not None:
        expression = Maximum(expression, Constant(terms.floor_price, unit))
    if terms.cap_price is not None:
        expression = Minimum(expression, Constant(terms.cap_price, unit))
    values = {r.name: DimensionalValue(r.value, unit) for r in rows}
    outcome = partially_evaluate_expression(expression, parameters=dict(inputs.get("parameters") or {}),
                                            observations=values)
    if outcome.value is None:
        return AverageDetermination(status=AverageStatus.PARTIAL, fixings=tuple(rows), unit_price=None,
                                    outstanding=tuple(d.name for d in outcome.unresolved_dependencies), **info)
    return AverageDetermination(status=AverageStatus.FINAL, fixings=tuple(rows),
                                unit_price=outcome.value.to_unit(unit).value, outstanding=(), **info)


@dataclass(frozen=True, slots=True, kw_only=True)
class RevisedAverage:
    """A final average redetermined after benchmark corrections."""

    original: AverageDetermination
    revised: AverageDetermination
    changed_fixings: tuple[str, ...]

    @property
    def difference(self):
        """Revised minus original unit price, or None while the revision is not final."""
        if not self.revised.is_final:
            return None
        return self.revised.unit_price - self.original.unit_price

    def amount_for(self, quantity):
        """The price change applied to ``quantity`` (signed as the difference), or None while not final."""
        diff = self.difference
        return None if diff is None else diff * _exact_decimal(quantity, "quantity")


def revise_average(original: AverageDetermination, terms, **inputs) -> RevisedAverage:
    """Redetermine ``original`` under the same fallback policy with corrected benchmark data.

    Which correction counts follows each fixing's contractual revision policy.
    """
    if not isinstance(original, AverageDetermination) or not original.is_final:
        raise ForwardValidationError("Only a final average can be revised")
    if inputs.pop("fallback", original.policy) != original.policy:
        raise ForwardValidationError("A revision keeps the original fallback policy")
    revised = determine_average(terms, fallback=original.policy, **inputs)
    before = {f.name: (f.value, f.source) for f in original.fixings}
    if set(before) != {f.name for f in revised.fixings}:
        raise ForwardValidationError("The revised average covers different fixings")
    changed = tuple(f.name for f in revised.fixings if before[f.name] != (f.value, f.source))
    return RevisedAverage(original=original, revised=revised, changed_fixings=changed)

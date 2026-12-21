"""Arithmetic, volume and elapsed-time weighting of eligible benchmark fixings."""

from dataclasses import replace

from ....core.calendar.periods.fixings import FixingSchedule
from ....core.calendar.periods.types import PricingPeriod
from ....core.calendar.types import TimeInterval
from ...cashflows.money import _exact_decimal
from ...observables.types import ObservableReference, ObservationKey
from ...payoffs.expressions import ObservableValue, WeightedMean
from ..exceptions import SpotValidationError
from ..terms import quotation_expression
from .formula import PriceFixing, SpotPricingMethod, formula_price


def average_price(fixings, *, weights=None, volumes=None, intervals=None, **terms):
    """One non-negative weight per eligible fixing. Interval durations use UTC microseconds."""
    items = tuple(fixings)
    if not items or sum(v is not None for v in (weights, volumes, intervals)) > 1:
        raise SpotValidationError("Supply fixings and at most one weighting basis")
    if len({(f.reference, f.key) for f in items}) != len(items):
        raise SpotValidationError("Duplicate benchmark occurrence")
    basis = "equal"
    if intervals is not None:
        basis = "duration"
        intervals = tuple(intervals)
        if not all(isinstance(i, TimeInterval) for i in intervals):
            raise SpotValidationError("Duration weighting requires Calendar intervals")
        durations = (i.end.value - i.start.value for i in intervals)
        weights = ((d.days * 86400 + d.seconds) * 1000000 + d.microseconds for d in durations)
    elif volumes is not None:
        basis, weights = "volume", volumes
    elif weights is not None:
        basis = "explicit"
    values = tuple(_exact_decimal(w, "weight") for w in weights) if weights is not None else (1,) * len(items)
    if len(values) != len(items) or min(values) < 0 or not any(values):
        raise SpotValidationError("Expected matching non-negative weights with a positive sum")
    active = [(f, w) for f, w in zip(items, values) if w]
    unit = quotation_expression(terms["quotation_unit"], terms["currency"])
    expr = WeightedMean(
        tuple(ObservableValue(f.name, unit) for f, _ in active),
        tuple(w for _, w in active),
    )
    result = formula_price(expr, fixings=tuple(f for f, _ in active), method=SpotPricingMethod.AVERAGE, **terms)
    return replace(result, parameters={**result.parameters, "weighting": basis})


def scheduled_average(schedule: FixingSchedule, *, period: PricingPeriod | None = None,
                      reference=None, substitutes=(), **terms):
    """Use Calendar's eligible dates, publication times and schedule weights verbatim."""
    if period is not None and schedule.period_id != period.period_id:
        raise SpotValidationError("Fixing schedule does not belong to the pricing period")
    ref = reference or ObservableReference(observable_id=schedule.benchmark_id)
    if ref.observable_id != schedule.benchmark_id:
        raise SpotValidationError("Unexpected schedule benchmark")
    fixings = []
    for item in schedule.fixings:
        day = item.adjusted_date or item.scheduled_date
        key = ObservationKey(observation_date=day) if day else ObservationKey(instant=item.observation_timestamp.value)
        publication = item.expected_publication_timestamp
        fixings.append(PriceFixing(name=item.fixing_id, reference=ref, key=key, substitutes=substitutes,
                                   publication=publication.value if publication else None))
    result = average_price(fixings, weights=(f.weight for f in schedule.fixings), **terms)
    cutoff = max(schedule.as_of.value, period.as_of.value) if period else schedule.as_of.value
    return replace(result, parameters={
        **result.parameters, "schedule_id": schedule.schedule_id, "schedule_version": schedule.version,
        "period_id": schedule.period_id, "schedule_as_of": cutoff.isoformat(),
        "weighting": schedule.weighting_basis.value if schedule.weighting_basis else "explicit",
    })

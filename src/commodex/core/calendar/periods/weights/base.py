from dataclasses import replace
from datetime import timedelta
from decimal import Decimal, localcontext
from fractions import Fraction

from ...types import IntervalSet
from ..decomposition import validate_period_partition
from ..enums import QuantityBasis, WeightingMethod
from ..exceptions import *
from ..profiles import operational_boundary, operational_day
from ..types import PeriodWeight, PeriodWeightSet, decimal


def microseconds(delta):
    return (delta.days * 86400 + delta.seconds) * 1000000 + delta.microseconds


def as_decimal(value, precision=50):
    if not isinstance(value, Fraction):
        return decimal(value)
    with localcontext() as ctx:
        ctx.prec = precision
        return Decimal(value.numerator) / Decimal(value.denominator)


def day_measure(period, intervals, *, calendar=None, kind="calendar", as_of=None):
    if period.profile is None:
        raise MissingPeriodContextError(
            "Day weights require an explicit operational-day definition."
        )
    result = Fraction(0)
    for interval in intervals:
        label = operational_day(interval.start, period.profile)
        count = 0
        while operational_boundary(label, period.profile) < interval.end:
            count += 1
            if count > 36600:
                raise InvalidPeriodWeightError(
                    "Day-measure calculation exceeds its bounded range."
                )
            a, b = (
                operational_boundary(label, period.profile),
                operational_boundary(label + timedelta(days=1), period.profile),
            )
            eligible = True
            if kind != "calendar":
                if calendar is None:
                    raise MissingPeriodContextError(
                        "Business/trading-day measures require their explicit historical calendar."
                    )
                if kind == "business":
                    from ...business_days import is_business_day

                    eligible = is_business_day(
                        label, calendar, as_of=as_of or period.as_of
                    )
                else:
                    from ...trading_days import is_trading_day

                    eligible = is_trading_day(
                        label, calendar, as_of=as_of or period.as_of
                    )
                from ...historical import HistoricalArithmeticResult

                if isinstance(eligible, HistoricalArithmeticResult):
                    eligible = eligible.value
            if eligible:
                left, right = max(a, interval.start), min(b, interval.end)
                if left < right:
                    result += Fraction(microseconds(right - left), microseconds(b - a))
            label += timedelta(days=1)
    return result


def quantity_measure(
    period,
    intervals,
    quantities,
    *,
    target_unit=None,
    normaliser=None,
    allow_uniform_totals=False,
    quantity_kind="physical",
    allow_projected_quantities=False,
):
    if quantities is None:
        raise MissingQuantityProfileError(
            "Quantity measures need externally supplied compatible contractual quantities."
        )
    independent = []
    revisions = {}
    for record in quantities:
        if (
            record.published_at is None
            or record.recorded_at is None
            or max(record.published_at, record.recorded_at) > period.as_of
        ):
            continue
        if record.quantity_id is None:
            independent.append(record)
            continue
        previous = revisions.get(record.quantity_id)
        rank = lambda r: (r.published_at, r.recorded_at)
        if (
            previous is not None
            and rank(previous) == rank(record)
            and previous != record
        ):
            raise HistoricalPeriodCoverageError(
                "Conflicting quantity amendments have the same information timestamp."
            )
        if previous is None or rank(record) > rank(previous):
            revisions[record.quantity_id] = record
    quantities = tuple(independent) + tuple(revisions.values())
    if intervals.is_empty():
        units = {
            q.unit
            for q in quantities
            if not period.eligible_intervals.intersection(q.interval).is_empty()
        }
        return (
            Fraction(0),
            target_unit or (next(iter(units)) if len(units) == 1 else "quantity"),
            (),
            False,
        )
    result = Fraction(0)
    units = set()
    sources = []
    projected = False
    covered = IntervalSet()
    for original in quantities:
        record = original
        if (
            record.published_at is None
            or record.recorded_at is None
            or max(record.published_at, record.recorded_at) > period.as_of
        ):
            raise HistoricalPeriodCoverageError(
                "Quantity revision was unavailable at the period information cutoff."
            )
        if target_unit is not None and record.unit != target_unit:
            if normaliser is None:
                raise IncompatibleWeightUnitError(
                    "Physical/FX conversions require an explicitly supplied units normaliser."
                )
            record = normaliser(record, target_unit, period.as_of)
            if record.unit != target_unit:
                raise IncompatibleWeightUnitError(
                    "Quantity normaliser returned a different unit."
                )
            if (
                record.published_at is None
                or record.recorded_at is None
                or max(record.published_at, record.recorded_at) > period.as_of
            ):
                raise HistoricalPeriodCoverageError(
                    "Normalised quantity uses unavailable information."
                )
        selected = intervals.intersection(record.interval)
        if selected.is_empty():
            continue
        if record.quantity_kind != quantity_kind:
            raise IncompatibleWeightUnitError(
                "Physical exposure and observed market-volume weights require separate explicitly identified quantity inputs."
            )
        if record.is_projected and not allow_projected_quantities:
            raise HistoricalPeriodCoverageError(
                "Projected quantity profiles require explicit permission."
            )
        covered = covered.union(selected)
        units.add(record.unit)
        sources.extend(record.provenance)
        projected |= record.is_projected
        quantity = Fraction(record.quantity)
        elapsed = sum((microseconds(i.end - i.start) for i in selected), 0)
        if record.quantity_basis in (
            QuantityBasis.TOTAL_QUANTITY,
            QuantityBasis.OBSERVED_VOLUME,
        ):
            if selected != IntervalSet((record.interval,)) and not allow_uniform_totals:
                raise InvalidPeriodWeightError(
                    "Splitting a contractual total needs explicit uniform-allocation authorisation or a finer quantity profile."
                )
            result += quantity * Fraction(
                elapsed, microseconds(record.interval.duration)
            )
        elif record.quantity_basis == QuantityBasis.QUANTITY_PER_HOUR:
            result += quantity * Fraction(elapsed, 3600000000)
        elif record.quantity_basis == QuantityBasis.QUANTITY_PER_DAY:
            result += quantity * day_measure(period, selected)
        elif record.quantity_basis in (
            QuantityBasis.CONTINUOUS_RATE,
            QuantityBasis.CAPACITY,
        ):
            if record.rate_period is None:
                raise IncompatibleWeightUnitError(
                    "Capacity/flow integration requires an externally normalised rate and explicit denominator duration."
                )
            result += quantity * Fraction(elapsed, microseconds(record.rate_period))
        else:
            raise InvalidPeriodWeightError(
                "Custom quantity integration requires an externally supplied weighting measure."
            )
    if len(units) > 1:
        raise IncompatibleWeightUnitError(
            "All weighting quantities must use a compatible explicitly normalised unit."
        )
    if not intervals.difference(covered).is_empty():
        raise MissingQuantityProfileError(
            "Quantity profile does not cover all eligible parent time."
        )
    return (
        result,
        next(iter(units), target_unit or "quantity"),
        tuple(sources),
        projected,
    )


def calculate_period_weight(
    period,
    method=None,
    *,
    intervals=None,
    calendar=None,
    fixings=None,
    quantities=None,
    target_unit=None,
    normaliser=None,
    allow_uniform_totals=False,
    custom_measure=None,
    allow_projected_quantities=False,
):
    if method is None:
        method = (
            None if period.profile is None else period.profile.default_weighting_method
        )
    if method is None:
        raise MissingPeriodContextError(
            "Choose an explicit contractual weighting measure or a versioned profile default."
        )
    method = WeightingMethod.from_wire(method)
    selected = period.eligible_intervals if intervals is None else intervals
    if not selected.difference(period.eligible_intervals).is_empty():
        raise InvalidPeriodWeightError("Measured intervals exceed period eligibility.")
    duration = sum((microseconds(i.duration) for i in selected), 0)
    sources = period.provenance
    projected = period.is_projected
    observations = None
    if method == WeightingMethod.EQUAL:
        value = Fraction(0 if selected.is_empty() else 1)
        unit = "component"
    elif method in (
        WeightingMethod.DELIVERY_HOURS,
        WeightingMethod.ELAPSED_SECONDS,
        WeightingMethod.PEAKLOAD_HOURS,
        WeightingMethod.OFFPEAK_HOURS,
    ):
        if method in (WeightingMethod.PEAKLOAD_HOURS, WeightingMethod.OFFPEAK_HOURS):
            kind = (
                None
                if period.profile is None or period.profile.delivery_profile is None
                else period.profile.delivery_profile.kind
            )
            if kind != (
                "peakload" if method == WeightingMethod.PEAKLOAD_HOURS else "offpeak"
            ):
                raise IncompatiblePeriodError(
                    "Requested load measure does not match the resolved delivery profile."
                )
        hours = method != WeightingMethod.ELAPSED_SECONDS
        value = Fraction(duration, 3600000000 if hours else 1000000)
        unit = "hour" if hours else "second"
    elif method in (
        WeightingMethod.CALENDAR_DAYS,
        WeightingMethod.BUSINESS_DAYS,
        WeightingMethod.TRADING_DAYS,
    ):
        kind = {
            WeightingMethod.CALENDAR_DAYS: "calendar",
            WeightingMethod.BUSINESS_DAYS: "business",
            WeightingMethod.TRADING_DAYS: "trading",
        }[method]
        value = day_measure(period, selected, calendar=calendar, kind=kind)
        unit = "day_equivalent"
    elif method == WeightingMethod.DELIVERY_INTERVALS:
        resolution = (
            None
            if period.profile is None or period.profile.delivery_profile is None
            else period.profile.delivery_profile.resolution
        )
        if resolution is None:
            raise MissingPeriodContextError(
                "Delivery-interval weights need the contractual interval resolution."
            )
        value = Fraction(duration, microseconds(resolution))
        unit = "delivery_interval"
        if value.denominator != 1:
            raise IncompatibleResolutionError(
                "Partial delivery intervals cannot be counted as complete observations."
            )
    elif method in (WeightingMethod.PRICING_DAYS, WeightingMethod.FIXING_COUNT):
        if fixings is None:
            raise MissingPeriodContextError(
                "Observation weights require an explicit contractual fixing schedule, including unavailable observations."
            )
        schedule = tuple(getattr(fixings, "fixings", fixings))
        if hasattr(fixings, "as_of") and fixings.as_of > period.as_of:
            raise HistoricalPeriodCoverageError(
                "Fixing schedule uses future information."
            )
        if period.benchmark_id is not None and any(
            f.benchmark_id != period.benchmark_id for f in schedule
        ):
            raise IncompatiblePeriodError("Fixings belong to another benchmark.")
        chosen = [f for f in schedule if selected.contains(f.observation_timestamp)]
        if method == WeightingMethod.PRICING_DAYS:
            totals = {}
            for fixing in schedule:
                if period.eligible_intervals.contains(fixing.observation_timestamp):
                    day = fixing.observation_timestamp.to_local(
                        period.timezone
                    ).naive.date()
                    totals[day] = totals.get(day, Fraction(0)) + Fraction(fixing.weight)
            value = sum(
                (
                    Fraction(f.weight)
                    / totals[
                        f.observation_timestamp.to_local(period.timezone).naive.date()
                    ]
                    for f in chosen
                    if totals[
                        f.observation_timestamp.to_local(period.timezone).naive.date()
                    ]
                ),
                Fraction(0),
            )
            unit = "pricing_day"
        else:
            value = sum((Fraction(f.weight) for f in chosen), Fraction(0))
            unit = "fixing_weight"
        observations = len(chosen)
    elif method == WeightingMethod.CUSTOM:
        if not callable(custom_measure):
            raise InvalidPeriodWeightError(
                "Custom weighting requires a trusted deterministic measure."
            )
        raw, unit = custom_measure(period, selected, period.as_of)
        value = Fraction(decimal(raw))
    else:
        value, unit, extra, quantity_projected = quantity_measure(
            period,
            selected,
            quantities,
            target_unit=target_unit,
            normaliser=normaliser,
            allow_uniform_totals=allow_uniform_totals,
            quantity_kind="market_volume"
            if method == WeightingMethod.MARKET_VOLUME
            else "physical",
            allow_projected_quantities=allow_projected_quantities,
        )
        sources += extra
        projected |= quantity_projected
    return PeriodWeight(
        period.period_id,
        as_decimal(value),
        None,
        unit,
        method,
        len(selected),
        observations,
        projected,
        sources,
    )


def calculate_period_weights(
    parent_period,
    components,
    method=None,
    *,
    require_complete=True,
    zero_policy="raise",
    **measure,
):
    if method is None:
        method = (
            None
            if parent_period.profile is None
            else parent_period.profile.default_weighting_method
        )
    if method is None:
        raise MissingPeriodContextError(
            "Choose an explicit contractual weighting measure or a versioned profile default."
        )
    components = tuple(components)
    method = WeightingMethod.from_wire(method)
    if measure.get("quantities") is not None:
        measure["quantities"] = tuple(measure["quantities"])
    if measure.get("fixings") is not None and not hasattr(
        measure["fixings"], "fixings"
    ):
        measure["fixings"] = tuple(measure["fixings"])
    validate_period_partition(
        parent_period, components, require_complete=require_complete
    )
    union = IntervalSet(i for p in components for i in p.eligible_intervals)
    complete = union == parent_period.eligible_intervals
    if method == WeightingMethod.EQUAL:
        raw = tuple(calculate_period_weight(p, method, **measure) for p in components)
        denominator = sum((Fraction(w.raw_weight) for w in raw), Fraction(0))
        if not complete:
            raise InvalidPeriodWeightError(
                "Equal-component weighting requires complete declared coverage, not an implicit treatment of residual time."
            )
    else:
        parent_weight = calculate_period_weight(parent_period, method, **measure)
        denominator = Fraction(parent_weight.raw_weight)
        raw = tuple(
            replace(
                calculate_period_weight(
                    parent_period, method, intervals=p.eligible_intervals, **measure
                ),
                period_id=p.period_id,
            )
            for p in components
        )
    if len({w.weight_unit for w in raw}) > 1:
        raise IncompatibleWeightUnitError("Component measures use incompatible units.")
    if denominator == 0:
        if zero_policy != "return_unscaled":
            raise ZeroTotalWeightError("Cannot normalise a zero-weight period.")
        weighted = raw
    else:
        with localcontext() as ctx:
            ctx.prec = 50
            weighted = tuple(
                replace(
                    w,
                    normalised_weight=as_decimal(Fraction(w.raw_weight) / denominator),
                )
                for w in raw
            )
            # Equal raw measures receive equal Decimal weights. Rounding error is
            # checked against tolerance rather than assigned to an arbitrary last component.
    total = as_decimal(sum((Fraction(w.raw_weight) for w in raw), Fraction(0)))
    result = PeriodWeightSet(
        parent_period.period_id,
        weighted,
        total,
        raw[0].weight_unit if raw else "empty",
        method,
        parent_period.calendar_versions,
        parent_period.profile_version,
        parent_period.as_of,
        complete,
        ()
        if complete
        else (
            "Partial coverage: weights retain the full parent denominator; missing exposure was not renormalised away.",
        ),
        as_decimal(denominator),
    )
    validate_period_weights(result)
    return result


def validate_period_weights(weights, *, tolerance=Decimal("1e-40")):
    values = weights.component_weights
    if len({w.period_id for w in values}) != len(values):
        raise InvalidPeriodWeightError("Duplicate component weights.")
    total = sum((Fraction(w.raw_weight) for w in values), Fraction(0))
    if abs(as_decimal(total) - weights.total_raw_weight) > tolerance:
        raise InvalidPeriodWeightError("Raw weight totals disagree.")
    if any(
        w.weight_unit != weights.weight_unit
        or w.weighting_method != weights.weighting_method
        for w in values
    ):
        raise IncompatibleWeightUnitError("Weight-set units/methods are inconsistent.")
    if (
        weights.is_complete
        and weights.total_raw_weight > 0
        and (
            any(w.normalised_weight is None for w in values)
            or abs(
                sum((Fraction(w.normalised_weight) for w in values), Fraction(0)) - 1
            )
            > Fraction(tolerance)
        )
    ):
        raise InvalidPeriodWeightError(
            "Complete normalised component weights must sum to one."
        )
    denominator = weights.normalisation_raw_weight
    if denominator is not None and denominator > 0:
        for weight in values:
            if weight.normalised_weight is None or abs(
                Fraction(weight.normalised_weight)
                - Fraction(weight.raw_weight) / Fraction(denominator)
            ) > Fraction(tolerance):
                raise InvalidPeriodWeightError(
                    "Normalised weight disagrees with the declared raw denominator."
                )
    return True


def normalise_period_weights(weights):
    values = tuple(weights)
    total = sum((Fraction(w.raw_weight) for w in values), Fraction(0))
    if total == 0:
        raise ZeroTotalWeightError("Cannot normalise zero raw weight.")
    return tuple(
        replace(w, normalised_weight=as_decimal(Fraction(w.raw_weight) / total))
        for w in values
    )


def explain_period_weights(weights):
    return {
        "parent": weights.parent_period_id,
        "method": weights.weighting_method,
        "unit": weights.weight_unit,
        "total_raw_weight": weights.total_raw_weight,
        "components": weights.component_weights,
        "complete": weights.is_complete,
        "warnings": weights.warnings,
    }

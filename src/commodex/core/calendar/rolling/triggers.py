"""Triggers operate only on synchronised observations visible at the decision."""

import itertools
import operator
from datetime import timedelta
from decimal import Decimal, localcontext

from ..lifecycle.types import instant
from ..types import UTCTimestamp
from .enums import ObservationPolicy, ObservationType, RollTriggerType
from .exceptions import (
    InvalidRollSpecification,
    RollInformationLeakError,
    UnavailableObservation,
)
from .observations.providers import ObservationView, get_synchronised_observations
from .types import TriggerResult, number


def calculate_volume_ratio(outgoing, incoming, *, zero_policy="raise"):
    outgoing, incoming = number(outgoing), number(incoming)
    if outgoing < 0 or incoming < 0:
        raise InvalidRollSpecification("Volume cannot be negative.")
    if outgoing == 0:
        if zero_policy == "missing":
            return None
        raise UnavailableObservation("Outgoing volume is zero; ratio is undefined.")
    with localcontext() as ctx:
        ctx.prec = 34
        return incoming / outgoing


def calculate_volume_share(outgoing, incoming):
    outgoing, incoming = number(outgoing), number(incoming)
    if min(outgoing, incoming) < 0 or outgoing + incoming == 0:
        raise UnavailableObservation(
            "Volume share is undefined for zero/negative total."
        )
    with localcontext() as ctx:
        ctx.prec = 34
        return incoming / (incoming + outgoing)


def _crossover(
    kind,
    outgoing,
    incoming,
    provider,
    *,
    as_of,
    threshold=Decimal(1),
    persistence=1,
    lookback=timedelta(days=30),
    comparison=">=",
    settings=None,
    observation_policy="raise",
):
    as_of, threshold = instant(as_of), number(threshold)
    if threshold <= 0 or type(persistence) is not int or not 1 <= persistence <= 10000:
        raise InvalidRollSpecification("Invalid crossover threshold/persistence.")
    operations = {
        ">": operator.gt,
        ">=": operator.ge,
        "<": operator.lt,
        "<=": operator.le,
    }
    if comparison not in operations:
        raise InvalidRollSpecification("Invalid crossover comparison.")
    pairs = get_synchronised_observations(
        provider,
        outgoing,
        incoming,
        kind,
        as_of=as_of,
        lookback=lookback,
        count=persistence,
        settings=settings,
        policy=observation_policy,
    )
    ratios = tuple(calculate_volume_ratio(a.value, b.value) for a, b in pairs)
    return TriggerResult(
        all(operations[comparison](v, threshold) for v in ratios),
        as_of,
        tuple(o.observation_id for pair in pairs for o in pair),
        (
            ("ratios", ratios),
            ("comparison", comparison, threshold),
            ("persistence", persistence),
            (
                "observation_policy",
                ObservationPolicy.from_wire(observation_policy).value,
                tuple(a.observation_period_end for a, b in pairs),
            ),
        ),
    )


def detect_volume_crossover(outgoing, incoming, provider, **kwargs):
    return _crossover(ObservationType.VOLUME, outgoing, incoming, provider, **kwargs)


def detect_open_interest_crossover(outgoing, incoming, provider, **kwargs):
    return _crossover(
        ObservationType.OPEN_INTEREST, outgoing, incoming, provider, **kwargs
    )


def detect_persistent_volume_crossover(
    outgoing, incoming, provider, *, persistence=2, **kwargs
):
    return detect_volume_crossover(
        outgoing, incoming, provider, persistence=persistence, **kwargs
    )


def detect_persistent_open_interest_crossover(
    outgoing, incoming, provider, *, persistence=2, **kwargs
):
    return detect_open_interest_crossover(
        outgoing, incoming, provider, persistence=persistence, **kwargs
    )


calculate_open_interest_ratio = calculate_volume_ratio
calculate_open_interest_share = calculate_volume_share


def calculate_rolling_average_volume(values, window):
    values = tuple(number(v) for v in values)
    if (
        type(window) is not int
        or not 1 <= window <= len(values)
        or any(v < 0 for v in values)
    ):
        raise InvalidRollSpecification("Invalid volume window.")
    with localcontext() as ctx:
        ctx.prec = 34
        return tuple(
            sum(values[i - window : i], Decimal(0)) / window
            for i in range(window, len(values) + 1)
        )


def calculate_volume_migration(outgoing, incoming):
    pairs = tuple(zip(outgoing, incoming, strict=True))
    shares = tuple(calculate_volume_share(a, b) for a, b in pairs)
    return tuple(b - a for a, b in itertools.pairwise(shares))


calculate_open_interest_migration = calculate_volume_migration


def calculate_open_interest_change(values):
    values = tuple(number(v) for v in values)
    if any(v < 0 for v in values):
        raise InvalidRollSpecification("Open interest cannot be negative.")
    return tuple(b - a for a, b in itertools.pairwise(values))


def validate_volume_observations(observations):
    if any(
        o.observation_type != ObservationType.VOLUME or o.value < 0
        for o in observations
    ):
        raise InvalidRollSpecification("Expected valid volume records.")
    return True


def evaluate_roll_trigger(
    spec,
    outgoing,
    incoming,
    *,
    as_of,
    observation_provider=None,
    observation_policy=ObservationPolicy.RAISE,
    settings=None,
    trigger_at=None,
    date_context=None,
    fallback=None,
    extensions=None,
    holding_start=None,
    _depth=0,
):
    if _depth >= 64:
        raise InvalidRollSpecification("Composite trigger recursion limit exceeded.")
    as_of, kind = instant(as_of), spec.trigger_type
    if date_context is not None:
        if date_context.as_of is not None and date_context.as_of != as_of:
            raise RollInformationLeakError(
                "Trigger date-rule context uses a different information cutoff."
            )
        from dataclasses import replace

        date_context = replace(date_context, as_of=as_of)
    try:
        if kind == RollTriggerType.CONDITIONAL:
            if len(spec.children) != 3:
                raise InvalidRollSpecification(
                    "Conditional trigger requires condition, true branch and false branch."
                )
            condition = evaluate_roll_trigger(
                spec.children[0],
                outgoing,
                incoming,
                as_of=as_of,
                observation_provider=observation_provider,
                observation_policy=observation_policy,
                settings=settings,
                trigger_at=trigger_at,
                date_context=date_context,
                fallback=fallback,
                extensions=extensions,
                holding_start=holding_start,
                _depth=_depth + 1,
            )
            if condition.triggered is None:
                return condition
            branch = 1 if condition.triggered else 2
            selected = evaluate_roll_trigger(
                spec.children[branch],
                outgoing,
                incoming,
                as_of=as_of,
                observation_provider=observation_provider,
                observation_policy=observation_policy,
                settings=settings,
                trigger_at=trigger_at,
                date_context=date_context,
                fallback=fallback,
                extensions=extensions,
                holding_start=holding_start,
                _depth=_depth + 1,
            )
            from dataclasses import replace

            return replace(
                selected,
                observation_ids=tuple(
                    dict.fromkeys(condition.observation_ids + selected.observation_ids)
                ),
                trace=condition.trace
                + (("conditional_branch", branch),)
                + selected.trace,
                warnings=condition.warnings + selected.warnings,
            )
        if kind == RollTriggerType.FIXED_HOLDING_PERIOD:
            from ..lifecycle.types import ExternalEventRecord

            if spec.holding_period is None or not isinstance(
                holding_start, ExternalEventRecord
            ):
                raise InvalidRollSpecification(
                    "Holding-period trigger requires its duration and a timestamped external entry record."
                )
            if max(holding_start.published_at, holding_start.recorded_at) > as_of:
                raise RollInformationLeakError(
                    "Position entry was unavailable at the decision."
                )
            if not isinstance(holding_start.value, UTCTimestamp):
                raise InvalidRollSpecification(
                    "Position entry requires an absolute timestamp."
                )
            trigger = holding_start.value + spec.holding_period
            return TriggerResult(
                as_of >= trigger,
                as_of,
                trace=(
                    (
                        "holding_period",
                        holding_start.key,
                        holding_start.value,
                        spec.holding_period,
                    ),
                ),
            )
        if kind in (
            RollTriggerType.VOLUME_CROSSOVER,
            RollTriggerType.OPEN_INTEREST_CROSSOVER,
        ):
            if observation_provider is None:
                raise UnavailableObservation(
                    "Market trigger requires an observation provider."
                )
            return _crossover(
                ObservationType.VOLUME
                if kind == RollTriggerType.VOLUME_CROSSOVER
                else ObservationType.OPEN_INTEREST,
                outgoing.contract_id,
                incoming.contract_id,
                observation_provider,
                as_of=as_of,
                threshold=spec.threshold,
                persistence=spec.persistence,
                lookback=spec.lookback,
                comparison=spec.comparison,
                settings=settings,
                observation_policy=observation_policy,
            )
        if kind == RollTriggerType.COMPOSITE:
            if not spec.children:
                raise InvalidRollSpecification("Composite trigger cannot be empty.")
            results = tuple(
                evaluate_roll_trigger(
                    child,
                    outgoing,
                    incoming,
                    as_of=as_of,
                    observation_provider=observation_provider,
                    observation_policy=observation_policy,
                    settings=settings,
                    trigger_at=trigger_at,
                    date_context=date_context,
                    fallback=fallback,
                    extensions=extensions,
                    holding_start=holding_start,
                    _depth=_depth + 1,
                )
                for child in spec.children
            )
            states = tuple(r.triggered for r in results)
            if spec.combination == "all":
                state = False if False in states else None if None in states else True
            else:
                state = True if True in states else None if None in states else False
            return TriggerResult(
                state,
                as_of,
                tuple(dict.fromkeys(i for r in results for i in r.observation_ids)),
                tuple(r.trace for r in results),
                tuple(w for r in results for w in r.warnings),
            )
        if kind in (
            RollTriggerType.LIQUIDITY_THRESHOLD,
            RollTriggerType.SPREAD_THRESHOLD,
            RollTriggerType.DEPTH_THRESHOLD,
            RollTriggerType.OBSERVATION_THRESHOLD,
        ):
            if observation_provider is None:
                raise UnavailableObservation("Liquidity trigger requires observations.")
            factor = (
                spec.observation_type
                if kind == RollTriggerType.OBSERVATION_THRESHOLD
                else {
                    RollTriggerType.LIQUIDITY_THRESHOLD: ObservationType.LIQUIDITY_SCORE,
                    RollTriggerType.SPREAD_THRESHOLD: ObservationType.SPREAD,
                    RollTriggerType.DEPTH_THRESHOLD: ObservationType.MARKET_DEPTH,
                }[kind]
            )
            if factor is None:
                raise InvalidRollSpecification(
                    "Observation threshold must specify its measured factor."
                )
            record = ObservationView(
                observation_provider, as_of
            ).get_latest_observation(outgoing.contract_id, factor)
            if record is None:
                raise UnavailableObservation("Missing liquidity observation.")
            from .observations.providers import is_observation_available
            from .types import ObservationSettings

            policy_settings = settings or getattr(
                observation_provider, "settings", ObservationSettings()
            )
            if (
                record.contract_id != outgoing.contract_id
                or record.observation_type != factor
            ):
                raise InvalidRollSpecification(
                    "Threshold provider returned a different contract or factor."
                )
            if (
                not is_observation_available(record, as_of, policy_settings)
                or as_of - record.observation_period_end > policy_settings.max_age
            ):
                raise UnavailableObservation(
                    "Unavailable or stale threshold observation."
                )
            operation = {
                ">": operator.gt,
                ">=": operator.ge,
                "<": operator.lt,
                "<=": operator.le,
            }[spec.comparison]
            return TriggerResult(
                operation(record.value, spec.threshold),
                as_of,
                (record.observation_id,),
                ((factor.value, record.value, spec.threshold),),
            )
        if kind == RollTriggerType.REMAINING_MATURITY:
            delta = outgoing.maturity - as_of
            microseconds = Decimal(
                (delta.days * 86400 + delta.seconds) * 1000000 + delta.microseconds
            )
            return TriggerResult(
                microseconds / Decimal(86400000000) <= spec.threshold,
                as_of,
                trace=(
                    ("remaining_calendar_days", microseconds / Decimal(86400000000)),
                ),
            )
        if kind == RollTriggerType.CUSTOM:
            if extensions is None:
                raise InvalidRollSpecification(
                    "Custom trigger requires a trusted extension registry."
                )
            result = extensions.evaluate(
                spec.custom_id,
                spec,
                outgoing,
                incoming,
                as_of,
                None
                if observation_provider is None
                else ObservationView(observation_provider, as_of),
            )
            if (
                not isinstance(result, TriggerResult)
                or result.decision_timestamp != as_of
            ):
                raise InvalidRollSpecification(
                    "Custom trigger returned an invalid result."
                )
            return result
        value = trigger_at
        if spec.date_rule is not None:
            if date_context is None:
                raise InvalidRollSpecification(
                    "Calendar trigger requires an explicit local-date RuleContext."
                )
            from ..date_rules import evaluate_rule

            anchor = outgoing.reference.tenor
            from ..tenors import tenor_to_date_range

            value = evaluate_rule(
                spec.date_rule, tenor_to_date_range(anchor).start, context=date_context
            )
        elif kind == RollTriggerType.FIXED_DATE:
            value = spec.fixed_date
        elif kind == RollTriggerType.CONTRACT_EVENT and value is None:
            events = [
                e
                for e in outgoing.lifecycle.events
                if e.event_type.value == spec.event_type
            ]
            if len(events) != 1 or events[0].value is None:
                raise UnavailableObservation("Trigger event is unresolved.")
            value = events[0].value
        if value is None:
            raise InvalidRollSpecification(
                "This trigger requires a configured date rule, explicit trigger timestamp or trusted custom implementation."
            )
        if isinstance(value, UTCTimestamp):
            value = value - spec.lead_time
            triggered = as_of >= value
        else:
            if spec.lead_time:
                raise InvalidRollSpecification(
                    "Elapsed lead time requires an exact timestamp; date offsets use the calendar rule engine."
                )
            if date_context is None:
                raise InvalidRollSpecification(
                    "Date-valued triggers require an explicit decision timezone."
                )
            triggered = as_of.to_local(date_context.timezone).naive.date() >= value
        return TriggerResult(
            triggered, as_of, trace=(("configured_trigger", kind.value, value),)
        )
    except UnavailableObservation as exc:
        policy = ObservationPolicy.from_wire(observation_policy)
        if policy in (
            ObservationPolicy.RAISE,
            ObservationPolicy.REQUIRE_COMPLETE_WINDOW,
            ObservationPolicy.USE_LAST_AVAILABLE,
        ):
            raise
        if policy == ObservationPolicy.SKIP_DECISION:
            return TriggerResult(None, as_of, warnings=(str(exc),))
        if fallback is None:
            raise UnavailableObservation(
                "An explicit configured fallback is required."
            ) from exc
        result = fallback(spec, outgoing, incoming, as_of)
        if not isinstance(result, TriggerResult) or result.decision_timestamp != as_of:
            raise InvalidRollSpecification("Invalid fallback result.")
        from dataclasses import replace

        return replace(
            result,
            trace=result.trace + (("observation_fallback", policy.value, str(exc)),),
            warnings=result.warnings + (str(exc),),
        )

"""Contractual fallback waterfall execution for missing or disrupted benchmarks (Section 9)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal

from ....core.conventions.benchmarks.enums import FallbackAction
from ....core.conventions.benchmarks.fallback import BenchmarkFallbackPolicy, FallbackStep
from ....core.conventions.benchmarks.identifiers import BenchmarkId
from .types import BenchmarkFallbackResolution, BenchmarkObservation

__all__ = (
    "BenchmarkFallbackPolicy",
    "FallbackStep",
    "BenchmarkFallbackResolution",
    "resolve_benchmark_fallback",
)


def resolve_benchmark_fallback(
    benchmark_id: BenchmarkId | str,
    *,
    reference_date: date,
    policy: BenchmarkFallbackPolicy,
    historical_observations: Sequence[BenchmarkObservation] = (),
    secondary_observations: Mapping[str, BenchmarkObservation] | None = None,
    dealer_poll_value: Decimal | None = None,
) -> BenchmarkFallbackResolution:
    """Execute ``policy.steps`` in priority order for a missing/disrupted benchmark on ``reference_date``."""
    bid = BenchmarkId.coerce(benchmark_id)
    if type(reference_date) is not date:
        raise TypeError("reference_date must be an exact civil date")
    if not isinstance(policy, BenchmarkFallbackPolicy):
        raise TypeError("policy must be a BenchmarkFallbackPolicy")

    prior_obs = sorted(
        (o for o in historical_observations if o.benchmark_id == bid and o.reference_date < reference_date),
        key=lambda o: o.reference_date,
        reverse=True,
    )
    next_obs = sorted(
        (o for o in historical_observations if o.benchmark_id == bid and o.reference_date > reference_date),
        key=lambda o: o.reference_date,
    )
    sec_map = secondary_observations or {}

    for step in policy.steps:
        if step.action is FallbackAction.PRIOR_OBSERVATION:
            for obs in prior_obs:
                gap = (reference_date - obs.reference_date).days
                if step.max_lookback_days is None or gap <= step.max_lookback_days:
                    return BenchmarkFallbackResolution(
                        original_benchmark_id=bid,
                        reference_date=reference_date,
                        action_taken=step.action,
                        resolved_value=obs.value + step.spread_adjustment,
                        source_observation_date=obs.reference_date,
                        spread_adjustment=step.spread_adjustment,
                        step_priority=step.priority,
                        notes=step.notes,
                    )

        elif step.action is FallbackAction.NEXT_OBSERVATION:
            for obs in next_obs:
                gap = (obs.reference_date - reference_date).days
                if step.max_deferral_days is None or gap <= step.max_deferral_days:
                    return BenchmarkFallbackResolution(
                        original_benchmark_id=bid,
                        reference_date=reference_date,
                        action_taken=step.action,
                        resolved_value=obs.value + step.spread_adjustment,
                        source_observation_date=obs.reference_date,
                        spread_adjustment=step.spread_adjustment,
                        step_priority=step.priority,
                        notes=step.notes,
                    )

        elif step.action is FallbackAction.INTERPOLATE:
            if prior_obs and next_obs:
                p0 = prior_obs[0]
                p1 = next_obs[0]
                total_days = Decimal((p1.reference_date - p0.reference_date).days)
                elapsed = Decimal((reference_date - p0.reference_date).days)
                interp = p0.value + (p1.value - p0.value) * (elapsed / total_days) + step.spread_adjustment
                return BenchmarkFallbackResolution(
                    original_benchmark_id=bid,
                    reference_date=reference_date,
                    action_taken=step.action,
                    resolved_value=interp,
                    spread_adjustment=step.spread_adjustment,
                    step_priority=step.priority,
                    notes=step.notes,
                )

        elif step.action is FallbackAction.SECONDARY_BENCHMARK and step.substitute_benchmark_id is not None:
            sub_key = str(step.substitute_benchmark_id)
            sub_obs = sec_map.get(sub_key)
            if sub_obs is not None and sub_obs.reference_date == reference_date:
                return BenchmarkFallbackResolution(
                    original_benchmark_id=bid,
                    reference_date=reference_date,
                    action_taken=step.action,
                    resolved_value=sub_obs.value + step.spread_adjustment,
                    substitute_benchmark_id=step.substitute_benchmark_id,
                    source_observation_date=sub_obs.reference_date,
                    spread_adjustment=step.spread_adjustment,
                    step_priority=step.priority,
                    notes=step.notes,
                )

        elif step.action is FallbackAction.DEALER_POLL and dealer_poll_value is not None:
            if isinstance(dealer_poll_value, (bool, float)):
                raise TypeError("dealer_poll_value must be Decimal")
            return BenchmarkFallbackResolution(
                original_benchmark_id=bid,
                reference_date=reference_date,
                action_taken=step.action,
                resolved_value=dealer_poll_value + step.spread_adjustment,
                spread_adjustment=step.spread_adjustment,
                step_priority=step.priority,
                notes=step.notes,
            )

        elif step.action is FallbackAction.AVERAGE_AVAILABLE:
            same_series = [o for o in historical_observations if o.benchmark_id == bid]
            if same_series:
                avg = sum((o.value for o in same_series), Decimal("0")) / Decimal(len(same_series))
                return BenchmarkFallbackResolution(
                    original_benchmark_id=bid,
                    reference_date=reference_date,
                    action_taken=step.action,
                    resolved_value=avg + step.spread_adjustment,
                    spread_adjustment=step.spread_adjustment,
                    step_priority=step.priority,
                    notes=step.notes,
                )

        elif step.action is FallbackAction.PROVISIONAL_THEN_TRUE_UP and prior_obs:
            obs = prior_obs[0]
            return BenchmarkFallbackResolution(
                original_benchmark_id=bid,
                reference_date=reference_date,
                action_taken=step.action,
                resolved_value=obs.value + step.spread_adjustment,
                source_observation_date=obs.reference_date,
                spread_adjustment=step.spread_adjustment,
                step_priority=step.priority,
                is_provisional=True,
                notes=step.notes,
            )

        elif step.action is FallbackAction.DEFER_OBSERVATION:
            return BenchmarkFallbackResolution(
                original_benchmark_id=bid,
                reference_date=reference_date,
                action_taken=step.action,
                resolved_value=None,
                step_priority=step.priority,
                notes=step.notes,
            )

        elif step.action is FallbackAction.ERROR:
            raise ValueError(
                f"Fallback waterfall reached terminal ERROR step for benchmark {bid!r} on {reference_date}"
            )

    raise ValueError(f"No fallback step could resolve benchmark {bid!r} on {reference_date}")

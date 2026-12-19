"""Continuous barrier monitoring returning INDETERMINATE when sparse coverage is insufficient (Section 11.3).

Strictly adheres to Section 11.3:
- Continuous monitoring cannot be reconstructed reliably from arbitrary sparse observations.
- Where coverage is insufficient, returns ``BarrierTriggerStatus.INDETERMINATE`` unless
  an observed breach already occurred or external evidence establishes the trigger state.
- Zero Brownian bridge simulation.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from ..enums import BoundaryTreatment
from .discrete import extract_barrier_path, is_monitoring_complete
from .trigger_state import (
    BarrierDirection,
    BarrierTriggerState,
    BarrierTriggerStatus,
    is_barrier_crossed,
    resolve_prior_or_external_trigger,
)

__all__ = ("evaluate_continuous_barrier",)


def _has_continuous_coverage_attestation(context: Any, path_key: str) -> bool:
    if context is None:
        return False
    if isinstance(context, Mapping):
        flag = context.get(f"{path_key}__continuous_coverage_confirmed", context.get("continuous_coverage_confirmed"))
        return bool(flag) is True
    meta = getattr(context, "metadata", None)
    if isinstance(meta, Mapping):
        flag = meta.get(f"{path_key}__continuous_coverage_confirmed", meta.get("continuous_coverage_confirmed"))
        return bool(flag) is True
    return False


def evaluate_continuous_barrier(
    *,
    context: Any,
    path_key: str,
    barrier_level: Decimal,
    direction: BarrierDirection,
    boundary: BoundaryTreatment = BoundaryTreatment.INCLUSIVE,
    external_event_key: str | None = None,
) -> BarrierTriggerState:
    """Evaluate a continuously monitored barrier without Brownian bridge guesswork (Section 11.3)."""
    prior = resolve_prior_or_external_trigger(context, external_event_key=external_event_key)
    if prior is not None:
        return prior

    obs = extract_barrier_path(context, path_key)
    if obs is None or not obs:
        return BarrierTriggerState(
            status=BarrierTriggerStatus.INDETERMINATE,
            source="continuous_monitoring",
            detail="missing_continuous_observations_and_no_external_event",
        )

    # An explicitly observed crossing proves trigger occurred even without full continuous coverage!
    for pt in obs:
        if is_barrier_crossed(pt.value, barrier_level, direction, boundary):
            return BarrierTriggerState(
                status=BarrierTriggerStatus.TRIGGERED,
                triggered_at=pt.observed_at,
                trigger_price=pt.value,
                breach_fraction=Decimal("1"),
                source="continuous_monitoring",
                detail="observed_breach_confirmed",
            )

    # Without an observed breach, we MUST NOT declare NOT_TRIGGERED from arbitrary sparse observations!
    if not _has_continuous_coverage_attestation(context, path_key):
        return BarrierTriggerState(
            status=BarrierTriggerStatus.INDETERMINATE,
            source="continuous_monitoring",
            detail="insufficient_continuous_coverage_sparse_observations",
        )

    if not is_monitoring_complete(context, path_key):
        return BarrierTriggerState(
            status=BarrierTriggerStatus.INDETERMINATE,
            source="continuous_monitoring",
            detail="continuous_monitoring_window_open",
        )

    return BarrierTriggerState(
        status=BarrierTriggerStatus.NOT_TRIGGERED,
        source="continuous_monitoring",
        detail="continuous_monitoring_completed_with_attested_coverage",
    )

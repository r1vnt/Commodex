"""Discrete barrier monitoring over ordered observation paths (Section 11.2 & 11.3)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..enums import BoundaryTreatment
from ..primitives.types import DimensionalValue, _exact_decimal
from .trigger_state import (
    BarrierDirection,
    BarrierTriggerState,
    BarrierTriggerStatus,
    is_barrier_crossed,
    resolve_prior_or_external_trigger,
)

__all__ = (
    "BarrierObservation",
    "coerce_barrier_observations",
    "is_monitoring_complete",
    "evaluate_discrete_barrier",
)


@dataclass(frozen=True, slots=True)
class BarrierObservation:
    """Single discrete barrier monitoring observation (value + optional timestamp/date)."""

    value: Decimal
    observed_at: datetime | None = None
    observation_date: date | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        if self.observed_at is not None and (
            not isinstance(self.observed_at, datetime) or self.observed_at.tzinfo is None
        ):
            raise ValueError("BarrierObservation.observed_at must be timezone-aware UTC datetime or None")


def coerce_barrier_observations(raw: Any, key: str = "path") -> tuple[BarrierObservation, ...] | None:
    """Coerce a sequence of ``BarrierObservation``, ``DimensionalValue``, path points, or ``Decimal`` into observations."""
    if raw is None:
        return None
    if hasattr(raw, "points"):
        seq = raw.points
    elif isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        seq = raw
    else:
        return None

    out: list[BarrierObservation] = []
    for idx, item in enumerate(seq):
        if isinstance(item, BarrierObservation):
            out.append(item)
        elif isinstance(item, DimensionalValue):
            out.append(BarrierObservation(value=item.value))
        elif hasattr(item, "value") and not isinstance(item, (Decimal, int, str)):
            ts = getattr(item, "timestamp", getattr(item, "observed_at", None))
            dt = getattr(item, "observation_date", None)
            out.append(BarrierObservation(value=_exact_decimal(item.value, f"{key}[{idx}]"), observed_at=ts, observation_date=dt))
        else:
            out.append(BarrierObservation(value=_exact_decimal(item, f"{key}[{idx}]")))
    return tuple(out)


def extract_barrier_path(context: Any, path_key: str) -> tuple[BarrierObservation, ...] | None:
    if context is None:
        return None
    raw = None
    if isinstance(context, Mapping):
        raw = context.get(path_key)
    elif hasattr(context, "get_observation_value"):
        v, ok, _ = context.get_observation_value(path_key)
        if ok:
            raw = v
    return coerce_barrier_observations(raw, path_key)


def is_monitoring_complete(context: Any, path_key: str) -> bool:
    """Determine whether the barrier monitoring period has concluded (defaults to True for completed test paths)."""
    if context is None:
        return False
    if isinstance(context, Mapping):
        flag = context.get(f"{path_key}__complete")
        if isinstance(flag, bool):
            return flag
        g = context.get("monitoring_complete")
        if isinstance(g, bool):
            return g
        return True
    meta = getattr(context, "metadata", None)
    if isinstance(meta, Mapping):
        flag = meta.get(f"{path_key}__complete", meta.get("monitoring_complete"))
        if isinstance(flag, bool):
            return flag
    return True


def evaluate_discrete_barrier(
    *,
    context: Any,
    path_key: str,
    barrier_level: Decimal,
    direction: BarrierDirection,
    boundary: BoundaryTreatment = BoundaryTreatment.INCLUSIVE,
    external_event_key: str | None = None,
) -> BarrierTriggerState:
    """Evaluate a discrete single-level barrier respecting prior state, external events, and partial paths."""
    prior = resolve_prior_or_external_trigger(context, external_event_key=external_event_key)
    if prior is not None:
        return prior

    obs = extract_barrier_path(context, path_key)
    if obs is None or not obs:
        return BarrierTriggerState(
            status=BarrierTriggerStatus.INDETERMINATE,
            source="discrete_monitoring",
            detail=f"missing_observations:{path_key}",
        )

    for pt in obs:
        if is_barrier_crossed(pt.value, barrier_level, direction, boundary):
            return BarrierTriggerState(
                status=BarrierTriggerStatus.TRIGGERED,
                triggered_at=pt.observed_at,
                trigger_price=pt.value,
                breach_fraction=Decimal("1"),
                source="discrete_monitoring",
                detail="discrete_barrier_crossed",
            )

    if not is_monitoring_complete(context, path_key):
        return BarrierTriggerState(
            status=BarrierTriggerStatus.INDETERMINATE,
            source="discrete_monitoring",
            detail="partial_path_monitoring_open",
        )

    return BarrierTriggerState(
        status=BarrierTriggerStatus.NOT_TRIGGERED,
        source="discrete_monitoring",
        detail="discrete_monitoring_completed_without_breach",
    )

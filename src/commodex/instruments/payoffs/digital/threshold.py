"""Threshold evaluation with explicit boundary equality, 3-valued Kleene logic, and unconfirmed triggers (Section 10.4)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...specifications.identifiers import _text
from ..enums import BoundaryTreatment
from ..linear.base import resolve_linear_input
from ..primitives.types import DimensionalValue, _exact_decimal

__all__ = (
    "MonitoringStyle",
    "ThresholdDirection",
    "LogicalCombinator",
    "TriggerStatus",
    "ThresholdEvaluation",
    "ThresholdCondition",
    "CompositeThresholdCondition",
    "evaluate_threshold_value",
    "evaluate_threshold",
    "evaluate_composite_threshold",
)


class MonitoringStyle(StrEnum):
    """Observation monitoring cadence for digital and touch triggers."""

    TERMINAL = "terminal"
    DISCRETE = "discrete"
    CONTINUOUS = "continuous"


class ThresholdDirection(StrEnum):
    """Directional threshold relation relative to barrier/strike level(s)."""

    ABOVE = "above"
    BELOW = "below"
    INSIDE_RANGE = "inside_range"
    OUTSIDE_RANGE = "outside_range"


class LogicalCombinator(StrEnum):
    """Boolean combinator across multiple independent thresholds."""

    AND = "and"
    OR = "or"


class TriggerStatus(StrEnum):
    """Three-valued contractual trigger state (unconfirmed MUST NOT coerce to false — Section 10.4)."""

    TRIGGERED = "triggered"
    NOT_TRIGGERED = "not_triggered"
    UNCONFIRMED = "unconfirmed"


@dataclass(frozen=True, slots=True, kw_only=True)
class ThresholdEvaluation:
    """Outcome of evaluating a single or composite threshold condition."""

    status: TriggerStatus
    observed_value: Decimal | None = None
    unresolved_keys: tuple[str, ...] = ()
    detail: str = ""

    @property
    def is_triggered(self) -> bool:
        return self.status is TriggerStatus.TRIGGERED

    @property
    def is_unconfirmed(self) -> bool:
        return self.status is TriggerStatus.UNCONFIRMED


@dataclass(frozen=True, slots=True, kw_only=True)
class ThresholdCondition:
    """Explicit single-observable threshold with configurable boundary inclusion/exclusion."""

    observable_key: str
    level: Decimal
    direction: ThresholdDirection = ThresholdDirection.ABOVE
    boundary: BoundaryTreatment = BoundaryTreatment.STRICT
    upper_level: Decimal | None = None
    upper_boundary: BoundaryTreatment | None = None
    monitoring: MonitoringStyle = MonitoringStyle.TERMINAL
    allow_negative: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "observable_key", _text(self.observable_key, "observable_key"))
        lvl = _exact_decimal(self.level, "level")
        object.__setattr__(self, "level", lvl)
        d = self.direction if isinstance(self.direction, ThresholdDirection) else ThresholdDirection(str(self.direction))
        object.__setattr__(self, "direction", d)
        b = self.boundary if isinstance(self.boundary, BoundaryTreatment) else BoundaryTreatment(str(self.boundary))
        object.__setattr__(self, "boundary", b)
        ul = _exact_decimal(self.upper_level, "upper_level") if self.upper_level is not None else None
        if d in (ThresholdDirection.INSIDE_RANGE, ThresholdDirection.OUTSIDE_RANGE):
            if ul is None:
                raise ValueError(f"direction={d.value!r} requires upper_level")
            if ul < lvl:
                raise ValueError(f"upper_level ({ul}) cannot be less than lower level ({lvl})")
        object.__setattr__(self, "upper_level", ul)
        ub = (
            b
            if self.upper_boundary is None
            else (
                self.upper_boundary
                if isinstance(self.upper_boundary, BoundaryTreatment)
                else BoundaryTreatment(str(self.upper_boundary))
            )
        )
        object.__setattr__(self, "upper_boundary", ub)
        m = self.monitoring if isinstance(self.monitoring, MonitoringStyle) else MonitoringStyle(str(self.monitoring))
        object.__setattr__(self, "monitoring", m)


@dataclass(frozen=True, slots=True, kw_only=True)
class CompositeThresholdCondition:
    """Multiple thresholds combined via strict 3-valued Kleene AND/OR semantics (Section 10.4)."""

    conditions: tuple[ThresholdCondition, ...]
    combinator: LogicalCombinator = LogicalCombinator.AND

    def __post_init__(self) -> None:
        conds = tuple(self.conditions)
        if not conds:
            raise ValueError("CompositeThresholdCondition requires at least one ThresholdCondition")
        for c in conds:
            if not isinstance(c, ThresholdCondition):
                raise TypeError("All conditions must be ThresholdCondition instances")
        object.__setattr__(self, "conditions", conds)
        comb = (
            self.combinator
            if isinstance(self.combinator, LogicalCombinator)
            else LogicalCombinator(str(self.combinator))
        )
        object.__setattr__(self, "combinator", comb)


def evaluate_threshold_value(value: Decimal, condition: ThresholdCondition) -> bool:
    """Evaluate a single numeric ``value`` against ``condition`` with exact boundary inclusion/exclusion."""
    if not condition.allow_negative and value < Decimal("0"):
        raise ValueError(f"Negative observation ({value}) disallowed for {condition.observable_key!r}")

    strict_lo = condition.boundary is BoundaryTreatment.STRICT
    strict_hi = (condition.upper_boundary or condition.boundary) is BoundaryTreatment.STRICT

    if condition.direction is ThresholdDirection.ABOVE:
        return value > condition.level if strict_lo else value >= condition.level

    if condition.direction is ThresholdDirection.BELOW:
        return value < condition.level if strict_lo else value <= condition.level

    assert condition.upper_level is not None
    above_lo = value > condition.level if strict_lo else value >= condition.level
    below_hi = value < condition.upper_level if strict_hi else value <= condition.upper_level
    inside = above_lo and below_hi
    if condition.direction is ThresholdDirection.INSIDE_RANGE:
        return inside
    return not inside


def _extract_path_values(raw: Any, key: str) -> tuple[Decimal, ...] | None:
    if raw is None:
        return None
    if hasattr(raw, "points"):
        seq = raw.points
    elif isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        seq = raw
    else:
        return None
    out: list[Decimal] = []
    for idx, item in enumerate(seq):
        if isinstance(item, DimensionalValue):
            out.append(item.value)
        elif hasattr(item, "value") and not isinstance(item, (Decimal, int, str)):
            out.append(_exact_decimal(item.value, f"{key}[{idx}]"))
        else:
            out.append(_exact_decimal(item, f"{key}[{idx}]"))
    return tuple(out)


def _is_window_complete(context: Any, key: str) -> bool:
    """Determine whether a path monitoring window is complete (defaults to True for plain completed paths)."""
    if context is None:
        return False
    if isinstance(context, Mapping):
        flag = context.get(f"{key}__complete")
        if isinstance(flag, bool):
            return flag
        global_flag = context.get("monitoring_complete")
        if isinstance(global_flag, bool):
            return global_flag
        return True
    meta = getattr(context, "metadata", None)
    if isinstance(meta, Mapping):
        flag = meta.get(f"{key}__complete", meta.get("monitoring_complete"))
        if isinstance(flag, bool):
            return flag
    return True


def evaluate_threshold(condition: ThresholdCondition, context: Any) -> ThresholdEvaluation:
    """Evaluate ``condition`` against ``context`` without ever coercing an unconfirmed trigger to false."""
    if condition.monitoring is MonitoringStyle.TERMINAL:
        val, ok = resolve_linear_input(context, condition.observable_key)
        if not ok or val is None:
            return ThresholdEvaluation(
                status=TriggerStatus.UNCONFIRMED,
                unresolved_keys=(condition.observable_key,),
                detail="missing_terminal_observation",
            )
        hit = evaluate_threshold_value(val, condition)
        return ThresholdEvaluation(
            status=TriggerStatus.TRIGGERED if hit else TriggerStatus.NOT_TRIGGERED,
            observed_value=val,
            detail="terminal_evaluated",
        )

    # Discrete or continuous path monitoring: look up sequence
    raw = None
    if isinstance(context, Mapping):
        raw = context.get(condition.observable_key)
    elif context is not None and hasattr(context, "get_observation_value"):
        v, ok, _ = context.get_observation_value(condition.observable_key)
        if ok:
            raw = v

    series = _extract_path_values(raw, condition.observable_key)
    if series is None or not series:
        return ThresholdEvaluation(
            status=TriggerStatus.UNCONFIRMED,
            unresolved_keys=(condition.observable_key,),
            detail="missing_path_observations",
        )

    for v in series:
        if evaluate_threshold_value(v, condition):
            return ThresholdEvaluation(
                status=TriggerStatus.TRIGGERED,
                observed_value=v,
                detail="path_threshold_hit",
            )

    if not _is_window_complete(context, condition.observable_key):
        return ThresholdEvaluation(
            status=TriggerStatus.UNCONFIRMED,
            observed_value=series[-1],
            unresolved_keys=(f"{condition.observable_key}:monitoring_open",),
            detail="monitoring_window_incomplete",
        )
    return ThresholdEvaluation(
        status=TriggerStatus.NOT_TRIGGERED,
        observed_value=series[-1],
        detail="path_completed_without_hit",
    )


def evaluate_composite_threshold(composite: CompositeThresholdCondition, context: Any) -> ThresholdEvaluation:
    """Evaluate multiple thresholds under strict 3-valued Kleene AND/OR logic (Section 10.4)."""
    evals = [evaluate_threshold(c, context) for c in composite.conditions]
    unresolved = tuple(dict.fromkeys(k for e in evals for k in e.unresolved_keys))

    if composite.combinator is LogicalCombinator.AND:
        if any(e.status is TriggerStatus.NOT_TRIGGERED for e in evals):
            return ThresholdEvaluation(status=TriggerStatus.NOT_TRIGGERED, detail="and_short_circuit_false")
        if any(e.status is TriggerStatus.UNCONFIRMED for e in evals):
            return ThresholdEvaluation(
                status=TriggerStatus.UNCONFIRMED,
                unresolved_keys=unresolved,
                detail="and_unconfirmed",
            )
        return ThresholdEvaluation(status=TriggerStatus.TRIGGERED, detail="and_all_triggered")

    # LogicalCombinator.OR
    if any(e.status is TriggerStatus.TRIGGERED for e in evals):
        return ThresholdEvaluation(status=TriggerStatus.TRIGGERED, detail="or_short_circuit_true")
    if any(e.status is TriggerStatus.UNCONFIRMED for e in evals):
        return ThresholdEvaluation(
            status=TriggerStatus.UNCONFIRMED,
            unresolved_keys=unresolved,
            detail="or_unconfirmed",
        )
    return ThresholdEvaluation(status=TriggerStatus.NOT_TRIGGERED, detail="or_none_triggered")

"""Evaluation of contractual lifecycle event conditions."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from ..types import LifecycleCondition

__all__ = (
    "ConditionEvaluationResult",
    "ConditionsSummary",
    "evaluate_condition",
    "evaluate_conditions",
)


@dataclass(frozen=True, slots=True)
class ConditionEvaluationResult:
    """Outcome of evaluating one :class:`LifecycleCondition`."""

    condition_id: str
    required: bool
    satisfied: bool | None
    reason: str = ""

    @property
    def is_blocking(self) -> bool:
        return self.required and self.satisfied is not True


@dataclass(frozen=True, slots=True)
class ConditionsSummary:
    """Aggregate evaluation of a set of contractual conditions."""

    results: tuple[ConditionEvaluationResult, ...]

    @property
    def all_required_satisfied(self) -> bool:
        return not any(r.is_blocking for r in self.results)

    @property
    def blocking_condition_ids(self) -> tuple[str, ...]:
        return tuple(r.condition_id for r in self.results if r.is_blocking)


def evaluate_condition(
    condition: LifecycleCondition,
    *,
    facts: Mapping[str, object] | None = None,
) -> ConditionEvaluationResult:
    """Evaluate ``condition`` using explicit state or externally supplied boolean ``facts``."""
    if not isinstance(condition, LifecycleCondition):
        raise TypeError("condition must be a LifecycleCondition")
    if facts is not None and condition.condition_id in facts:
        raw = facts[condition.condition_id]
        if raw is not None and type(raw) is not bool:
            raise TypeError(f"Fact for condition {condition.condition_id!r} must be bool or None")
        satisfied: bool | None = raw
    else:
        satisfied = condition.satisfied

    if satisfied is True:
        reason = "Condition satisfied"
    elif satisfied is False:
        reason = "Condition failed"
    else:
        reason = "Condition not yet evaluated"
    return ConditionEvaluationResult(
        condition_id=condition.condition_id,
        required=condition.required,
        satisfied=satisfied,
        reason=reason,
    )


def evaluate_conditions(
    conditions: Iterable[LifecycleCondition],
    *,
    facts: Mapping[str, object] | None = None,
) -> ConditionsSummary:
    """Evaluate all ``conditions`` and report blocking required conditions."""
    return ConditionsSummary(
        results=tuple(evaluate_condition(c, facts=facts) for c in conditions)
    )

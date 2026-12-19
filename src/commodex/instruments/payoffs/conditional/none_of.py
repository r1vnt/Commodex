"""N-ary short-circuiting Kleene joint denial ``NoneOfCondition`` (Section 30.1)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .base import ConditionEvaluation, ConditionProtocol, TruthValue

__all__ = ("NoneOfCondition",)


@dataclass(frozen=True, slots=True, kw_only=True)
class NoneOfCondition:
    """Satisfied iff every condition evaluates to ``FALSE``; short-circuits to ``FALSE`` on any ``TRUE``."""

    conditions: tuple[ConditionProtocol, ...]

    def __post_init__(self) -> None:
        cs = tuple(self.conditions)
        if not cs:
            raise ValueError("NoneOfCondition requires at least one condition")
        object.__setattr__(self, "conditions", cs)

    def get_required_keys(self) -> tuple[str, ...]:
        keys: list[str] = []
        for c in self.conditions:
            keys.extend(c.get_required_keys())
        return tuple(dict.fromkeys(keys))

    def evaluate_condition(self, context: Any) -> ConditionEvaluation:
        unresolved: list[str] = []
        saw_unknown = False
        for c in self.conditions:
            ev = c.evaluate_condition(context)
            if ev.is_true:
                return ConditionEvaluation(
                    truth_value=TruthValue.FALSE,
                    detail=f"none_of short-circuit FALSE ({ev.detail})",
                )
            if ev.is_unknown:
                saw_unknown = True
                unresolved.extend(ev.unresolved_keys)
        if saw_unknown:
            return ConditionEvaluation(
                truth_value=TruthValue.UNKNOWN,
                unresolved_keys=tuple(dict.fromkeys(unresolved)),
                detail="none_of=UNKNOWN",
            )
        return ConditionEvaluation(truth_value=TruthValue.TRUE, detail="none_of=TRUE")

"""Supplied swing exercise / nomination schedule extraction (never solving stochastic optimisation) (Section 20.1)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..context import ExerciseDecision
from ..primitives.types import _exact_decimal

__all__ = (
    "SwingExerciseStep",
    "extract_swing_schedule",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SwingExerciseStep:
    """Single externally supplied exercise or nomination quantity ``q_t`` for period ``period_id``."""

    period_id: str
    quantity: Decimal
    is_exercise_action: bool | None = None  # None => infer (q > 0, or q != baseline)
    decision_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "period_id", _text(self.period_id, "period_id"))
        q = _exact_decimal(self.quantity, "quantity")
        if q < Decimal("0"):
            raise ValueError(f"SwingExerciseStep quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        if self.is_exercise_action is not None and not isinstance(self.is_exercise_action, bool):
            raise TypeError("is_exercise_action must be a bool or None")
        if self.decision_id is not None:
            object.__setattr__(self, "decision_id", _text(self.decision_id, "decision_id"))


def extract_swing_schedule(
    context: Any,
    period_ids: Sequence[str],
    *,
    schedule_key: str = "swing_schedule",
) -> Mapping[str, SwingExerciseStep]:
    """Extract supplied exercise quantities per period from ``context`` (mapping or ``PayoffContext``).

    Never fabricates or optimises missing exercise decisions.
    """
    out: dict[str, SwingExerciseStep] = {}
    if context is None:
        return out

    # 1. Explicit schedule mapping or sequence in context
    raw: Any = None
    if isinstance(context, Mapping):
        raw = context.get(schedule_key)
    else:
        params = getattr(context, "contractual_parameters", None)
        if params is not None:
            raw = params.get(schedule_key)
        if raw is None:
            decisions = getattr(context, "exercise_decisions", ())
            if decisions:
                raw = decisions

    if raw is None:
        return out

    if isinstance(raw, Mapping):
        for pid, val in raw.items():
            if isinstance(val, SwingExerciseStep):
                out[pid] = val
            else:
                out[pid] = SwingExerciseStep(period_id=str(pid), quantity=_exact_decimal(val, f"schedule[{pid}]"))
        return out

    if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        for idx, item in enumerate(raw):
            if isinstance(item, SwingExerciseStep):
                out[item.period_id] = item
            elif isinstance(item, ExerciseDecision):
                if idx < len(period_ids):
                    pid = period_ids[idx]
                    q = item.exercise_quantity if (item.exercised and item.exercise_quantity is not None) else Decimal("0")
                    out[pid] = SwingExerciseStep(
                        period_id=pid,
                        quantity=q,
                        is_exercise_action=item.exercised,
                        decision_id=item.decision_id,
                    )
            else:
                if idx < len(period_ids):
                    pid = period_ids[idx]
                    out[pid] = SwingExerciseStep(period_id=pid, quantity=_exact_decimal(item, f"schedule[{idx}]"))
        return out

    raise TypeError(f"Unsupported swing schedule representation: {type(raw).__name__}")

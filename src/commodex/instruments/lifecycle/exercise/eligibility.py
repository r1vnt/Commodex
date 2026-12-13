"""Contractual option exercise eligibility verification (Section 13.2).

Evaluates timing, quantity, partial-exercise, multiple, deadline, and explicit
condition eligibility without performing option valuation or optimal-exercise
modelling.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ..types import LifecycleDeadline, _temporal_point
from .exercise_windows import ExerciseWindowSpec, is_exercise_window_open
from .types import (
    ExerciseMethod,
    ExerciseState,
    ExerciseStyle,
    OptionLifecycleStatus,
)

__all__ = (
    "ExerciseEligibilityResult",
    "check_exercise_eligibility",
    "is_exercise_eligible",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ExerciseEligibilityResult:
    """Structured contractual eligibility determination for an exercise request."""

    eligible: bool
    reasons: tuple[str, ...]
    remaining_quantity: Decimal
    style: ExerciseStyle
    method: ExerciseMethod


def check_exercise_eligibility(
    state: ExerciseState,
    *,
    exercise_at: date | datetime | UTCTimestamp,
    quantity: Decimal | int | None = None,
    window_spec: ExerciseWindowSpec | None = None,
    deadline: LifecycleDeadline | None = None,
    condition_satisfied: bool | None = None,
) -> ExerciseEligibilityResult:
    """Verify whether an option exercise request satisfies contractual rules."""
    if not isinstance(state, ExerciseState):
        raise TypeError("state must be an ExerciseState")
    at = _temporal_point(exercise_at, "exercise_at")
    assert at is not None
    conv = state.style_convention
    reasons: list[str] = []

    if state.status in {
        OptionLifecycleStatus.LAPSED,
        OptionLifecycleStatus.ABANDONED,
        OptionLifecycleStatus.EXERCISED,
        OptionLifecycleStatus.COMPLETED,
    }:
        reasons.append(f"Option is not exercisable in status {state.status.value!r}")

    remaining = state.remaining_quantity
    if remaining <= 0:
        reasons.append("No remaining unexercised option quantity")

    if quantity is not None:
        if isinstance(quantity, bool) or not isinstance(quantity, (Decimal, int)):
            raise TypeError("quantity must be a Decimal or int")
        req = Decimal(quantity) if isinstance(quantity, int) else quantity
        if not req.is_finite() or req <= 0:
            reasons.append("Requested exercise quantity must be positive and finite")
        elif req > remaining:
            reasons.append(
                f"Requested exercise quantity ({req}) exceeds remaining quantity ({remaining})"
            )
        elif req < remaining and not conv.partial_exercise_permitted:
            reasons.append("Partial exercise is not permitted by ExerciseStyleConvention")
        elif conv.minimum_exercise_multiple is not None and (req % conv.minimum_exercise_multiple) != 0:
            reasons.append(
                f"Requested exercise quantity ({req}) is not a multiple of "
                f"minimum_exercise_multiple ({conv.minimum_exercise_multiple})"
            )

    if window_spec is not None:
        if not is_exercise_window_open(window_spec, at):
            reasons.append(f"Exercise window {window_spec.window_id!r} is not open at {at!r}")
    else:
        if not is_exercise_window_open(conv, at):
            reasons.append(
                f"Timestamp/date {at!r} is not eligible under {conv.style.value!r} exercise convention"
            )

    if deadline is not None:
        if type(at) is type(deadline.deadline_at):
            if deadline.is_past(at):
                reasons.append(f"Exercise deadline {deadline.deadline_id!r} has passed")
        else:
            at_day = at if type(at) is date else at.value.date()
            dl_day = (
                deadline.deadline_at
                if type(deadline.deadline_at) is date
                else deadline.deadline_at.value.date()
            )
            if at_day > dl_day:
                reasons.append(f"Exercise deadline {deadline.deadline_id!r} has passed")

    if conv.method is ExerciseMethod.CONDITIONAL and condition_satisfied is not True:
        reasons.append("Conditional exercise requires condition_satisfied=True")

    return ExerciseEligibilityResult(
        eligible=(len(reasons) == 0),
        reasons=tuple(reasons),
        remaining_quantity=remaining,
        style=conv.style,
        method=conv.method,
    )


def is_exercise_eligible(
    state: ExerciseState,
    *,
    exercise_at: date | datetime | UTCTimestamp,
    quantity: Decimal | int | None = None,
    window_spec: ExerciseWindowSpec | None = None,
    deadline: LifecycleDeadline | None = None,
    condition_satisfied: bool | None = None,
) -> bool:
    """Boolean convenience wrapper around :func:`check_exercise_eligibility`."""
    return check_exercise_eligibility(
        state,
        exercise_at=exercise_at,
        quantity=quantity,
        window_spec=window_spec,
        deadline=deadline,
        condition_satisfied=condition_satisfied,
    ).eligible

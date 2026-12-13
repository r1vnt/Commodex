"""Contractual automatic exercise rule evaluation and processing (Sections 13.2 & 13.3).

Applies explicitly defined contractual in-the-money threshold criteria against an
externally supplied settlement reference price. Does NOT perform option pricing
or optimal early-exercise valuation.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ..types import LifecycleDeadline, TemporalPoint
from .eligibility import check_exercise_eligibility
from .exercise_windows import ExerciseWindowSpec
from .lapse import record_lapse
from .outcomes import commit_exercise_execution
from .types import (
    ExerciseActionResult,
    ExerciseId,
    ExerciseMethod,
    ExerciseRecord,
    ExerciseState,
    OptionRight,
)

__all__ = (
    "AutomaticExerciseEvaluation",
    "evaluate_automatic_exercise",
    "process_automatic_exercise",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class AutomaticExerciseEvaluation:
    """Deterministic evaluation of an explicit contractual automatic-exercise rule."""

    should_exercise: bool
    intrinsic_value: Decimal
    threshold: Decimal
    reference_price: Decimal
    strike_price: Decimal
    contrary_instruction_applied: bool
    reason: str


def _intrinsic_value(
    right: OptionRight,
    reference_price: Decimal,
    strike_price: Decimal,
) -> Decimal:
    if right is OptionRight.CALL:
        return max(Decimal("0"), reference_price - strike_price)
    return max(Decimal("0"), strike_price - reference_price)


def evaluate_automatic_exercise(
    state: ExerciseState,
    *,
    reference_price: Decimal | int,
    contrary_abandonment: bool = False,
) -> AutomaticExerciseEvaluation:
    """Evaluate contractual automatic exercise threshold against an externally supplied price."""
    if not isinstance(state, ExerciseState):
        raise TypeError("state must be an ExerciseState")
    if state.option_right is None:
        raise ValueError("ExerciseState.option_right is required for automatic exercise evaluation")
    if state.strike_price is None:
        raise ValueError("ExerciseState.strike_price is required for automatic exercise evaluation")
    if isinstance(reference_price, bool) or not isinstance(reference_price, (Decimal, int)):
        raise TypeError("reference_price must be a Decimal or int")

    ref = Decimal(reference_price) if isinstance(reference_price, int) else reference_price
    if not ref.is_finite():
        raise ValueError("reference_price must be finite")

    intrinsic = _intrinsic_value(state.option_right, ref, state.strike_price)
    threshold = state.style_convention.automatic_exercise_threshold

    if contrary_abandonment:
        if not state.style_convention.allows_abandonment:
            raise ValueError(
                "Contrary abandonment instruction is prohibited by ExerciseStyleConvention.allows_abandonment=False"
            )
        return AutomaticExerciseEvaluation(
            should_exercise=False,
            intrinsic_value=intrinsic,
            threshold=threshold if threshold is not None else Decimal("0"),
            reference_price=ref,
            strike_price=state.strike_price,
            contrary_instruction_applied=True,
            reason="Holder supplied valid contrary abandonment instruction",
        )

    if threshold is None:
        meets_rule = intrinsic > Decimal("0")
        eff_thresh = Decimal("0")
        reason = (
            "Intrinsic value strictly exceeds zero"
            if meets_rule
            else "Option is at or out of the money; automatic exercise threshold not met"
        )
    else:
        meets_rule = intrinsic >= threshold and intrinsic > Decimal("0")
        eff_thresh = threshold
        reason = (
            f"Intrinsic value ({intrinsic}) meets contractual threshold ({threshold})"
            if meets_rule
            else f"Intrinsic value ({intrinsic}) below contractual threshold ({threshold})"
        )

    return AutomaticExerciseEvaluation(
        should_exercise=meets_rule,
        intrinsic_value=intrinsic,
        threshold=eff_thresh,
        reference_price=ref,
        strike_price=state.strike_price,
        contrary_instruction_applied=False,
        reason=reason,
    )


def process_automatic_exercise(
    state: ExerciseState,
    *,
    exercise_id: ExerciseId | str,
    holder_id: str,
    exercise_at: date | datetime | UTCTimestamp,
    reference_price: Decimal | int,
    contrary_abandonment: bool = False,
    window_spec: ExerciseWindowSpec | None = None,
    deadline: LifecycleDeadline | None = None,
    due_at: TemporalPoint | None = None,
    writer_id: str | None = None,
    source_id: str = "automatic_exercise_rule",
    evidence_reference: str | None = None,
) -> ExerciseActionResult:
    """Apply automatic exercise criteria: exercise remaining quantity if met, otherwise lapse."""
    if not isinstance(state, ExerciseState):
        raise TypeError("state must be an ExerciseState")

    elig = check_exercise_eligibility(
        state,
        exercise_at=exercise_at,
        quantity=state.remaining_quantity,
        window_spec=window_spec,
        deadline=deadline,
    )
    if not elig.eligible:
        raise ValueError("; ".join(elig.reasons))

    evaluation = evaluate_automatic_exercise(
        state,
        reference_price=reference_price,
        contrary_abandonment=contrary_abandonment,
    )
    if not evaluation.should_exercise:
        return record_lapse(
            state,
            lapse_id=f"LAPSE:{exercise_id}",
            lapsed_at=exercise_at,
            reason=evaluation.reason,
            is_contrary_abandonment=evaluation.contrary_instruction_applied,
            source_id=source_id,
            evidence_reference=evidence_reference,
        )

    rec = ExerciseRecord(
        exercise_id=ExerciseId(exercise_id),
        instrument_id=state.instrument_id,
        holder_id=holder_id,
        exercised_quantity=state.remaining_quantity,
        quantity_unit=state.quantity_unit,
        exercise_at=exercise_at,  # type: ignore[arg-type]
        style=state.style_convention.style,
        method=ExerciseMethod.AUTOMATIC,
        reference_price=evaluation.reference_price,
        strike_price=evaluation.strike_price,
        intrinsic_value=evaluation.intrinsic_value,
        is_partial=False,
        source_id=source_id,
        evidence_reference=evidence_reference,
        metadata={"automatic_threshold": str(evaluation.threshold)},
    )
    return commit_exercise_execution(state, rec, due_at=due_at, writer_id=writer_id)

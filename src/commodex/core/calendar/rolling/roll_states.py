"""Only explicit external fills establish actual progress or completion."""

from dataclasses import replace
from decimal import Decimal, localcontext
from fractions import Fraction

from ..lifecycle.types import instant
from .enums import RollScheduleStatus
from .exceptions import (
    InfeasibleRollError,
    InvalidRollSpecification,
    RollInformationLeakError,
)
from .types import RollFill


def _fractions(schedule, fills, as_of):
    as_of = instant(as_of)
    known = {s.step_id for s in schedule.steps}
    result = {}
    identifiers = set()
    if (
        as_of < schedule.as_of
        or schedule.recorded_at is not None
        and as_of < schedule.recorded_at
    ):
        raise RollInformationLeakError("Schedule was not available at this decision.")
    for fill in fills:
        if not isinstance(fill, RollFill):
            raise TypeError("Actual progress requires RollFill records.")
        if fill.filled_at > as_of or fill.recorded_at > as_of:
            continue
        if fill.fill_id in identifiers:
            raise InvalidRollSpecification("Duplicate external fill ID.")
        identifiers.add(fill.fill_id)
        if fill.step_id not in known:
            raise InvalidRollSpecification("Fill references an unknown roll step.")
        step = next(s for s in schedule.steps if s.step_id == fill.step_id)
        if not step.eligible_execution_window.contains(fill.filled_at):
            raise InvalidRollSpecification(
                "Reported fill is outside the step execution window."
            )
        # Exact rational accumulation prevents Decimal context rounding from
        # turning an incomplete collection of fills into a completed step.
        result[fill.step_id] = result.get(fill.step_id, Fraction(0)) + Fraction(
            fill.filled_fraction
        )
        if result[fill.step_id] > 1:
            raise InvalidRollSpecification("External fills exceed the planned step.")
    return result


def get_completed_steps(schedule, *, fills=(), as_of):
    fractions = _fractions(schedule, fills, as_of)
    return tuple(
        s
        for s in schedule.steps
        if fractions.get(s.step_id, 0) == 1
        or not any(t.weight for t in s.incremental_transfers)
    )


def get_remaining_steps(schedule, *, fills=(), as_of):
    done = {s.step_id for s in get_completed_steps(schedule, fills=fills, as_of=as_of)}
    return tuple(s for s in schedule.steps if s.step_id not in done)


def get_next_roll_step(schedule, *, fills=(), as_of):
    return next(iter(get_remaining_steps(schedule, fills=fills, as_of=as_of)), None)


def get_roll_progress(schedule, *, fills=(), as_of):
    fractions = _fractions(schedule, fills, as_of)
    amounts = {
        s.step_id: sum(
            (Fraction(t.weight) for t in s.incremental_transfers), Fraction(0)
        )
        for s in schedule.steps
    }
    total = sum(amounts.values(), Fraction(0))
    actual = sum(
        (amounts[key] * fractions.get(key, Fraction(0)) for key in amounts), Fraction(0)
    )
    if total == 0:
        return Decimal(0)
    ratio = actual / total
    with localcontext() as ctx:
        ctx.prec = 80
        value = Decimal(ratio.numerator) / Decimal(ratio.denominator)
        if ratio < 1 and value == 1:
            value = Decimal(1).next_minus()
        return value


def get_roll_state(schedule, *, fills=(), as_of):
    as_of = instant(as_of)
    if (
        as_of < schedule.as_of
        or schedule.recorded_at is not None
        and as_of < schedule.recorded_at
    ):
        raise RollInformationLeakError("Schedule was not available at this decision.")
    if schedule.status in (
        RollScheduleStatus.CANCELLED,
        RollScheduleStatus.PAUSED,
        RollScheduleStatus.INFEASIBLE,
        RollScheduleStatus.SUPERSEDED,
    ):
        return schedule.status
    fills = tuple(fills)
    fractions = _fractions(schedule, fills, as_of)
    required = tuple(
        s for s in schedule.steps if any(t.weight for t in s.incremental_transfers)
    )
    progress = get_roll_progress(schedule, fills=fills, as_of=as_of)
    if required and all(fractions.get(s.step_id, 0) == 1 for s in required):
        return RollScheduleStatus.COMPLETED
    if progress > 0:
        return RollScheduleStatus.IN_PROGRESS
    return schedule.status


def get_remaining_target_exposure(schedule, *, fills=(), as_of):
    fractions = _fractions(schedule, fills, as_of)

    def remaining(transfer, fraction):
        value = Fraction(transfer.weight) * (1 - fraction)
        with localcontext() as ctx:
            ctx.prec = 80
            return Decimal(value.numerator) / Decimal(value.denominator)

    return tuple(
        (
            s.step_id,
            tuple(
                (
                    t.source_contract_id,
                    t.target_contract_id,
                    remaining(t, fractions.get(s.step_id, Fraction(0))),
                )
                for t in s.incremental_transfers
            ),
        )
        for s in schedule.steps
        if fractions.get(s.step_id, 0) < 1
        and any(t.weight for t in s.incremental_transfers)
    )


get_remaining_roll_exposure = get_remaining_target_exposure


def revise_roll_schedule(
    schedule, *, as_of, steps=None, status=RollScheduleStatus.REVISED, reason, fills=()
):
    as_of = instant(as_of)
    if as_of < schedule.as_of:
        raise RollInformationLeakError(
            "Schedule amendment predates the original decision."
        )
    if type(reason) is not str or not reason.strip():
        raise InvalidRollSpecification("Schedule amendments require a reason.")
    steps = schedule.steps if steps is None else tuple(steps)
    old = {s.step_id: s for s in schedule.steps}
    new = {s.step_id: s for s in steps}
    fractions = _fractions(schedule, fills, as_of)
    for key, step in old.items():
        if (
            fractions.get(key, 0) > 0
            or step.eligible_execution_window.intervals[-1].end <= as_of
        ) and new.get(key) != step:
            raise InvalidRollSpecification(
                "Past or partially executed roll instructions cannot be rewritten."
            )
    result = replace(
        schedule,
        steps=steps,
        status=status,
        revision=schedule.revision + 1,
        supersedes=schedule.content_hash,
        as_of=as_of,
        recorded_at=as_of,
        trace=schedule.trace + (("amendment", as_of, reason),),
        start_timestamp=steps[0].eligible_execution_window.intervals[0].start
        if steps
        else as_of,
        end_timestamp=steps[-1].eligible_execution_window.intervals[-1].end
        if steps
        else as_of,
        terminal_weights=steps[-1].target_weights
        if steps
        else schedule.initial_weights,
    )
    from .validation import validate_roll_schedule

    validate_roll_schedule(result)
    return result


def pause_roll(schedule, *, as_of, reason):
    return revise_roll_schedule(schedule, as_of=as_of, status="paused", reason=reason)


def resume_roll(schedule, *, as_of, reason, fills=()):
    as_of = instant(as_of)
    fills = tuple(fills)
    fractions = _fractions(schedule, fills, as_of)
    if schedule.hard_deadline is not None and as_of >= schedule.hard_deadline:
        raise InfeasibleRollError("Cannot resume beyond the hard completion deadline.")
    required = tuple(
        s
        for s in schedule.steps
        if any(t.weight for t in s.incremental_transfers)
        and fractions.get(s.step_id, 0) < 1
    )
    if not required:
        raise InfeasibleRollError("No outstanding transfer instructions remain.")
    if any(
        step.eligible_execution_window.intervals[-1].end <= as_of for step in required
    ):
        raise InfeasibleRollError(
            "Expired unfilled instructions require an explicit reconciled schedule revision."
        )
    return revise_roll_schedule(
        schedule, as_of=as_of, status="planned", reason=reason, fills=fills
    )


def cancel_roll_schedule(schedule, *, as_of, reason):
    return revise_roll_schedule(
        schedule, as_of=as_of, status="cancelled", reason=reason
    )


def reconstruct_roll_state(schedule, as_of, *, fills=()):
    return get_roll_state(schedule, fills=fills, as_of=as_of)

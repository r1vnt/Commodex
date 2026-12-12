"""Schedule validation checks instructions, conservation, chronology and hard limits."""

from decimal import Decimal, localcontext

from .constraints import evaluate_step_constraints, validate_constraint_results
from .enums import RollScheduleStatus
from .exceptions import InfeasibleRollError, InvalidRollSpecification
from .multi_contract import validate_exposure_conservation, validate_transfer_matrix
from .roll_weights import validate_weights
from .types import roll_hash


def validate_roll_schedule(schedule, *, tolerance=Decimal("1e-28")):
    if roll_hash(schedule) != schedule.content_hash:
        raise InvalidRollSpecification("Roll schedule integrity failure.")
    if schedule.recorded_at is not None and schedule.recorded_at < schedule.as_of:
        raise InvalidRollSpecification(
            "Schedule recording precedes its information cutoff."
        )
    ids = [step.step_id for step in schedule.steps]
    if len(set(ids)) != len(ids):
        raise InvalidRollSpecification("Duplicate roll step identifier.")
    previous = schedule.initial_weights
    previous_end = None
    specification = schedule.strategy_spec
    if specification is not None:
        for vector in (schedule.initial_weights, schedule.terminal_weights):
            validate_weights(
                vector,
                total=specification.allocation_total,
                allow_negative=specification.weight_profile.allow_negative_weights,
                tolerance=tolerance,
            )
        required = {
            c.constraint_id
            for c in specification.constraints
            if c.severity.value == "hard"
            and c.kind not in ("event_deadline", "broker_deadline")
        }
    for index, step in enumerate(schedule.steps, 1):
        if step.step_index != index or step.previous_weights != previous:
            raise InvalidRollSpecification(
                "Roll step allocations do not form a contiguous history."
            )
        if step.decision_timestamp > schedule.as_of:
            raise InvalidRollSpecification("Roll step uses a future decision.")
        intervals = step.eligible_execution_window.intervals
        if not intervals:
            raise InfeasibleRollError("Roll step has no eligible execution window.")
        for interval in intervals:
            if (
                interval.start < step.decision_timestamp
                or previous_end is not None
                and interval.start < previous_end
            ):
                raise InvalidRollSpecification(
                    "Execution window precedes its decision or overlaps a previous roll step."
                )
            if (
                schedule.hard_deadline is not None
                and interval.end > schedule.hard_deadline
            ):
                raise InfeasibleRollError("Roll exceeds a hard contractual deadline.")
            previous_end = interval.end
        validate_transfer_matrix(
            previous,
            step.target_weights,
            step.incremental_transfers,
            tolerance=tolerance,
        )
        validate_exposure_conservation(
            previous, step.target_weights, tolerance=tolerance
        )
        validate_constraint_results(step.constraint_results)
        if specification is not None:
            validate_weights(
                step.target_weights,
                total=specification.allocation_total,
                allow_negative=specification.weight_profile.allow_negative_weights,
                tolerance=tolerance,
            )
            results = {r.constraint_id: r for r in step.constraint_results}
            if (
                len(results) != len(step.constraint_results)
                or not required <= results.keys()
            ):
                raise InfeasibleRollError(
                    "Roll step omits an original hard constraint or duplicates a constraint result."
                )
            recomputed = evaluate_step_constraints(
                specification.constraints,
                transfers=step.incremental_transfers,
                intervals=step.eligible_execution_window,
                metrics={key: r.measured_value for key, r in results.items()},
            )
            validate_constraint_results(recomputed)
            if (
                specification.maximum_gross_weight is not None
                and sum((abs(w.weight) for w in step.target_weights), Decimal(0))
                > specification.maximum_gross_weight
            ):
                raise InfeasibleRollError(
                    "Roll step exceeds its declared maximum gross allocation."
                )
        previous = step.target_weights
    if schedule.steps:
        with localcontext() as ctx:
            ctx.prec = 80
            left = {w.contract_id: w.weight for w in previous}
            right = {w.contract_id: w.weight for w in schedule.terminal_weights}
            if any(
                abs(left.get(k, Decimal(0)) - right.get(k, Decimal(0))) > tolerance
                for k in left.keys() | right.keys()
            ):
                raise InvalidRollSpecification(
                    "Final step differs from declared terminal allocation."
                )
        if (
            schedule.start_timestamp
            != schedule.steps[0].eligible_execution_window.intervals[0].start
            or schedule.end_timestamp
            != schedule.steps[-1].eligible_execution_window.intervals[-1].end
        ):
            raise InvalidRollSpecification(
                "Schedule boundaries differ from step execution windows."
            )
    if schedule.status == RollScheduleStatus.COMPLETED:
        raise InvalidRollSpecification(
            "Execution completion belongs in fill-derived state, not a calendar schedule."
        )
    return True


def explain_roll_schedule(schedule):
    return {
        "schedule_id": schedule.schedule_id,
        "strategy": (schedule.strategy_id, schedule.strategy_version),
        "as_of": schedule.as_of,
        "status": schedule.status,
        "hard_deadline": schedule.hard_deadline,
        "trace": schedule.trace,
        "warnings": schedule.warnings,
        "content_hash": schedule.content_hash,
        "steps": tuple(
            {
                "step_id": s.step_id,
                "previous": s.previous_weights,
                "target": s.target_weights,
                "transfers": s.incremental_transfers,
                "constraints": s.constraint_results,
                "observations": s.observation_ids,
            }
            for s in schedule.steps
        ),
    }

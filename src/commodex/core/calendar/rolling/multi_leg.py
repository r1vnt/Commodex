"""Multi-leg feasibility uses supplied ratios, without calculating financial hedges."""

from dataclasses import dataclass, replace
from decimal import Decimal

from ..lifecycle.types import instant
from .enums import MultiLegRollPolicy, RollScheduleStatus
from .exceptions import InfeasibleRollError, InvalidRollSpecification
from .types import number


@dataclass(frozen=True, slots=True)
class MultiLegRollPlan:
    policy: MultiLegRollPolicy
    schedules: tuple[object, ...]
    hedge_ratios: tuple[tuple[str, Decimal], ...]
    as_of: object
    warnings: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "policy", MultiLegRollPolicy.from_wire(self.policy))
        object.__setattr__(self, "schedules", tuple(self.schedules))
        object.__setattr__(self, "hedge_ratios", tuple(self.hedge_ratios))
        object.__setattr__(self, "warnings", tuple(self.warnings))
        object.__setattr__(self, "as_of", instant(self.as_of))


def generate_multi_leg_roll(
    legs, *, policy="all_or_none", as_of, hedge_ratios=None, exposure_measure=None
):
    from .roll_generation import generate_roll_schedule
    from .validation import validate_roll_schedule

    policy = MultiLegRollPolicy.from_wire(policy)
    as_of = instant(as_of)
    if not legs:
        raise InvalidRollSpecification("Multi-leg roll requires explicit legs.")
    schedules = tuple(
        generate_roll_schedule(as_of=as_of, **request)
        for key, request in sorted(legs.items())
    )
    infeasible = any(
        s.status
        in (
            RollScheduleStatus.INFEASIBLE,
            RollScheduleStatus.INELIGIBLE,
            RollScheduleStatus.DEFERRED,
        )
        or not s.steps
        for s in schedules
    )
    if (
        policy
        in (
            MultiLegRollPolicy.ALL_OR_NONE,
            MultiLegRollPolicy.SYNCHRONISED,
            MultiLegRollPolicy.PRESERVE_HEDGE_RATIO,
            MultiLegRollPolicy.PRESERVE_NET_EXPOSURE,
        )
        and infeasible
    ):
        raise InfeasibleRollError(
            "A required multi-leg plan is infeasible or untriggered."
        )
    if policy == MultiLegRollPolicy.CUSTOM:
        raise InvalidRollSpecification(
            "Custom multi-leg policies require an externally produced, validated plan."
        )
    if policy in (
        MultiLegRollPolicy.SYNCHRONISED,
        MultiLegRollPolicy.PRESERVE_HEDGE_RATIO,
        MultiLegRollPolicy.PRESERVE_NET_EXPOSURE,
    ):
        counts = {len(s.steps) for s in schedules}
        if len(counts) != 1:
            raise InfeasibleRollError(
                "Synchronous legs require matching transfer counts."
            )
        revised = [[] for s in schedules]
        for index in range(len(schedules[0].steps)):
            common = schedules[0].steps[index].eligible_execution_window
            for schedule in schedules[1:]:
                common = common.intersection(
                    schedule.steps[index].eligible_execution_window
                )
            if common.is_empty():
                raise InfeasibleRollError(
                    "Multi-leg sessions have no absolute overlap."
                )
            from .constraints import (
                evaluate_step_constraints,
                validate_constraint_results,
            )
            from .roll_windows import RollWindow

            for k, (key, schedule) in enumerate(zip(sorted(legs), schedules)):
                step = schedule.steps[index]
                request = legs[key]
                strategy = request["strategy"]
                metrics = request.get("constraint_metrics")
                if callable(metrics):
                    metrics = metrics(
                        index + 1,
                        RollWindow(step.trade_date, common),
                        step.target_weights,
                    )
                results = evaluate_step_constraints(
                    strategy.constraints,
                    transfers=step.incremental_transfers,
                    intervals=common,
                    metrics=metrics,
                )
                validate_constraint_results(results)
                revised[k].append(
                    replace(
                        step,
                        eligible_execution_window=common,
                        constraint_results=results,
                    )
                )
        schedules = tuple(
            replace(
                schedule,
                steps=tuple(steps),
                start_timestamp=steps[0].eligible_execution_window.intervals[0].start,
                end_timestamp=steps[-1].eligible_execution_window.intervals[-1].end,
                trace=schedule.trace + (("joint_session_intersection", policy.value),),
            )
            for schedule, steps in zip(schedules, revised)
        )
    ratios = tuple(
        sorted((key, number(value)) for key, value in (hedge_ratios or {}).items())
    )
    if policy == MultiLegRollPolicy.PRESERVE_HEDGE_RATIO:
        if set(hedge_ratios or {}) != set(legs) or any(
            value == 0 for _, value in ratios
        ):
            raise InvalidRollSpecification(
                "Supply nonzero externally determined ratios for every leg."
            )
        for index in range(len(schedules[0].steps)):
            progress = []
            for schedule in schedules:
                full = sum(
                    (
                        sum((t.weight for t in s.incremental_transfers), Decimal(0))
                        for s in schedule.steps
                    ),
                    Decimal(0),
                )
                done = sum(
                    (
                        sum((t.weight for t in s.incremental_transfers), Decimal(0))
                        for s in schedule.steps[: index + 1]
                    ),
                    Decimal(0),
                )
                if full == 0:
                    raise InfeasibleRollError(
                        "Hedge preservation requires nonzero transfers in every leg."
                    )
                progress.append(done / full)
            if len(set(progress)) != 1:
                raise InfeasibleRollError(
                    "Leg progress would change the externally supplied hedge ratio."
                )
    if policy == MultiLegRollPolicy.PRESERVE_NET_EXPOSURE:
        if not callable(exposure_measure):
            raise InvalidRollSpecification(
                "Net exposure preservation requires an external dimensional exposure measure."
            )
        baseline = number(
            exposure_measure(
                tuple(
                    (key, s.initial_weights) for key, s in zip(sorted(legs), schedules)
                ),
                as_of,
            )
        )
        for index in range(len(schedules[0].steps)):
            net = number(
                exposure_measure(
                    tuple(
                        (key, s.steps[index].target_weights)
                        for key, s in zip(sorted(legs), schedules)
                    ),
                    as_of,
                )
            )
            if net != baseline:
                raise InfeasibleRollError(
                    "Supplied net exposure measure is not conserved."
                )
    for schedule in schedules:
        validate_roll_schedule(schedule)
    return MultiLegRollPlan(
        policy,
        schedules,
        ratios,
        as_of,
        ("Plans do not assert atomic execution or successful hedge fills.",),
    )

"""Hard failures and unresolved hard constraints make the plan infeasible."""

from datetime import timedelta
from decimal import Decimal

from .enums import RollConstraintSeverity
from .exceptions import InfeasibleRollError
from .types import ConstraintResult, number


def evaluate_step_constraints(constraints, *, transfers, intervals, metrics=None):
    metrics = metrics or {}
    result = []
    for constraint in constraints:
        if constraint.kind in ("event_deadline", "broker_deadline"):
            continue
        value = metrics.get(constraint.constraint_id)
        threshold = constraint.threshold
        if constraint.kind == "maximum_transfer":
            value = sum((t.weight for t in transfers), Decimal(0))
        elif constraint.kind == "minimum_session_duration":
            delta = sum((i.end - i.start for i in intervals.intervals), timedelta())
            value = Decimal(
                (delta.days * 86400 + delta.seconds) * 1000000 + delta.microseconds
            ) / Decimal(1000000)
        elif constraint.kind == "common_trading":
            value = not intervals.is_empty()
            threshold = True
        if value is None or threshold is None:
            passed = None
        elif constraint.kind in (
            "maximum_maturity",
            "maximum_transfer",
            "maximum_participation",
            "position_limit",
        ):
            passed = number(value) <= number(threshold)
        elif constraint.kind in ("seasonal_compatibility", "common_trading"):
            passed = value is True
        else:
            passed = number(value) >= number(threshold)
        result.append(
            ConstraintResult(
                constraint.constraint_id,
                constraint.severity,
                passed,
                "satisfied"
                if passed
                else "unresolved"
                if passed is None
                else "violated",
                value,
                threshold,
            )
        )
    return tuple(result)


def validate_constraint_results(results):
    failed = tuple(
        r.constraint_id
        for r in results
        if r.severity == RollConstraintSeverity.HARD and r.satisfied is not True
    )
    if failed:
        raise InfeasibleRollError(
            "Hard roll constraints failed or unresolved: " + ", ".join(failed)
        )
    return True

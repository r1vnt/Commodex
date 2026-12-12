"""Published amendments revise future intentions while preserving the original plan."""

from dataclasses import dataclass, replace
from decimal import Decimal, localcontext

from ..lifecycle.types import instant
from .constraints import evaluate_step_constraints, validate_constraint_results
from .exceptions import (
    InfeasibleRollError,
    InvalidRollSpecification,
    RollInformationLeakError,
)
from .multi_contract import calculate_transfer_matrix
from .roll_states import _fractions, revise_roll_schedule
from .roll_weights import generate_roll_weights
from .roll_windows import validate_roll_window
from .types import (
    ContractWeight,
    RollStep,
    WeightProfileSpec,
    freeze_provenance,
    identifier,
)


@dataclass(frozen=True, slots=True)
class RollOverride:
    override_id: str
    original_schedule_hash: str
    reason: str
    published_at: object
    recorded_at: object
    effective_at: object
    provenance: tuple[object, ...] = ()

    def __post_init__(self):
        for name in ("override_id", "reason"):
            identifier(getattr(self, name))
        digest = self.original_schedule_hash
        if (
            type(digest) is not str
            or len(digest) != 64
            or any(c not in "0123456789abcdef" for c in digest)
        ):
            raise InvalidRollSpecification(
                "Roll override must bind the original schedule content hash."
            )
        for name in ("published_at", "recorded_at", "effective_at"):
            object.__setattr__(self, name, instant(getattr(self, name)))
        object.__setattr__(self, "provenance", freeze_provenance(self.provenance))


def apply_roll_override(
    schedule, override, *, as_of, steps=None, fills=(), status="revised"
):
    if not isinstance(override, RollOverride):
        raise TypeError("Expected a RollOverride record.")
    as_of = instant(as_of)
    if override.original_schedule_hash != schedule.content_hash:
        raise InvalidRollSpecification(
            "Override targets a different schedule revision."
        )
    if max(override.published_at, override.recorded_at, override.effective_at) > as_of:
        raise RollInformationLeakError(
            "Roll amendment is not available and effective at this decision."
        )
    result = revise_roll_schedule(
        schedule,
        as_of=as_of,
        steps=steps,
        status=status,
        reason=override.reason,
        fills=fills,
    )
    return replace(
        result,
        provenance=result.provenance + override.provenance,
        trace=result.trace
        + (
            (
                "override",
                override.override_id,
                override.published_at,
                override.recorded_at,
                override.effective_at,
            ),
        ),
    )


def revise_interrupted_roll(
    schedule,
    windows,
    *,
    as_of,
    override,
    fills=(),
    policy="redistribute",
    weight_profile=None,
    constraints=None,
    constraint_metrics=None,
    calendar_versions=(),
):
    """Redistribute remaining exposure after a fully confirmed executed prefix.

    Partially executed steps require external reconciliation rather than an
    assumed calendar allocation. Unfilled historical instructions are retained in
    the original revision and cannot be silently marked as executed here.
    """
    as_of = instant(as_of)
    windows = tuple(windows)
    fills = tuple(fills)
    original_constraints = (
        () if schedule.strategy_spec is None else schedule.strategy_spec.constraints
    )
    if constraints is None:
        constraints = original_constraints
    else:
        supplied = {c.constraint_id: c for c in constraints}
        for constraint in original_constraints:
            if constraint.severity.value == "hard":
                if (
                    constraint.constraint_id in supplied
                    and supplied[constraint.constraint_id] != constraint
                ):
                    raise InfeasibleRollError(
                        "An interruption cannot relax or redefine an original hard constraint."
                    )
                supplied[constraint.constraint_id] = constraint
        constraints = tuple(supplied[key] for key in sorted(supplied))
    if policy not in (
        "redistribute",
        "complete_final",
        "extend",
        "compress",
        "defer",
        "reject",
    ):
        raise InvalidRollSpecification("Unknown interrupted-roll policy.")
    if policy == "reject":
        raise InfeasibleRollError(
            "Interrupted schedule rejected under its explicit policy."
        )
    if policy == "defer":
        return apply_roll_override(
            schedule, override, as_of=as_of, fills=fills, status="deferred"
        )
    if not windows:
        raise InfeasibleRollError("No permitted future roll windows remain.")
    validate_roll_window(windows, as_of=as_of, hard_deadline=schedule.hard_deadline)
    fractions = _fractions(schedule, fills, as_of)
    prefix = []
    remaining_seen = False
    for step in schedule.steps:
        fraction = fractions.get(step.step_id, Decimal(0))
        no_transfer = not any(t.weight for t in step.incremental_transfers)
        confirmed = (
            fraction == 1
            or no_transfer
            and step.eligible_execution_window.intervals[-1].end <= as_of
        )
        if confirmed:
            if remaining_seen:
                raise InvalidRollSpecification(
                    "Executed steps are not a contiguous prefix; reconcile actual allocations externally."
                )
            prefix.append(step)
        else:
            remaining_seen = True
            if fraction or step.eligible_execution_window.intervals[-1].end <= as_of:
                raise InvalidRollSpecification(
                    "Partial or unconfirmed historical transfers require an external allocation reconciliation."
                )
    if not remaining_seen:
        raise InvalidRollSpecification("No outstanding transfer instructions remain.")
    if (
        prefix
        and windows[0].intervals.intervals[0].start
        < prefix[-1].eligible_execution_window.intervals[-1].end
    ):
        raise InfeasibleRollError(
            "Revised execution windows overlap a preserved instruction."
        )
    current = prefix[-1].target_weights if prefix else schedule.initial_weights
    if policy == "complete_final":
        windows = windows[-1:]
    if weight_profile is None and schedule.strategy_spec is not None:
        weight_profile = schedule.strategy_spec.weight_profile
    profile = (
        WeightProfileSpec(transfer_steps=len(windows))
        if weight_profile is None
        else replace(weight_profile, transfer_steps=len(windows))
    )
    if profile.initial_weight != 0 or profile.terminal_weight != 1:
        raise InvalidRollSpecification("Residual roll profile must span zero to one.")
    cumulative = generate_roll_weights(profile)
    left = {w.contract_id: w.weight for w in current}
    right = {w.contract_id: w.weight for w in schedule.terminal_weights}
    previous = current
    steps = list(prefix)
    with localcontext() as ctx:
        ctx.prec = profile.precision
        for window, progress in zip(windows, cumulative[1:]):
            target = tuple(
                ContractWeight(
                    key,
                    left.get(key, Decimal(0)) * (1 - progress)
                    + right.get(key, Decimal(0)) * progress,
                )
                for key in sorted(left.keys() | right.keys())
            )
            transfers = calculate_transfer_matrix(
                previous,
                target,
                tolerance=profile.tolerance,
                precision=profile.precision,
            )
            index = len(steps) + 1
            metrics = (
                constraint_metrics(index, window, target)
                if callable(constraint_metrics)
                else constraint_metrics
            )
            results = evaluate_step_constraints(
                constraints,
                transfers=transfers,
                intervals=window.intervals,
                metrics=metrics,
            )
            validate_constraint_results(results)
            steps.append(
                RollStep(
                    f"{schedule.schedule_id}:r{schedule.revision + 1}:{index}",
                    index,
                    window.trade_date,
                    as_of,
                    window.intervals,
                    previous,
                    target,
                    transfers,
                    constraint_results=results,
                )
            )
            previous = target
    result = apply_roll_override(
        schedule, override, as_of=as_of, steps=tuple(steps), fills=fills
    )
    return replace(
        result,
        calendar_versions=tuple(
            dict.fromkeys(result.calendar_versions + tuple(calendar_versions))
        ),
        trace=result.trace
        + (
            ("interruption_policy", policy, "confirmed_prefix", len(prefix)),
            ("revised_constraints", tuple(constraints)),
        ),
        warnings=result.warnings
        + (
            "Remaining transfers were revised from explicitly confirmed exposure; actual completion still requires fills.",
        ),
    )

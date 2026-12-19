"""Sequential state-propagating swing decision and schedule evaluator (Section 20.1)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import resolve_linear_input
from ..primitives.types import _exact_decimal
from .carry_forward import SwingCarryForwardRule, apply_swing_carry_forward
from .daily_constraints import DailySwingConstraint, check_daily_constraint
from .deficiency import SwingDeficiencyOutcome, SwingDeficiencyRule, evaluate_swing_deficiency
from .execution_state import SwingExecutionState
from .exercise_quantity import SwingExerciseStep
from .global_constraints import GlobalSwingConstraint, check_global_constraints
from .make_up import SwingMakeUpRule, apply_swing_make_up
from .penalties import SwingPenaltyRule, evaluate_swing_penalties

__all__ = (
    "SwingPeriodSpec",
    "SwingPeriodOutcome",
    "SwingScheduleEvaluation",
    "evaluate_swing_decision_step",
    "evaluate_swing_schedule",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SwingPeriodSpec:
    """Single contractual settlement/exercise period ``t`` inside a swing schedule."""

    period_id: str
    price_key: str
    strike: Decimal | None = None
    strike_key: str | None = None
    daily_constraint: DailySwingConstraint | None = None
    settlement_group: str | None = None  # Optional multi-settlement-period grouping (e.g. month)

    def __post_init__(self) -> None:
        object.__setattr__(self, "period_id", _text(self.period_id, "period_id"))
        object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        if self.strike is not None:
            object.__setattr__(self, "strike", _exact_decimal(self.strike, "strike"))
        if self.strike_key is not None:
            object.__setattr__(self, "strike_key", _text(self.strike_key, "strike_key"))
        if self.daily_constraint is not None and not isinstance(self.daily_constraint, DailySwingConstraint):
            raise TypeError("daily_constraint must be a DailySwingConstraint or None")
        if self.settlement_group is not None:
            object.__setattr__(self, "settlement_group", _text(self.settlement_group, "settlement_group"))


@dataclass(frozen=True, slots=True, kw_only=True)
class SwingPeriodOutcome:
    """Evaluated outcome for one swing period ``t`` including updated immutable state."""

    period_id: str
    settlement_group: str | None
    quantity: Decimal
    price: Decimal
    strike: Decimal
    period_payoff: Decimal
    penalty: Decimal
    is_feasible: bool
    violations: tuple[str, ...]
    state_after: SwingExecutionState


@dataclass(frozen=True, slots=True, kw_only=True)
class SwingScheduleEvaluation:
    """Complete sequential evaluation of a supplied swing schedule ``{q_t}``."""

    is_complete: bool
    is_partial: bool
    is_feasible: bool
    total_payoff: Decimal | None  # Sum of q_t * (S_t - K_t) + make-up credits
    total_penalties: Decimal
    net_payoff: Decimal | None  # total_payoff - total_penalties - deficiency_payment
    total_quantity: Decimal
    period_outcomes: tuple[SwingPeriodOutcome, ...]
    final_state: SwingExecutionState
    deficiency_outcome: SwingDeficiencyOutcome | None = None
    violations: tuple[str, ...] = ()
    unresolved: tuple[str, ...] = ()


def evaluate_swing_decision_step(
    *,
    period: SwingPeriodSpec,
    step: SwingExerciseStep,
    state: SwingExecutionState,
    default_daily_constraint: DailySwingConstraint,
    default_strike: Decimal | None,
    default_strike_key: str | None,
    payoff_sign: Decimal,  # +1 for upward/standard (S - K), -1 for downward turn-down (K - S)
    baseline_reference: bool,  # If True, payoff applies to (q_t - baseline) rather than q_t
    penalty_rule: SwingPenaltyRule | None,
    context: Any,
) -> tuple[SwingPeriodOutcome | None, tuple[str, ...]]:
    """Evaluate a single period decision ``q_t`` and advance immutable :class:`SwingExecutionState`."""
    s_t, ok_s = resolve_linear_input(context, period.price_key)
    k_static = period.strike if period.strike is not None else default_strike
    k_key = period.strike_key if period.strike_key is not None else default_strike_key
    k_t, ok_k = resolve_linear_input(context, k_key, static_value=k_static, is_parameter=True)

    missing: list[str] = []
    if not ok_s or s_t is None:
        missing.append(period.price_key)
    if not ok_k or k_t is None:
        missing.append(k_key or f"{period.period_id}:strike")
    if missing or s_t is None or k_t is None:
        return None, tuple(missing)

    dc = period.daily_constraint if period.daily_constraint is not None else default_daily_constraint
    dchk = check_daily_constraint(step.quantity, dc, last_quantity=state.last_quantity)

    # Determine whether this step counts as an exercise action
    if step.is_exercise_action is not None:
        counted = step.is_exercise_action
    elif dc.baseline_quantity is not None:
        counted = step.quantity != dc.baseline_quantity
    else:
        counted = step.quantity > Decimal("0")

    pen_out = evaluate_swing_penalties(
        under_take_qty=dchk.under_min_magnitude,
        over_take_qty=dchk.over_max_magnitude,
        ramp_breach_qty=dchk.ramp_violation_magnitude,
        rule=penalty_rule,
        context=context,
    )
    if not pen_out.is_complete:
        return None, pen_out.unresolved

    if baseline_reference and dc.baseline_quantity is not None:
        eff_q = abs(step.quantity - dc.baseline_quantity)
    else:
        eff_q = step.quantity

    period_payoff = eff_q * payoff_sign * (s_t - k_t)
    next_state = state.advance(quantity=step.quantity, counted_as_exercise=counted)
    return (
        SwingPeriodOutcome(
            period_id=period.period_id,
            settlement_group=period.settlement_group,
            quantity=step.quantity,
            price=s_t,
            strike=k_t,
            period_payoff=period_payoff,
            penalty=pen_out.total_penalty,
            is_feasible=dchk.is_feasible,
            violations=dchk.violations,
            state_after=next_state,
        ),
        (),
    )


def evaluate_swing_schedule(
    *,
    periods: Sequence[SwingPeriodSpec],
    schedule: Mapping[str, SwingExerciseStep],
    initial_state: SwingExecutionState,
    default_daily_constraint: DailySwingConstraint,
    global_constraint: GlobalSwingConstraint,
    default_strike: Decimal | None = None,
    default_strike_key: str | None = None,
    payoff_sign: Decimal = Decimal("1"),
    baseline_reference: bool = False,
    make_up_rule: SwingMakeUpRule | None = None,
    carry_forward_rule: SwingCarryForwardRule | None = None,
    deficiency_rule: SwingDeficiencyRule | None = None,
    penalty_rule: SwingPenaltyRule | None = None,
    context: Any = None,
) -> SwingScheduleEvaluation:
    """Sequentially evaluate a supplied swing schedule while propagating immutable contractual state."""
    state = initial_state
    outcomes: list[SwingPeriodOutcome] = []
    violations: list[str] = []
    unresolved: list[str] = []
    total_payoff = Decimal("0")
    total_penalties = Decimal("0")

    for period in periods:
        step = schedule.get(period.period_id)
        if step is None:
            unresolved.append(f"swing_schedule[{period.period_id}]")
            continue

        out, miss = evaluate_swing_decision_step(
            period=period,
            step=step,
            state=state,
            default_daily_constraint=default_daily_constraint,
            default_strike=default_strike,
            default_strike_key=default_strike_key,
            payoff_sign=payoff_sign,
            baseline_reference=baseline_reference,
            penalty_rule=penalty_rule,
            context=context,
        )
        if miss or out is None:
            unresolved.extend(miss)
            continue

        state = out.state_after
        outcomes.append(out)
        total_payoff += out.period_payoff
        total_penalties += out.penalty
        if not out.is_feasible:
            violations.extend(f"{period.period_id}:{v}" for v in out.violations)

        # Intermediate global ceiling check (max_cumulative / max_exercises)
        g_mid = check_global_constraints(state, global_constraint, is_final_step=False)
        if not g_mid.is_feasible:
            violations.extend(f"{period.period_id}:{v}" for v in g_mid.violations)

    if unresolved:
        return SwingScheduleEvaluation(
            is_complete=False,
            is_partial=(len(outcomes) > 0),
            is_feasible=(len(violations) == 0),
            total_payoff=None,
            total_penalties=total_penalties,
            net_payoff=None,
            total_quantity=state.cumulative_quantity,
            period_outcomes=tuple(outcomes),
            final_state=state,
            violations=tuple(dict.fromkeys(violations)),
            unresolved=tuple(dict.fromkeys(unresolved)),
        )

    # Carry-forward application against global minimum
    cf_used = Decimal("0")
    new_cf_bal = state.carry_forward_balance
    if carry_forward_rule is not None:
        cf_app = apply_swing_carry_forward(
            state.cumulative_quantity,
            global_constraint.min_cumulative,
            state.carry_forward_balance,
            carry_forward_rule,
        )
        cf_used = cf_app.carry_forward_used
        new_cf_bal = cf_app.new_carry_forward_balance

    # Make-up application on volumes above global minimum
    new_mu_bal = state.make_up_balance
    if make_up_rule is not None and outcomes:
        ref_strike = outcomes[-1].strike
        mu_app = apply_swing_make_up(
            state.cumulative_quantity,
            global_constraint.min_cumulative,
            state.make_up_balance,
            ref_strike,
            make_up_rule,
        )
        total_payoff += mu_app.make_up_credit_value
        new_mu_bal = mu_app.new_make_up_balance

    # Final global constraint check (incorporating carry-forward offset for min_cumulative)
    effective_final_state = SwingExecutionState(
        state_id=state.state_id,
        as_of=state.as_of,
        step_index=state.step_index,
        cumulative_quantity=state.cumulative_quantity + cf_used,
        exercise_count=state.exercise_count,
        last_quantity=state.last_quantity,
        make_up_balance=new_mu_bal,
        carry_forward_balance=new_cf_bal,
        exercised_quantities=state.exercised_quantities,
    )
    g_final = check_global_constraints(effective_final_state, global_constraint, is_final_step=True)
    if not g_final.is_feasible:
        violations.extend(g_final.violations)

    # Global deficiency evaluation & separate payment methodology
    def_out: SwingDeficiencyOutcome | None = None
    def_pay = Decimal("0")
    if deficiency_rule is not None:
        def_out = evaluate_swing_deficiency(
            state.cumulative_quantity,
            global_constraint.min_cumulative,
            deficiency_rule,
            context,
            carry_forward_offset=cf_used,
        )
        if def_out.unresolved:
            return SwingScheduleEvaluation(
                is_complete=False,
                is_partial=True,
                is_feasible=(len(violations) == 0),
                total_payoff=None,
                total_penalties=total_penalties,
                net_payoff=None,
                total_quantity=state.cumulative_quantity,
                period_outcomes=tuple(outcomes),
                final_state=state,
                deficiency_outcome=def_out,
                violations=tuple(dict.fromkeys(violations)),
                unresolved=def_out.unresolved,
            )
        def_pay = def_out.payment_amount
        new_mu_bal = new_mu_bal + def_out.make_up_granted

    # Global over-take / under-take penalties if configured
    g_pen = evaluate_swing_penalties(
        under_take_qty=g_final.deficiency_quantity if deficiency_rule is None else Decimal("0"),
        over_take_qty=g_final.excess_quantity,
        rule=penalty_rule,
        context=context,
    )
    if not g_pen.is_complete:
        return SwingScheduleEvaluation(
            is_complete=False,
            is_partial=True,
            is_feasible=(len(violations) == 0),
            total_payoff=None,
            total_penalties=total_penalties,
            net_payoff=None,
            total_quantity=state.cumulative_quantity,
            period_outcomes=tuple(outcomes),
            final_state=state,
            deficiency_outcome=def_out,
            violations=tuple(dict.fromkeys(violations)),
            unresolved=g_pen.unresolved,
        )
    total_penalties += g_pen.total_penalty

    final_state = SwingExecutionState(
        state_id=state.state_id,
        as_of=state.as_of,
        step_index=state.step_index,
        cumulative_quantity=state.cumulative_quantity,
        exercise_count=state.exercise_count,
        last_quantity=state.last_quantity,
        make_up_balance=new_mu_bal,
        carry_forward_balance=new_cf_bal,
        exercised_quantities=state.exercised_quantities,
    )
    net_payoff = total_payoff - total_penalties - def_pay

    return SwingScheduleEvaluation(
        is_complete=True,
        is_partial=False,
        is_feasible=(len(violations) == 0),
        total_payoff=total_payoff,
        total_penalties=total_penalties + def_pay,
        net_payoff=net_payoff,
        total_quantity=state.cumulative_quantity,
        period_outcomes=tuple(outcomes),
        final_state=final_state,
        deficiency_outcome=def_out,
        violations=tuple(dict.fromkeys(violations)),
    )

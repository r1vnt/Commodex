"""Shared immutable base for state-aware commodity swing payoffs (Section 20.1)."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import RoundingConfig, _extract_mode, _normalize_ccy, apply_rounding, validate_contract_multiplier
from ..primitives.dimensional import validate_unit_string
from ..primitives.types import _exact_decimal
from ..state_dependent.base import extract_payoff_state
from ..types import PayoffDependency, PayoffResult
from ..vanilla.base import OptionPositionSide
from .carry_forward import SwingCarryForwardRule
from .cumulative_quantity import DynamicFeasibleRange, compute_dynamic_feasible_range
from .daily_constraints import DailySwingConstraint
from .decision_evaluation import (
    SwingPeriodSpec,
    SwingScheduleEvaluation,
    evaluate_swing_schedule,
)
from .deficiency import SwingDeficiencyRule
from .execution_state import SwingExecutionState
from .exercise_quantity import extract_swing_schedule
from .global_constraints import GlobalSwingConstraint
from .make_up import SwingMakeUpRule
from .penalties import SwingPenaltyRule

__all__ = (
    "SwingDirection",
    "BaseSwingPayoff",
)


class SwingDirection(StrEnum):
    """Contractual direction of swing volume optionality."""

    UPWARD = "upward"
    DOWNWARD = "downward"
    SYMMETRIC = "symmetric"
    ASYMMETRIC = "asymmetric"
    GENERAL = "general"


@dataclass(frozen=True, kw_only=True)
class BaseSwingPayoff(NonLinearPayoff):
    """State-aware contractual swing payoff ``Pi = sum_t q_t * (S_t - K_t)`` over supplied schedules.

    Verifies daily, ramp-rate, exercise-count, and cumulative constraints without solving
    any stochastic optimisation problem ``max E[Pi]``.
    """

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.STATE_DEPENDENT,
            PayoffCapability.PERIODIC,
            PayoffCapability.QUANTITY,
            PayoffCapability.SCALAR,
        }
    )

    periods: tuple[SwingPeriodSpec, ...]
    daily_constraint: DailySwingConstraint
    global_constraint: GlobalSwingConstraint = field(default_factory=GlobalSwingConstraint)
    currency: str
    quantity_unit: str
    swing_direction: SwingDirection = SwingDirection.GENERAL
    default_strike: Decimal | None = None
    default_strike_key: str | None = None
    payoff_sign: Decimal = Decimal("1")
    baseline_reference: bool = False
    schedule_key: str = "swing_schedule"
    make_up_rule: SwingMakeUpRule | None = None
    carry_forward_rule: SwingCarryForwardRule | None = None
    deficiency_rule: SwingDeficiencyRule | None = None
    penalty_rule: SwingPenaltyRule | None = None
    strict_feasibility: bool = True
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        ps = tuple(self.periods)
        if not ps:
            raise ValueError("BaseSwingPayoff requires at least one SwingPeriodSpec")
        seen: set[str] = set()
        for p in ps:
            if not isinstance(p, SwingPeriodSpec):
                raise TypeError("All periods must be SwingPeriodSpec instances")
            if p.period_id in seen:
                raise ValueError(f"Duplicate swing period_id: {p.period_id!r}")
            seen.add(p.period_id)
        object.__setattr__(self, "periods", ps)

        if not isinstance(self.daily_constraint, DailySwingConstraint):
            raise TypeError("daily_constraint must be a DailySwingConstraint")
        if not isinstance(self.global_constraint, GlobalSwingConstraint):
            raise TypeError("global_constraint must be a GlobalSwingConstraint")

        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        qu = _text(self.quantity_unit, "quantity_unit")
        validate_unit_string(qu)
        object.__setattr__(self, "quantity_unit", qu)
        sd = (
            self.swing_direction
            if isinstance(self.swing_direction, SwingDirection)
            else SwingDirection(str(self.swing_direction))
        )
        object.__setattr__(self, "swing_direction", sd)
        if self.default_strike is not None:
            object.__setattr__(self, "default_strike", _exact_decimal(self.default_strike, "default_strike"))
        if self.default_strike_key is not None:
            object.__setattr__(self, "default_strike_key", _text(self.default_strike_key, "default_strike_key"))
        psign = _exact_decimal(self.payoff_sign, "payoff_sign")
        if psign not in (Decimal("1"), Decimal("-1")):
            raise ValueError("payoff_sign must be +1 or -1")
        object.__setattr__(self, "payoff_sign", psign)
        object.__setattr__(self, "schedule_key", _text(self.schedule_key, "schedule_key"))
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        pos = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", pos)

    def get_underlying_references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(p.price_key for p in self.periods))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:schedule",
                dependency_kind="exercise_schedule",
                target_reference=self.schedule_key,
            )
        ]
        for p in self.periods:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:{p.period_id}:price",
                    dependency_kind="observable",
                    target_reference=p.price_key,
                )
            )
            if p.strike_key is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{p.period_id}:strike",
                        dependency_kind="observable",
                        target_reference=p.strike_key,
                    )
                )
        return tuple(deps)

    def _resolve_initial_state(self, context: Any) -> SwingExecutionState:
        if isinstance(context, dict) and isinstance(context.get("swing_state"), SwingExecutionState):
            return context["swing_state"]
        pstate = extract_payoff_state(context)
        if pstate is not None:
            return SwingExecutionState.from_payoff_state(pstate)
        return SwingExecutionState()

    def feasible_range_for_period(
        self,
        state: SwingExecutionState,
        period_index: int,
    ) -> DynamicFeasibleRange:
        """Compute exact dynamic feasible bounds ``[feasible_min, feasible_max]`` at ``period_index`` given ``state``."""
        if period_index < 0 or period_index >= len(self.periods):
            raise IndexError(f"period_index {period_index} out of range for {len(self.periods)} periods")
        cur_dc = self.periods[period_index].daily_constraint or self.daily_constraint
        fut_min = Decimal("0")
        fut_max = Decimal("0")
        for p in self.periods[period_index + 1 :]:
            dc = p.daily_constraint or self.daily_constraint
            fut_min += dc.min_quantity
            fut_max += dc.max_quantity
        return compute_dynamic_feasible_range(
            state,
            cur_dc,
            self.global_constraint,
            remaining_future_min_sum=fut_min,
            remaining_future_max_sum=fut_max,
        )

    def evaluate_schedule(self, context: Any) -> SwingScheduleEvaluation:
        """Run sequential state-propagating evaluation and feasibility verification over supplied ``swing_schedule``."""
        period_ids = [p.period_id for p in self.periods]
        schedule = extract_swing_schedule(context, period_ids, schedule_key=self.schedule_key)
        init_state = self._resolve_initial_state(context)
        return evaluate_swing_schedule(
            periods=self.periods,
            schedule=schedule,
            initial_state=init_state,
            default_daily_constraint=self.daily_constraint,
            global_constraint=self.global_constraint,
            default_strike=self.default_strike,
            default_strike_key=self.default_strike_key,
            payoff_sign=self.payoff_sign,
            baseline_reference=self.baseline_reference,
            make_up_rule=self.make_up_rule,
            carry_forward_rule=self.carry_forward_rule,
            deficiency_rule=self.deficiency_rule,
            penalty_rule=self.penalty_rule,
            context=context,
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        se = self.evaluate_schedule(context)

        comp_results = tuple(
            PayoffResult(
                payoff_id=f"{self.payoff_id}:{po.period_id}",
                status=EvaluationStatus.COMPLETE if po.is_feasible else EvaluationStatus.INVALID,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=po.period_payoff - po.penalty,
                quantity=po.quantity,
                currency=self.currency,
                unit=self.currency,
                diagnostics=(
                    f"feasible={po.is_feasible}",
                    *(f"settlement_group={po.settlement_group}" for _ in (1,) if po.settlement_group),
                    *po.violations,
                ),
            )
            for po in se.period_outcomes
        )

        if not se.is_complete or se.net_payoff is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if se.is_partial else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                quantity=se.total_quantity,
                currency=self.currency,
                unit=self.currency,
                unresolved_requirements=se.unresolved,
                component_results=comp_results,
                diagnostics=(
                    f"cumulative_quantity={format(se.total_quantity.normalize(), 'f')}",
                    f"exercise_count={se.final_state.exercise_count}",
                    *se.violations,
                ),
            )

        if self.strict_feasibility and not se.is_feasible:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.INVALID,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                quantity=se.total_quantity,
                currency=self.currency,
                unit=self.currency,
                component_results=comp_results,
                diagnostics=(
                    "feasible=False",
                    *se.violations,
                ),
            )

        signed = apply_rounding(
            se.net_payoff * self.contract_multiplier * self.position_side.sign,
            self.rounding,
            unit=self.currency,
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=se.total_quantity * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            component_results=comp_results,
            diagnostics=(
                f"swing_direction={self.swing_direction.value}",
                f"feasible={se.is_feasible}",
                f"cumulative_quantity={format(se.total_quantity.normalize(), 'f')}",
                f"exercise_count={se.final_state.exercise_count}",
                f"total_penalties={format(se.total_penalties.normalize(), 'f')}",
                f"make_up_balance={format(se.final_state.make_up_balance.normalize(), 'f')}",
                f"carry_forward_balance={format(se.final_state.carry_forward_balance.normalize(), 'f')}",
            ),
        )

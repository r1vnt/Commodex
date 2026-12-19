"""Average-strike (floating-strike) Asian payoff ``Q * max(S_T - A, 0)`` / ``Q * max(A - S_T, 0)`` (Section 9.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, ExerciseTreatment, PayoffOutcomeType, PayoffRight
from ..linear.base import _extract_mode, apply_quotation_scale, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from ..vanilla.base import _extract_exercise_decision
from ..vanilla.intrinsic import call_intrinsic_per_unit, put_intrinsic_per_unit
from .base import BaseAveragingPayoff, resolve_averaging_source
from .discrete import DiscreteAveragingSpec, evaluate_discrete_average
from .trimmed import TrimmedRule

__all__ = ("AverageStrikePayoff",)


@dataclass(frozen=True, kw_only=True)
class AverageStrikePayoff(BaseAveragingPayoff):
    """Floating-strike Asian option ``Q * max(S_T - A, 0)`` (Call) or ``Q * max(A - S_T, 0)`` (Put) (Section 9.2)."""

    series_key: str
    terminal_price_key: str
    quantity: Decimal | None = None
    quantity_reference: str | None = None
    strike_adjustment: Decimal = Decimal("0")
    expected_fixing_count: int | None = None
    trim_rule: TrimmedRule | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "series_key", _text(self.series_key, "series_key"))
        object.__setattr__(self, "terminal_price_key", _text(self.terminal_price_key, "terminal_price_key"))
        object.__setattr__(self, "strike_adjustment", _exact_decimal(self.strike_adjustment, "strike_adjustment"))
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError("quantity must be >= 0")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("AverageStrikePayoff requires either quantity or quantity_reference")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:series",
                dependency_kind="observable",
                target_reference=self.series_key,
            ),
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:terminal",
                dependency_kind="observable",
                target_reference=self.terminal_price_key,
            ),
        ]
        if self.quantity_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:quantity",
                    dependency_kind="observable",
                    target_reference=self.quantity_reference,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        missing: list[str] = []

        src = resolve_averaging_source(context, self.series_key)
        if src is None:
            missing.append(self.series_key)

        s_term, ok_t = resolve_linear_input(context, self.terminal_price_key)
        if not ok_t or s_term is None:
            missing.append(self.terminal_price_key)

        q_val, ok_q = resolve_linear_input(context, self.quantity_reference, static_value=self.quantity)
        if not ok_q or q_val is None:
            missing.append(self.quantity_reference or "quantity")

        if missing:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                mode=mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        assert s_term is not None and q_val is not None
        trim = self.trim_rule or (TrimmedRule(trim_fraction=self.trim_fraction) if self.trim_fraction > 0 else None)
        avg_res = evaluate_discrete_average(
            src,
            spec=DiscreteAveragingSpec(
                method=self.averaging_method,
                unit=self.price_unit,
                currency=self.currency,
                expected_count=self.expected_fixing_count,
                revision_policy=self.revision_policy,
                require_all_final=self.require_all_final,
                trim_rule=trim,
            ),
        )
        if not avg_res.is_complete or avg_res.value is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if avg_res.observation_count > 0 else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=avg_res.unresolved_ids or (self.series_key,),
                diagnostics=(
                    f"realised_weight={format(avg_res.realised_weight.normalize(), 'f')}",
                    f"outstanding_weight={format(avg_res.outstanding_weight.normalize(), 'f')}",
                ),
            )

        s_eff = apply_quotation_scale(s_term, self.quotation_scale)
        a_strike = apply_quotation_scale(avg_res.value, self.quotation_scale) + self.strike_adjustment
        total_qty = q_val * self.contract_multiplier

        per_unit = (
            call_intrinsic_per_unit(s_eff, a_strike)
            if self.right is PayoffRight.CALL
            else put_intrinsic_per_unit(s_eff, a_strike)
        )

        dec = _extract_exercise_decision(context)
        if self.exercise_treatment is ExerciseTreatment.EXPLICIT:
            if dec is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.UNRESOLVED,
                    mode=mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=("exercise_decision",),
                )
            if not dec.exercised:
                per_unit = Decimal("0")
        elif dec is not None and not dec.exercised:
            per_unit = Decimal("0")

        signed = apply_rounding(
            per_unit * total_qty * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=mode,
            value=signed,
            quantity=total_qty,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"averaging_method={self.averaging_method.value}",
                f"average_strike={format(a_strike.normalize(), 'f')}",
                f"terminal_price={format(s_eff.normalize(), 'f')}",
                f"payoff_per_unit={format(per_unit.normalize(), 'f')}",
            ),
        )

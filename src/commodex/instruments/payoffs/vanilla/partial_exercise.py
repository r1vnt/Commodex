"""Partial-quantity exercise vanilla option payoff tracking remaining unexercised quantity (Section 8.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..enums import EvaluationStatus, ExerciseTreatment, PayoffRight
from ..linear.base import _extract_mode, apply_quotation_scale, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult, PayoffState
from .base import BaseVanillaPayoff, VanillaExerciseOutcome, _extract_exercise_decision
from .intrinsic import call_intrinsic_per_unit, put_intrinsic_per_unit

__all__ = ("PartialExercisePayoff",)


@dataclass(frozen=True, kw_only=True)
class PartialExercisePayoff(BaseVanillaPayoff):
    """Vanilla option permitting partial quantity exercise ``q_ex in [min_exercise_quantity, remaining]``."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.SCALAR,
            PayoffCapability.STATE_DEPENDENT,
        }
    )

    reference_price_key: str
    strike_price: Decimal
    total_quantity: Decimal
    min_exercise_quantity: Decimal = Decimal("0")
    quantity_step: Decimal | None = None
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.EXPLICIT

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "reference_price_key", _text(self.reference_price_key, "reference_price_key"))
        object.__setattr__(self, "strike_price", _exact_decimal(self.strike_price, "strike_price"))
        tq = _exact_decimal(self.total_quantity, "total_quantity")
        if tq <= Decimal("0"):
            raise ValueError(f"total_quantity must be strictly positive (got {tq})")
        object.__setattr__(self, "total_quantity", tq)
        mn = _exact_decimal(self.min_exercise_quantity, "min_exercise_quantity")
        if mn < Decimal("0") or mn > tq:
            raise ValueError(f"min_exercise_quantity ({mn}) must lie in [0, {tq}]")
        object.__setattr__(self, "min_exercise_quantity", mn)
        if self.quantity_step is not None:
            st = _exact_decimal(self.quantity_step, "quantity_step")
            if st <= Decimal("0"):
                raise ValueError(f"quantity_step must be strictly positive (got {st})")
            object.__setattr__(self, "quantity_step", st)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:price",
                dependency_kind="observable",
                target_reference=self.reference_price_key,
            ),
        )

    def _prior_exercised_qty(self, context: Any) -> Decimal:
        st = getattr(context, "contractual_state", None) if context is not None else None
        if st is not None and st.cumulative_quantity is not None:
            return st.cumulative_quantity
        return Decimal("0")

    def _resolve_and_build(
        self, context: Any
    ) -> tuple[VanillaExerciseOutcome | None, tuple[str, ...], str, Decimal, Decimal]:
        s_val, ok_s = resolve_linear_input(context, self.reference_price_key, expected_unit=self.price_unit)
        if not ok_s or s_val is None:
            return None, (self.reference_price_key,), "missing_inputs", Decimal("0"), self.total_quantity

        self._validate_price_and_strike(s_val, self.strike_price)
        s_eff = apply_quotation_scale(s_val, self.quotation_scale)
        k_eff = apply_quotation_scale(self.strike_price, self.quotation_scale)

        prior_used = self._prior_exercised_qty(context)
        remaining = self.total_quantity - prior_used
        if remaining < Decimal("0"):
            raise ValueError(f"Prior exercised quantity ({prior_used}) exceeds total_quantity ({self.total_quantity})")

        if self.right is PayoffRight.CALL:
            raw_diff = s_eff - k_eff
            intr = call_intrinsic_per_unit(s_eff, k_eff)
        else:
            raw_diff = k_eff - s_eff
            intr = put_intrinsic_per_unit(s_eff, k_eff)

        decision = _extract_exercise_decision(context)
        exercised, ex_qty, decision_id, reason = self._resolve_exercise_gate(
            context, raw_diff=raw_diff, contractual_quantity=remaining
        )
        if exercised is None:
            return None, ("exercise_decision",), reason, prior_used, remaining

        if exercised:
            if ex_qty < self.min_exercise_quantity:
                raise ValueError(
                    f"Partial exercise quantity ({ex_qty}) is below min_exercise_quantity ({self.min_exercise_quantity})"
                )
            if self.quantity_step is not None and (ex_qty % self.quantity_step) != Decimal("0"):
                raise ValueError(
                    f"Partial exercise quantity ({ex_qty}) must be a multiple of quantity_step ({self.quantity_step})"
                )

        new_cum = prior_used + (ex_qty if exercised else Decimal("0"))
        new_rem = self.total_quantity - new_cum
        outcome = self._build_typed_outcome(
            exercised=exercised,
            payoff_per_unit=intr,
            intrinsic_per_unit=intr,
            exercised_qty=(ex_qty if exercised else remaining) * self.contract_multiplier,
            strike_price=k_eff,
            settlement_price=s_eff,
            decision_id=decision_id or (decision.decision_id if decision else None),
            reason=reason,
        )
        return outcome, (), reason, new_cum, new_rem

    def evaluate_outcome(self, context: Any) -> VanillaExerciseOutcome | None:
        outcome, _, _, _, _ = self._resolve_and_build(context)
        return outcome

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        outcome, missing, reason, new_cum, new_rem = self._resolve_and_build(context)
        if outcome is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                mode=mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=missing,
                diagnostics=(f"exercise_reason={reason}",),
            )
        base_res = self._outcome_to_payoff_result(
            outcome,
            mode=mode,
            reason=reason,
            extra_diagnostics=(
                f"cumulative_exercised_quantity={format(new_cum.normalize(), 'f')}",
                f"remaining_quantity={format(new_rem.normalize(), 'f')}",
            ),
        )
        as_of = getattr(context, "effective_at", None) or datetime(1970, 1, 1, tzinfo=timezone.utc)
        prior_count = 0
        st = getattr(context, "contractual_state", None)
        if st is not None:
            prior_count = st.exercise_count
        new_state = PayoffState(
            state_id=f"{self.payoff_id}:state",
            as_of=as_of,
            step_index=(st.step_index + 1) if st is not None else 1,
            cumulative_quantity=new_cum,
            exercise_count=prior_count + (1 if outcome.exercised else 0),
            values={"remaining_quantity": new_rem},
        )
        return PayoffResult(
            payoff_id=base_res.payoff_id,
            status=base_res.status,
            outcome_type=base_res.outcome_type,
            mode=base_res.mode,
            value=base_res.value,
            quantity=base_res.quantity,
            currency=base_res.currency,
            unit=base_res.unit,
            resulting_state=new_state,
            diagnostics=base_res.diagnostics,
        )

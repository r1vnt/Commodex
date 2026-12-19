"""Floored vanilla option payoff ``Q * max(intrinsic_per_unit, min_payoff_per_unit)`` (Section 8.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffRight
from ..linear.base import _extract_mode, apply_quotation_scale, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseVanillaPayoff, VanillaExerciseOutcome
from .intrinsic import call_intrinsic_per_unit, put_intrinsic_per_unit

__all__ = ("FlooredVanillaPayoff",)


@dataclass(frozen=True, kw_only=True)
class FlooredVanillaPayoff(BaseVanillaPayoff):
    """Vanilla call or put with a guaranteed contractual minimum per-unit payoff ``min_payoff_per_unit``."""

    reference_price_key: str
    strike_price: Decimal
    quantity: Decimal | None = None
    quantity_reference: str | None = None
    min_payoff_per_unit: Decimal = Decimal("0")
    floor_applies_without_exercise: bool = False

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "reference_price_key", _text(self.reference_price_key, "reference_price_key"))
        object.__setattr__(self, "strike_price", _exact_decimal(self.strike_price, "strike_price"))
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError(f"quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("FlooredVanillaPayoff requires either quantity or quantity_reference")
        fl = _exact_decimal(self.min_payoff_per_unit, "min_payoff_per_unit")
        if fl < Decimal("0"):
            raise ValueError(f"min_payoff_per_unit must be >= 0 (got {fl})")
        object.__setattr__(self, "min_payoff_per_unit", fl)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:price",
                dependency_kind="observable",
                target_reference=self.reference_price_key,
            )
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

    def _resolve_and_build(self, context: Any) -> tuple[VanillaExerciseOutcome | None, tuple[str, ...], str, tuple[str, ...]]:
        missing: list[str] = []
        s_val, ok_s = resolve_linear_input(context, self.reference_price_key, expected_unit=self.price_unit)
        if not ok_s or s_val is None:
            missing.append(self.reference_price_key)
        q_val, ok_q = resolve_linear_input(
            context, self.quantity_reference, static_value=self.quantity, expected_unit=self.quantity_unit
        )
        if not ok_q or q_val is None:
            missing.append(self.quantity_reference or "quantity")
        if missing:
            return None, tuple(missing), "missing_inputs", ()

        assert s_val is not None and q_val is not None
        self._validate_price_and_strike(s_val, self.strike_price)
        s_eff = apply_quotation_scale(s_val, self.quotation_scale)
        k_eff = apply_quotation_scale(self.strike_price, self.quotation_scale)
        total_qty = q_val * self.contract_multiplier

        if self.right is PayoffRight.CALL:
            raw_diff = s_eff - k_eff
            intr = call_intrinsic_per_unit(s_eff, k_eff)
        else:
            raw_diff = k_eff - s_eff
            intr = put_intrinsic_per_unit(s_eff, k_eff)

        payoff_pu = intr if intr >= self.min_payoff_per_unit else self.min_payoff_per_unit

        if self.floor_applies_without_exercise and self.min_payoff_per_unit > Decimal("0"):
            exercised, ex_qty, decision_id, reason = True, total_qty, None, "guaranteed_floor_payoff"
        else:
            exercised, ex_qty, decision_id, reason = self._resolve_exercise_gate(
                context, raw_diff=raw_diff, contractual_quantity=total_qty
            )
            if exercised is None:
                return None, ("exercise_decision",), reason, ()

        outcome = self._build_typed_outcome(
            exercised=exercised,
            payoff_per_unit=payoff_pu,
            intrinsic_per_unit=intr,
            exercised_qty=ex_qty if exercised else total_qty,
            strike_price=k_eff,
            settlement_price=s_eff,
            decision_id=decision_id,
            reason=reason,
        )
        return outcome, (), reason, ()

    def evaluate_outcome(self, context: Any) -> VanillaExerciseOutcome | None:
        outcome, _, _, _ = self._resolve_and_build(context)
        return outcome

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        outcome, missing, reason, extra = self._resolve_and_build(context)
        if outcome is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                mode=mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=missing,
                diagnostics=(f"exercise_reason={reason}", *extra),
            )
        return self._outcome_to_payoff_result(outcome, mode=mode, reason=reason, extra_diagnostics=extra)

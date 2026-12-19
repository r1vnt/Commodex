"""Vanilla call option payoff ``C_T = Q * max(S_T - K, 0)`` with typed settlement outcomes (Section 8.1–8.3)."""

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
from .intrinsic import call_intrinsic_per_unit

__all__ = (
    "CallPayoff",
    "evaluate_call_payoff",
)


@dataclass(frozen=True, kw_only=True)
class CallPayoff(BaseVanillaPayoff):
    """Vanilla commodity call option payoff ``C_T = Q * max(S_T - K, 0)`` (Section 8.1)."""

    right: PayoffRight = PayoffRight.CALL
    reference_price_key: str
    strike_price: Decimal | None = None
    strike_reference: str | None = None
    quantity: Decimal | None = None
    quantity_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "right", PayoffRight.CALL)
        super().__post_init__()
        object.__setattr__(self, "reference_price_key", _text(self.reference_price_key, "reference_price_key"))
        k = _exact_decimal(self.strike_price, "strike_price") if self.strike_price is not None else None
        object.__setattr__(self, "strike_price", k)
        if self.strike_reference is not None:
            object.__setattr__(self, "strike_reference", _text(self.strike_reference, "strike_reference"))
        if self.strike_price is None and self.strike_reference is None:
            raise ValueError("CallPayoff requires either strike_price or strike_reference")
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError(f"quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("CallPayoff requires either quantity or quantity_reference")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:price",
                dependency_kind="observable",
                target_reference=self.reference_price_key,
            )
        ]
        if self.strike_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:strike",
                    dependency_kind="parameter",
                    target_reference=self.strike_reference,
                )
            )
        if self.quantity_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:quantity",
                    dependency_kind="observable",
                    target_reference=self.quantity_reference,
                )
            )
        return tuple(deps)

    def _compute_per_unit(self, s_eff: Decimal, k_eff: Decimal) -> Decimal:
        return call_intrinsic_per_unit(s_eff, k_eff)

    def _resolve_and_build(self, context: Any) -> tuple[VanillaExerciseOutcome | None, tuple[str, ...], str, tuple[str, ...]]:
        missing: list[str] = []
        s_val, ok_s = resolve_linear_input(context, self.reference_price_key, expected_unit=self.price_unit)
        if not ok_s or s_val is None:
            missing.append(self.reference_price_key)
        k_val, ok_k = resolve_linear_input(
            context, self.strike_reference, static_value=self.strike_price, expected_unit=self.price_unit, is_parameter=True
        )
        if not ok_k or k_val is None:
            missing.append(self.strike_reference or "strike_price")
        q_val, ok_q = resolve_linear_input(
            context, self.quantity_reference, static_value=self.quantity, expected_unit=self.quantity_unit
        )
        if not ok_q or q_val is None:
            missing.append(self.quantity_reference or "quantity")

        if missing:
            return None, tuple(missing), "missing_inputs", ()

        assert s_val is not None and k_val is not None and q_val is not None
        self._validate_price_and_strike(s_val, k_val)
        if q_val < Decimal("0"):
            raise ValueError(f"Resolved quantity must be >= 0 (got {q_val})")

        s_eff = apply_quotation_scale(s_val, self.quotation_scale)
        k_eff = apply_quotation_scale(k_val, self.quotation_scale)
        total_qty = q_val * self.contract_multiplier
        raw_diff = s_eff - k_eff
        intrinsic_pu = call_intrinsic_per_unit(s_eff, k_eff)
        payoff_pu = self._compute_per_unit(s_eff, k_eff)

        exercised, ex_qty, decision_id, reason = self._resolve_exercise_gate(
            context, raw_diff=raw_diff, contractual_quantity=total_qty
        )
        if exercised is None:
            extra = (
                f"intrinsic_per_unit={format(intrinsic_pu.normalize(), 'f')}",
                f"intrinsic_total={format((intrinsic_pu * total_qty).normalize(), 'f')}",
            )
            return None, ("exercise_decision",), reason, extra

        outcome = self._build_typed_outcome(
            exercised=exercised,
            payoff_per_unit=payoff_pu,
            intrinsic_per_unit=intrinsic_pu,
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


def evaluate_call_payoff(
    *,
    settlement_price: Decimal | int | str,
    strike_price: Decimal | int | str,
    quantity: Decimal | int | str,
    currency: str,
    payoff_id: str = "vanilla_call",
    **kwargs: Any,
) -> PayoffResult:
    """Convenience helper evaluating ``C_T = Q * max(S_T - K, 0)``."""
    opt = CallPayoff(
        payoff_id=payoff_id,
        reference_price_key="S",
        strike_price=_exact_decimal(strike_price, "strike_price"),
        quantity=_exact_decimal(quantity, "quantity"),
        currency=currency,
        **kwargs,
    )
    return opt.evaluate({"S": _exact_decimal(settlement_price, "settlement_price")})

"""Vanilla spread call payoff ``Q * max((w_1 * S_1 - w_2 * S_2) - K, 0)`` supporting negative strikes (Section 8)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..enums import EvaluationStatus, PayoffRight
from ..linear.base import _extract_mode, apply_quotation_scale, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseVanillaPayoff, VanillaExerciseOutcome
from .intrinsic import call_intrinsic_per_unit

__all__ = ("SpreadCallPayoff",)


@dataclass(frozen=True, kw_only=True)
class SpreadCallPayoff(BaseVanillaPayoff):
    """Vanilla call option on a two-leg commodity spread ``Q * max((w_1 * S_1 - w_2 * S_2) - K, 0)``."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.SCALAR,
            PayoffCapability.TERMINAL,
            PayoffCapability.MULTI_ASSET,
        }
    )

    right: PayoffRight = PayoffRight.CALL
    primary_price_key: str
    secondary_price_key: str
    strike_price: Decimal
    quantity: Decimal | None = None
    quantity_reference: str | None = None
    primary_weight: Decimal = Decimal("1")
    secondary_weight: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        object.__setattr__(self, "right", PayoffRight.CALL)
        super().__post_init__()
        object.__setattr__(self, "primary_price_key", _text(self.primary_price_key, "primary_price_key"))
        object.__setattr__(self, "secondary_price_key", _text(self.secondary_price_key, "secondary_price_key"))
        object.__setattr__(self, "strike_price", _exact_decimal(self.strike_price, "strike_price"))
        object.__setattr__(self, "primary_weight", _exact_decimal(self.primary_weight, "primary_weight"))
        object.__setattr__(self, "secondary_weight", _exact_decimal(self.secondary_weight, "secondary_weight"))
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError(f"quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("SpreadCallPayoff requires either quantity or quantity_reference")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:leg1",
                dependency_kind="observable",
                target_reference=self.primary_price_key,
            ),
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:leg2",
                dependency_kind="observable",
                target_reference=self.secondary_price_key,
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

    def _resolve_and_build(self, context: Any) -> tuple[VanillaExerciseOutcome | None, tuple[str, ...], str, tuple[str, ...]]:
        missing: list[str] = []
        s1, ok1 = resolve_linear_input(context, self.primary_price_key, expected_unit=self.price_unit)
        if not ok1 or s1 is None:
            missing.append(self.primary_price_key)
        s2, ok2 = resolve_linear_input(context, self.secondary_price_key, expected_unit=self.price_unit)
        if not ok2 or s2 is None:
            missing.append(self.secondary_price_key)
        q_val, ok_q = resolve_linear_input(
            context, self.quantity_reference, static_value=self.quantity, expected_unit=self.quantity_unit
        )
        if not ok_q or q_val is None:
            missing.append(self.quantity_reference or "quantity")

        if missing:
            return None, tuple(missing), "missing_inputs", ()

        assert s1 is not None and s2 is not None and q_val is not None
        spread_raw = self.primary_weight * s1 - self.secondary_weight * s2
        self._validate_price_and_strike(spread_raw, self.strike_price)
        spread_eff = apply_quotation_scale(spread_raw, self.quotation_scale)
        k_eff = apply_quotation_scale(self.strike_price, self.quotation_scale)
        total_qty = q_val * self.contract_multiplier
        intrinsic_pu = call_intrinsic_per_unit(spread_eff, k_eff)

        exercised, ex_qty, decision_id, reason = self._resolve_exercise_gate(
            context, raw_diff=(spread_eff - k_eff), contractual_quantity=total_qty
        )
        if exercised is None:
            return None, ("exercise_decision",), reason, (f"intrinsic_per_unit={format(intrinsic_pu.normalize(), 'f')}",)

        outcome = self._build_typed_outcome(
            exercised=exercised,
            payoff_per_unit=intrinsic_pu,
            intrinsic_per_unit=intrinsic_pu,
            exercised_qty=ex_qty if exercised else total_qty,
            strike_price=k_eff,
            settlement_price=spread_eff,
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

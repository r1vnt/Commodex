"""Nested basket payoff combining child baskets into an outer weighted basket (Section 14.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..spread.base import SpreadPayoffMode
from ..types import PayoffDependency, PayoffResult
from ..vanilla.intrinsic import call_intrinsic_per_unit, put_intrinsic_per_unit
from .base import (
    BaseBasketPayoff,
    BasketConstituent,
    BasketLevelEvaluation,
)

__all__ = (
    "NestedBasketLeg",
    "NestedBasketPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class NestedBasketLeg:
    """Weighted reference to a child ``BaseBasketPayoff`` inside a ``NestedBasketPayoff``."""

    leg_id: str
    child_basket: BaseBasketPayoff
    weight: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        object.__setattr__(self, "leg_id", _text(self.leg_id, "leg_id"))
        if not isinstance(self.child_basket, BaseBasketPayoff):
            raise TypeError("child_basket must be a BaseBasketPayoff instance")
        object.__setattr__(self, "weight", _exact_decimal(self.weight, "weight"))


@dataclass(frozen=True, kw_only=True)
class NestedBasketPayoff(BaseBasketPayoff):
    """Composite outer basket aggregating evaluated child baskets with explicit weights."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.MULTI_ASSET,
            PayoffCapability.COMPOSITE,
            PayoffCapability.SCALAR,
        }
    )

    child_legs: tuple[NestedBasketLeg, ...]
    normalise_weights: bool = False

    def __post_init__(self) -> None:
        legs = tuple(self.child_legs)
        if not legs:
            raise ValueError("NestedBasketPayoff requires at least one NestedBasketLeg")
        seen: set[str] = set()
        for leg in legs:
            if not isinstance(leg, NestedBasketLeg):
                raise TypeError("All child_legs must be NestedBasketLeg instances")
            if leg.leg_id in seen:
                raise ValueError(f"Duplicate nested basket leg_id: {leg.leg_id!r}")
            seen.add(leg.leg_id)
        object.__setattr__(self, "child_legs", legs)
        super().__post_init__()
        for leg in legs:
            if leg.child_basket.currency != self.currency:
                raise ValueError(
                    f"Child basket {leg.child_basket.payoff_id!r} currency {leg.child_basket.currency!r} "
                    f"does not match outer basket currency {self.currency!r}"
                )

    def get_constituents(self) -> tuple[BasketConstituent, ...]:
        out: list[BasketConstituent] = []
        for leg in self.child_legs:
            out.extend(leg.child_basket.get_constituents())
        return tuple(out)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for leg in self.child_legs:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:{leg.leg_id}:child",
                    dependency_kind="payoff",
                    target_reference=leg.child_basket.payoff_id,
                )
            )
            deps.extend(leg.child_basket.get_dependencies())
        return tuple(deps)

    def _evaluate_children(
        self, context: Any
    ) -> tuple[list[PayoffResult], list[tuple[str, Decimal]], list[str], Decimal, Decimal]:
        comp_results: list[PayoffResult] = []
        contribs: list[tuple[str, Decimal]] = []
        unresolved: list[str] = []
        total = Decimal("0")
        w_sum = Decimal("0")

        for leg in self.child_legs:
            child_res = leg.child_basket.evaluate(context)
            comp_results.append(child_res)
            if child_res.status is not EvaluationStatus.COMPLETE or child_res.value is None:
                unresolved.extend(child_res.unresolved_requirements or (leg.child_basket.payoff_id,))
                continue
            val = leg.weight * child_res.value
            contribs.append((leg.leg_id, val))
            total += val
            w_sum += leg.weight
        return comp_results, contribs, unresolved, total, w_sum

    def compute_basket_level(self, context: Any) -> BasketLevelEvaluation:
        _, contribs, unresolved, total, w_sum = self._evaluate_children(context)
        if unresolved:
            return BasketLevelEvaluation(
                is_complete=False,
                basket_value=None,
                constituent_contributions=tuple(contribs),
                weight_basis=self.weight_basis,
                currency=self.currency,
                unresolved=tuple(dict.fromkeys(unresolved)),
                is_partial=(len(contribs) > 0),
            )
        if self.normalise_weights:
            if w_sum == Decimal("0"):
                raise ValueError("NestedBasketPayoff weight sum cannot be zero when normalise_weights=True")
            total = total / w_sum
        return BasketLevelEvaluation(
            is_complete=True,
            basket_value=total,
            constituent_contributions=tuple(contribs),
            weight_basis=self.weight_basis,
            currency=self.currency,
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        comp_results, contribs, unresolved, total, w_sum = self._evaluate_children(context)
        q_val, ok_q = resolve_linear_input(context, self.quantity_reference, static_value=self.quantity)
        q_miss = () if (ok_q and q_val is not None) else (self.quantity_reference or "quantity",)

        if unresolved or q_miss:
            unres = tuple(dict.fromkeys((*unresolved, *q_miss)))
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if contribs else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=unres,
                component_results=tuple(comp_results),
            )

        if self.normalise_weights:
            if w_sum == Decimal("0"):
                raise ValueError("NestedBasketPayoff weight sum cannot be zero when normalise_weights=True")
            total = total / w_sum

        assert q_val is not None
        total_qty = q_val * self.contract_multiplier
        if self.mode is SpreadPayoffMode.LINEAR:
            per_unit = total - self.strike
        elif self.mode is SpreadPayoffMode.CALL:
            per_unit = call_intrinsic_per_unit(total, self.strike)
        else:
            per_unit = put_intrinsic_per_unit(total, self.strike)

        signed = apply_rounding(
            per_unit * total_qty * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=total_qty,
            currency=self.currency,
            unit=self.currency,
            component_results=tuple(comp_results),
            diagnostics=(
                f"child_baskets={len(self.child_legs)}",
                f"basket_value={format(total.normalize(), 'f')}",
            ),
        )

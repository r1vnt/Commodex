"""Conditional quantity payoff for accumulators and structured commodity supply (Section 19.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ..base import PayoffCapability
from ..conditional.conditions import AnyCondition
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency
from .base import BaseQuantityPayoff, QuantityBasis, QuantityEvaluation

__all__ = ("ConditionalQuantityPayoff",)


@dataclass(frozen=True, kw_only=True)
class ConditionalQuantityPayoff(BaseQuantityPayoff):
    """Selects ``if_true`` vs ``if_false`` quantity based on a 3-valued contractual condition (e.g. double-up / knock-out)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.QUANTITY, PayoffCapability.CONDITIONAL, PayoffCapability.NON_LINEAR}
    )

    condition: AnyCondition
    if_true_quantity: Decimal | BaseQuantityPayoff
    if_false_quantity: Decimal | BaseQuantityPayoff = Decimal("0")

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.if_true_quantity, BaseQuantityPayoff):
            object.__setattr__(self, "if_true_quantity", _exact_decimal(self.if_true_quantity, "if_true_quantity"))
        elif self.if_true_quantity.quantity_unit != self.quantity_unit:
            raise ValueError("if_true_quantity unit must match quantity_unit")

        if not isinstance(self.if_false_quantity, BaseQuantityPayoff):
            object.__setattr__(self, "if_false_quantity", _exact_decimal(self.if_false_quantity, "if_false_quantity"))
        elif self.if_false_quantity.quantity_unit != self.quantity_unit:
            raise ValueError("if_false_quantity unit must match quantity_unit")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return tuple(
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:cond:{k}",
                dependency_kind="condition_input",
                target_reference=k,
            )
            for k in self.condition.get_required_keys()
        )

    def resolve_quantity(self, context: Any) -> QuantityEvaluation:
        ce = self.condition.evaluate_condition(context)
        if ce.is_unconfirmed:
            return QuantityEvaluation(
                is_complete=False,
                unit=self.quantity_unit,
                basis=QuantityBasis.CONDITIONAL,
                unresolved=ce.unresolved_keys,
                diagnostics=(f"condition_status={ce.status.value}",),
            )

        chosen = self.if_true_quantity if ce.is_triggered else self.if_false_quantity
        branch_label = "true" if ce.is_triggered else "false"
        if isinstance(chosen, BaseQuantityPayoff):
            qe = chosen.resolve_quantity(context)
            return QuantityEvaluation(
                is_complete=qe.is_complete,
                is_partial=qe.is_partial,
                quantity=qe.quantity,
                unit=self.quantity_unit,
                basis=QuantityBasis.CONDITIONAL,
                unresolved=qe.unresolved,
                breakdown=qe.breakdown,
                diagnostics=(f"branch={branch_label}", ce.detail, *qe.diagnostics),
            )

        return QuantityEvaluation(
            is_complete=True,
            quantity=chosen,
            unit=self.quantity_unit,
            basis=QuantityBasis.CONDITIONAL,
            diagnostics=(f"branch={branch_label}", ce.detail),
        )

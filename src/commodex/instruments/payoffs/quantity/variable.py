"""Variable / expression-driven commodity quantity payoff (Section 19.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..expressions.base import ExpressionNode
from ..expressions.evaluation import ExpressionEvaluationStatus, partially_evaluate_expression
from ..linear.base import resolve_linear_input
from ..primitives.types import DimensionalValue, _exact_decimal
from ..types import PayoffDependency
from .base import BaseQuantityPayoff, QuantityBasis, QuantityEvaluation

__all__ = ("VariableQuantityPayoff",)


@dataclass(frozen=True, kw_only=True)
class VariableQuantityPayoff(BaseQuantityPayoff):
    """Quantity determined dynamically from an observable key or declarative ``ExpressionNode``."""

    quantity_key: str | None = None
    quantity_expression: ExpressionNode | None = None
    min_quantity: Decimal | None = None
    max_quantity: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.quantity_key is not None:
            object.__setattr__(self, "quantity_key", _text(self.quantity_key, "quantity_key"))
        if self.quantity_expression is not None and not isinstance(self.quantity_expression, ExpressionNode):
            raise TypeError("quantity_expression must be an ExpressionNode or None")
        if self.quantity_key is None and self.quantity_expression is None:
            raise ValueError("VariableQuantityPayoff requires either quantity_key or quantity_expression")
        lo = _exact_decimal(self.min_quantity, "min_quantity") if self.min_quantity is not None else None
        hi = _exact_decimal(self.max_quantity, "max_quantity") if self.max_quantity is not None else None
        if lo is not None and hi is not None and lo > hi:
            raise ValueError(f"min_quantity ({lo}) cannot exceed max_quantity ({hi})")
        object.__setattr__(self, "min_quantity", lo)
        object.__setattr__(self, "max_quantity", hi)

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.quantity_key,) if self.quantity_key is not None else ()

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        if self.quantity_key is not None:
            return (
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:quantity",
                    dependency_kind="observable",
                    target_reference=self.quantity_key,
                ),
            )
        return ()

    def resolve_quantity(self, context: Any) -> QuantityEvaluation:
        if self.quantity_expression is not None:
            if isinstance(context, Mapping):
                ev = partially_evaluate_expression(
                    self.quantity_expression, observations=context, parameters=context, variables=context
                )
            else:
                ev = partially_evaluate_expression(self.quantity_expression, context=context)
            if ev.status is not ExpressionEvaluationStatus.EVALUATED or ev.value is None:
                return QuantityEvaluation(
                    is_complete=False,
                    is_partial=(ev.status is ExpressionEvaluationStatus.PARTIAL),
                    unit=self.quantity_unit,
                    basis=QuantityBasis.VARIABLE,
                    unresolved=ev.unresolved_dependencies or ("quantity_expression",),
                )
            if not isinstance(ev.value, DimensionalValue):
                raise TypeError("quantity_expression must evaluate to a numeric DimensionalValue")
            raw_q = ev.value.value
        else:
            assert self.quantity_key is not None
            raw_q, ok = resolve_linear_input(context, self.quantity_key)
            if not ok or raw_q is None:
                return QuantityEvaluation(
                    is_complete=False,
                    unit=self.quantity_unit,
                    basis=QuantityBasis.VARIABLE,
                    unresolved=(self.quantity_key,),
                )

        clamped = raw_q
        if self.min_quantity is not None and clamped < self.min_quantity:
            clamped = self.min_quantity
        if self.max_quantity is not None and clamped > self.max_quantity:
            clamped = self.max_quantity
        return QuantityEvaluation(
            is_complete=True,
            quantity=clamped,
            unit=self.quantity_unit,
            basis=QuantityBasis.VARIABLE,
            diagnostics=(f"raw_quantity={format(raw_q.normalize(), 'f')}",),
        )

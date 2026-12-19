"""Formula-priced physical commodity payoff backed by shared ``payoffs/expressions/`` (Section 18.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..expressions.base import ExpressionNode
from ..expressions.evaluation import ExpressionEvaluationStatus, partially_evaluate_expression
from ..primitives.types import DimensionalValue
from .base import BasePhysicalPayoff

__all__ = ("FormulaPricePhysicalPayoff",)


@dataclass(frozen=True, kw_only=True)
class FormulaPricePhysicalPayoff(BasePhysicalPayoff):
    """Physical commodity purchase or sale whose unit price is evaluated via a declarative ``ExpressionNode``."""

    price_expression: ExpressionNode

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.price_expression, ExpressionNode):
            raise TypeError("price_expression must be an ExpressionNode")

    def _resolve_unit_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...], tuple[str, ...]]:
        if isinstance(context, Mapping):
            ev = partially_evaluate_expression(
                self.price_expression, observations=context, parameters=context, variables=context
            )
        else:
            ev = partially_evaluate_expression(self.price_expression, context=context)

        if ev.status is not ExpressionEvaluationStatus.EVALUATED or ev.value is None:
            return None, ev.unresolved_dependencies or ("price_expression",), ()
        if not isinstance(ev.value, DimensionalValue):
            raise TypeError("price_expression must evaluate to a numeric DimensionalValue")
        return ev.value.value, (), ("pricing_basis=formula", f"unit_price={format(ev.value.value.normalize(), 'f')}")

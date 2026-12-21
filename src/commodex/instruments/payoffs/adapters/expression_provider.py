"""Declarative expression provider adapter serving expression ASTs and expression-backed definitions."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from ..enums import PayoffType
from ..exceptions import PayoffNotFoundError
from ..expressions.base import ExpressionNode
from ..protocols import PayoffResolutionContext
from ..types import PayoffDefinition, PayoffExpression
from .base import BasePayoffAdapter

__all__ = ("ExpressionProviderAdapter",)


class ExpressionProviderAdapter(BasePayoffAdapter):
    """Supplies declarative :class:`ExpressionNode` / :class:`PayoffExpression` objects and definitions."""

    def __init__(
        self,
        expressions: Mapping[str, ExpressionNode | PayoffExpression] | None = None,
        *,
        provider_id: str = "expression_provider",
        default_currency: str | None = None,
        capabilities: Iterable[str] = ("expression", "declarative"),
    ) -> None:
        super().__init__(provider_id=provider_id, capabilities=capabilities)
        self._default_currency = default_currency
        self._expressions: dict[str, PayoffExpression] = {}
        if expressions:
            for k, v in expressions.items():
                self.register_expression(str(k), v)

    def register_expression(self, expression_id: str, expr: ExpressionNode | PayoffExpression) -> None:
        if isinstance(expr, PayoffExpression):
            self._expressions[expression_id] = expr
        elif isinstance(expr, ExpressionNode):
            self._expressions[expression_id] = PayoffExpression(expression_id=expression_id, root=expr)
        else:
            raise TypeError(f"Expected ExpressionNode or PayoffExpression, got {type(expr).__name__}")

    def get_expression(
        self,
        expression_id: str,
        *,
        context: PayoffResolutionContext | None = None,
    ) -> PayoffExpression:
        if expression_id not in self._expressions:
            raise PayoffNotFoundError(f"Expression {expression_id!r} not found in provider {self.provider_id!r}")
        return self._expressions[expression_id]

    def get_payoff_definition(
        self,
        payoff_id: str,
        *,
        context: PayoffResolutionContext | None = None,
    ) -> PayoffDefinition:
        pe = self.get_expression(payoff_id, context=context)
        if context and context.version and context.version != pe.version:
            raise PayoffNotFoundError(f"Expression {payoff_id!r} version {context.version!r} not found")
        return PayoffDefinition(
            payoff_id=payoff_id,
            payoff_type=PayoffType.CUSTOM,
            version=pe.version,
            currency=self._default_currency,
            expression=pe,
        )

    def list_payoff_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._expressions.keys()))

"""Traversal, depth/node-count inspection, and structural transformation utilities for expression ASTs (Section 6.1)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Literal

from .aggregation import ArithmeticMean, Product, Sum, WeightedMean
from .arithmetic import (
    Absolute,
    Add,
    Divide,
    Maximum,
    Minimum,
    Multiply,
    Negate,
    NegativePart,
    PositivePart,
    Power,
    Round,
    Subtract,
)
from .base import ExpressionNode
from .comparisons import (
    Equal,
    GreaterThan,
    GreaterThanOrEqual,
    LessThan,
    LessThanOrEqual,
    NotEqual,
)
from .conditional import IfElse
from .currency import CurrencyConversion
from .functions import RegisteredFunction
from .logical import And, Not, Or
from .piecewise import Piecewise, PiecewiseCase
from .quantities import QuantityConversion

__all__ = (
    "walk_expression",
    "expression_depth",
    "expression_node_count",
    "rebuild_node",
    "transform_expression",
)


def walk_expression(
    root: ExpressionNode,
    *,
    order: Literal["preorder", "postorder"] = "preorder",
) -> Iterator[ExpressionNode]:
    """Yield every :class:`ExpressionNode` in ``root`` in deterministic preorder or postorder."""
    if not isinstance(root, ExpressionNode):
        raise TypeError(f"Expected ExpressionNode (got {type(root).__name__})")
    if order not in ("preorder", "postorder"):
        raise ValueError(f"Unsupported traversal order {order!r}")

    if order == "preorder":
        yield root
        for child in root.children():
            yield from walk_expression(child, order="preorder")
    else:
        for child in root.children():
            yield from walk_expression(child, order="postorder")
        yield root


def expression_depth(root: ExpressionNode) -> int:
    """Return the maximum nesting depth of ``root`` (leaf nodes have depth 1)."""
    if not isinstance(root, ExpressionNode):
        raise TypeError(f"Expected ExpressionNode (got {type(root).__name__})")
    children = root.children()
    if not children:
        return 1
    return 1 + max(expression_depth(child) for child in children)


def expression_node_count(root: ExpressionNode) -> int:
    """Return the total number of AST nodes in ``root``."""
    return sum(1 for _ in walk_expression(root, order="preorder"))


def rebuild_node(node: ExpressionNode, new_children: tuple[ExpressionNode, ...]) -> ExpressionNode:
    """Reconstruct an immutable ``node`` with transformed ``new_children`` preserving all non-child fields."""
    if not new_children:
        return node
    if isinstance(node, (Add, Subtract, Multiply, Divide, GreaterThan, GreaterThanOrEqual, LessThan, LessThanOrEqual, Equal, NotEqual)):
        return type(node)(new_children[0], new_children[1])
    if isinstance(node, Power):
        return Power(new_children[0], new_children[1])
    if isinstance(node, (Negate, PositivePart, NegativePart, Absolute, Not)):
        return type(node)(new_children[0])
    if isinstance(node, Round):
        return Round(new_children[0], decimals=node.decimals, rounding_mode=node.rounding_mode)
    if isinstance(node, (Minimum, Maximum, And, Or, Sum, Product, ArithmeticMean)):
        return type(node)(new_children)
    if isinstance(node, WeightedMean):
        half = len(node.values)
        return WeightedMean(values=new_children[:half], weights=new_children[half:])
    if isinstance(node, IfElse):
        return IfElse(new_children[0], new_children[1], new_children[2])
    if isinstance(node, Piecewise):
        n_cases = len(node.cases)
        cases = tuple(
            PiecewiseCase(
                condition=new_children[2 * i],
                expression=new_children[2 * i + 1],
                label=node.cases[i].label,
            )
            for i in range(n_cases)
        )
        default = new_children[2 * n_cases] if node.default is not None else None
        return Piecewise(cases=cases, default=default)
    if isinstance(node, QuantityConversion):
        return QuantityConversion(new_children[0], target_unit=node.target_unit)
    if isinstance(node, CurrencyConversion):
        fx_rate = new_children[1] if node.fx_rate is not None else None
        return CurrencyConversion(
            new_children[0],
            target_currency=node.target_currency,
            fx_reference=node.fx_reference,
            fx_rate=fx_rate,
        )
    if isinstance(node, RegisteredFunction):
        return RegisteredFunction(node.name, new_children)
    return node


def transform_expression(
    root: ExpressionNode,
    transformer: Callable[[ExpressionNode], ExpressionNode],
) -> ExpressionNode:
    """Apply ``transformer`` bottom-up across ``root`` returning a new immutable AST."""
    old_children = root.children()
    if old_children:
        new_children = tuple(transform_expression(c, transformer) for c in old_children)
        rebuilt = rebuild_node(root, new_children) if new_children != old_children else root
    else:
        rebuilt = root
    return transformer(rebuilt)

"""Visitor and immutable transformer base classes for declarative expression ASTs (Section 6.1)."""

from __future__ import annotations

from typing import Any

from .base import ExpressionNode
from .walking import rebuild_node

__all__ = (
    "ExpressionVisitor",
    "ExpressionTransformer",
)


class ExpressionVisitor:
    """Generic dispatch visitor calling ``visit_<node_type>`` or falling back to ``generic_visit``."""

    def visit(self, node: ExpressionNode) -> Any:
        if not isinstance(node, ExpressionNode):
            raise TypeError(f"Expected ExpressionNode (got {type(node).__name__})")
        method = getattr(self, f"visit_{node.node_type}", None)
        if method is not None:
            return method(node)
        return self.generic_visit(node)

    def generic_visit(self, node: ExpressionNode) -> Any:
        results = [self.visit(child) for child in node.children()]
        return tuple(results)


class ExpressionTransformer(ExpressionVisitor):
    """Immutable AST rewriting visitor reconstructing nodes bottom-up."""

    def generic_visit(self, node: ExpressionNode) -> ExpressionNode:
        old_children = node.children()
        if not old_children:
            return node
        new_children = tuple(self.visit(child) for child in old_children)
        if new_children == old_children:
            return node
        return rebuild_node(node, new_children)

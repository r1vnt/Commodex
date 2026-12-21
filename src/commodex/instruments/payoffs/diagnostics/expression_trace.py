"""Render operators and references from the expression tree alone."""
from ..evaluation.symbolic import render_expression_symbolic
from ..expressions.validation import validate_expression


def expression_trace(expression):
    root = getattr(expression, "root", expression)
    validate_expression(root, raise_on_error=True)
    return render_expression_symbolic(root)

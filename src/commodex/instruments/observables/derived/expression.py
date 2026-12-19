"""Safe, AST-validated declarative expression primitive layer (Section 33.3).

Designed as a lightweight shared expression primitive (exact Decimal arithmetic,
``min``, ``max``, ``abs``, variable names, and numeric literals — zero ``eval`` or
arbitrary code execution) so future Payoffs can reuse the same primitive layer
without creating two competing expression evaluators.
"""

from __future__ import annotations

import ast
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from .types import _exact_decimal

__all__ = (
    "ExpressionValidationResult",
    "DeclarativeExpression",
    "validate_expression",
    "extract_expression_variables",
    "evaluate_declarative_expression",
)

_ALLOWED_FUNCTIONS = frozenset({"min", "max", "abs"})
_ALLOWED_BINOPS = (ast.Add, ast.Sub, ast.Mult, ast.Div)
_ALLOWED_UNARYOPS = (ast.UAdd, ast.USub)


@dataclass(frozen=True, slots=True, kw_only=True)
class ExpressionValidationResult:
    """Validation result for a declarative expression string."""

    is_valid: bool
    variables: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid


def _inspect_ast(node: ast.AST, variables: set[str], errors: list[str]) -> None:
    if isinstance(node, ast.Expression):
        _inspect_ast(node.body, variables, errors)
    elif isinstance(node, ast.BinOp):
        if not isinstance(node.op, _ALLOWED_BINOPS):
            errors.append(f"Unsupported binary operator: {type(node.op).__name__}")
        _inspect_ast(node.left, variables, errors)
        _inspect_ast(node.right, variables, errors)
    elif isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, _ALLOWED_UNARYOPS):
            errors.append(f"Unsupported unary operator: {type(node.op).__name__}")
        _inspect_ast(node.operand, variables, errors)
    elif isinstance(node, ast.Name):
        if node.id.startswith("_"):
            errors.append(f"Identifiers starting with '_' are forbidden: {node.id!r}")
        else:
            variables.add(node.id)
    elif isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            errors.append(f"Only numeric constants are allowed (got {type(node.value).__name__})")
    elif isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in _ALLOWED_FUNCTIONS:
            errors.append(f"Only whitelisted functions {sorted(_ALLOWED_FUNCTIONS)} are permitted")
        if node.keywords:
            errors.append("Keyword arguments are not permitted in declarative expressions")
        if not node.args:
            errors.append("Function call requires at least one argument")
        for arg in node.args:
            _inspect_ast(arg, variables, errors)
    else:
        errors.append(f"Disallowed expression construct: {type(node).__name__}")


def validate_expression(
    expression: str,
    *,
    allowed_variables: tuple[str, ...] | None = None,
) -> ExpressionValidationResult:
    """Parse and strictly validate a declarative arithmetic expression without executing code."""
    try:
        cleaned = _text(expression, "expression")
    except (TypeError, ValueError) as exc:
        return ExpressionValidationResult(is_valid=False, errors=(str(exc),))

    try:
        tree = ast.parse(cleaned, mode="eval")
    except SyntaxError as exc:
        return ExpressionValidationResult(is_valid=False, errors=(f"SyntaxError: {exc.msg}",))

    variables: set[str] = set()
    errors: list[str] = []
    _inspect_ast(tree, variables, errors)

    if allowed_variables is not None:
        allowed_set = set(allowed_variables)
        unknown = sorted(variables - allowed_set)
        if unknown:
            errors.append(f"Unknown variable(s) not declared in dependencies/parameters: {unknown}")

    return ExpressionValidationResult(
        is_valid=(len(errors) == 0),
        variables=tuple(sorted(variables)),
        errors=tuple(errors),
    )


def extract_expression_variables(expression: str) -> tuple[str, ...]:
    """Return sorted variable names referenced by a valid declarative expression."""
    res = validate_expression(expression)
    if not res.is_valid:
        raise ValueError(f"Invalid expression: {'; '.join(res.errors)}")
    return res.variables


def _eval_node(node: ast.AST, env: Mapping[str, Decimal]) -> Decimal:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, env)
    if isinstance(node, ast.Constant):
        return Decimal(str(node.value))
    if isinstance(node, ast.Name):
        if node.id not in env:
            raise KeyError(f"Missing variable {node.id!r} during expression evaluation")
        return env[node.id]
    if isinstance(node, ast.UnaryOp):
        val = _eval_node(node.operand, env)
        return val if isinstance(node.op, ast.UAdd) else -val
    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left, env)
        right = _eval_node(node.right, env)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if right == Decimal("0"):
            raise ZeroDivisionError("Division by zero in declarative expression")
        return left / right
    if isinstance(node, ast.Call):
        assert isinstance(node.func, ast.Name)
        args = [_eval_node(a, env) for a in node.args]
        if node.func.id == "abs":
            if len(args) != 1:
                raise ValueError("abs() takes exactly 1 argument")
            return abs(args[0])
        if node.func.id == "min":
            return min(args)
        if node.func.id == "max":
            return max(args)
    raise ValueError(f"Unsupported AST node {type(node).__name__}")


def evaluate_declarative_expression(
    expression: str,
    variables: Mapping[str, Decimal | int | str],
) -> Decimal:
    """Safely evaluate a validated declarative expression using exact ``Decimal`` arithmetic."""
    res = validate_expression(expression)
    if not res.is_valid:
        raise ValueError(f"Invalid declarative expression: {'; '.join(res.errors)}")
    env = {k: _exact_decimal(v, f"variable[{k}]") for k, v in variables.items()}
    tree = ast.parse(expression.strip(), mode="eval")
    return _eval_node(tree, env)


@dataclass(frozen=True, slots=True, kw_only=True)
class DeclarativeExpression:
    """Validated reusable declarative expression primitive."""

    expression: str
    variables: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        cleaned = _text(self.expression, "expression")
        res = validate_expression(cleaned)
        if not res.is_valid:
            raise ValueError(f"Invalid declarative expression: {'; '.join(res.errors)}")
        object.__setattr__(self, "expression", cleaned)
        object.__setattr__(self, "variables", res.variables)

    def evaluate(self, variables: Mapping[str, Decimal | int | str]) -> Decimal:
        return evaluate_declarative_expression(self.expression, variables)

"""Safe AST-validated expression parser (zero eval/exec) bridging Observables DeclarativeExpression (Section 6.5 & 6.6)."""

from __future__ import annotations

import ast
from collections.abc import Collection
from decimal import Decimal
from typing import Any

from ....core.conventions.enums import RoundingMode
from ...observables.derived.expression import DeclarativeExpression
from ...specifications.identifiers import _text
from .aggregation import ArithmeticMean, Product, Sum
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
from .base import ExpressionLimits, ExpressionNode, ExpressionSecurityError, ExpressionValidationError
from .comparisons import (
    Equal,
    GreaterThan,
    GreaterThanOrEqual,
    LessThan,
    LessThanOrEqual,
    NotEqual,
)
from .conditional import IfElse
from .constants import Constant
from .currency import CurrencyConversion
from .functions import DEFAULT_FUNCTION_REGISTRY, FunctionRegistry, RegisteredFunction
from .logical import And, Not, Or
from .path import ObservationCount, PathMaximum, PathMinimum
from .quantities import QuantityConversion
from .references import ExpressionReference
from .state import StateVariable
from .temporal import HistoricalObservation, TerminalObservation
from .variables import ContractParameter, ObservableValue, Variable
from .walking import expression_depth, expression_node_count

__all__ = (
    "parse_expression",
    "from_declarative_expression",
)

_BUILTIN_CALLS = frozenset(
    {
        "obs",
        "param",
        "state",
        "ref",
        "terminal",
        "historical",
        "path_max",
        "path_min",
        "obs_count",
        "min",
        "max",
        "abs",
        "positive_part",
        "pos",
        "negative_part",
        "neg",
        "sum",
        "prod",
        "mean",
        "round",
        "convert_unit",
        "convert_ccy",
    }
)


def parse_expression(
    source: str | DeclarativeExpression,
    *,
    observable_names: Collection[str] = (),
    parameter_names: Collection[str] = (),
    state_names: Collection[str] = (),
    function_registry: FunctionRegistry | None = None,
    limits: ExpressionLimits | None = None,
) -> ExpressionNode:
    """Safely parse a declarative expression string (or :class:`DeclarativeExpression`) into an :class:`ExpressionNode`.

    Never invokes ``eval()`` or ``exec()``. Strict allowlists and complexity ceilings are enforced.
    """
    if isinstance(source, DeclarativeExpression):
        text = source.expression
    else:
        text = _text(source, "source")

    lim = limits or ExpressionLimits()
    fn_reg = function_registry or DEFAULT_FUNCTION_REGISTRY
    obs_set = set(observable_names)
    param_set = set(parameter_names)
    state_set = set(state_names)

    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise ExpressionValidationError(f"Expression syntax error: {exc.msg}") from exc

    node_counter = 0

    def _convert(node: ast.AST, depth: int) -> ExpressionNode:
        nonlocal node_counter
        node_counter += 1
        if depth > lim.max_depth:
            raise ExpressionSecurityError(f"Expression nesting depth exceeds limit ({lim.max_depth})")
        if node_counter > lim.max_nodes:
            raise ExpressionSecurityError(f"Expression node count exceeds limit ({lim.max_nodes})")

        if isinstance(node, ast.Expression):
            return _convert(node.body, depth)

        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool):
                return Constant(node.value)
            if isinstance(node.value, (int, float)):
                # Convert numeric literals from source syntax via exact str -> Decimal
                return Constant(Decimal(str(node.value)))
            raise ExpressionSecurityError(f"Disallowed literal type in expression: {type(node.value).__name__}")

        if isinstance(node, ast.Name):
            name = node.id
            if name.startswith("_"):
                raise ExpressionSecurityError(f"Identifiers starting with '_' are forbidden: {name!r}")
            if name in obs_set:
                return ObservableValue(name)
            if name in param_set:
                return ContractParameter(name)
            if name in state_set:
                return StateVariable(name)
            return Variable(name)

        if isinstance(node, ast.UnaryOp):
            operand = _convert(node.operand, depth + 1)
            if isinstance(node.op, ast.UAdd):
                return operand
            if isinstance(node.op, ast.USub):
                return Negate(operand)
            if isinstance(node.op, ast.Not):
                return Not(operand)
            raise ExpressionSecurityError(f"Disallowed unary operator: {type(node.op).__name__}")

        if isinstance(node, ast.BinOp):
            left = _convert(node.left, depth + 1)
            right = _convert(node.right, depth + 1)
            if isinstance(node.op, ast.Add):
                return Add(left, right)
            if isinstance(node.op, ast.Sub):
                return Subtract(left, right)
            if isinstance(node.op, ast.Mult):
                return Multiply(left, right)
            if isinstance(node.op, ast.Div):
                return Divide(left, right)
            if isinstance(node.op, ast.Pow):
                return Power(left, right)
            raise ExpressionSecurityError(f"Disallowed binary operator: {type(node.op).__name__}")

        if isinstance(node, ast.BoolOp):
            if len(node.values) > lim.max_arity:
                raise ExpressionSecurityError(f"Boolean operator arity exceeds limit ({lim.max_arity})")
            operands = tuple(_convert(v, depth + 1) for v in node.values)
            if isinstance(node.op, ast.And):
                return And(operands)
            if isinstance(node.op, ast.Or):
                return Or(operands)
            raise ExpressionSecurityError(f"Disallowed boolean operator: {type(node.op).__name__}")

        if isinstance(node, ast.Compare):
            # Support chained comparisons like `a < b < c` as `And(a < b, b < c)`
            parts: list[ExpressionNode] = []
            cur_left = _convert(node.left, depth + 1)
            for op, comp in zip(node.ops, node.comparators):
                cur_right = _convert(comp, depth + 1)
                if isinstance(op, ast.Gt):
                    parts.append(GreaterThan(cur_left, cur_right))
                elif isinstance(op, ast.GtE):
                    parts.append(GreaterThanOrEqual(cur_left, cur_right))
                elif isinstance(op, ast.Lt):
                    parts.append(LessThan(cur_left, cur_right))
                elif isinstance(op, ast.LtE):
                    parts.append(LessThanOrEqual(cur_left, cur_right))
                elif isinstance(op, ast.Eq):
                    parts.append(Equal(cur_left, cur_right))
                elif isinstance(op, ast.NotEq):
                    parts.append(NotEqual(cur_left, cur_right))
                else:
                    raise ExpressionSecurityError(f"Disallowed comparison operator: {type(op).__name__}")
                cur_left = cur_right
            return parts[0] if len(parts) == 1 else And(tuple(parts))

        if isinstance(node, ast.IfExp):
            return IfElse(
                condition=_convert(node.test, depth + 1),
                if_true=_convert(node.body, depth + 1),
                if_false=_convert(node.orelse, depth + 1),
            )

        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise ExpressionSecurityError("Attribute or dynamic calls are forbidden in payoff expressions")
            if node.keywords:
                raise ExpressionSecurityError("Keyword arguments are not permitted in parsed expressions")
            if len(node.args) > lim.max_arity:
                raise ExpressionSecurityError(f"Function call arity exceeds limit ({lim.max_arity})")
            fname = node.func.id
            if fname.startswith("_"):
                raise ExpressionSecurityError(f"Function names starting with '_' are forbidden: {fname!r}")
            return _convert_call(fname, node.args, depth)

        raise ExpressionSecurityError(f"Disallowed syntax construct in payoff expression: {type(node).__name__}")

    def _str_arg(arg: ast.AST, label: str) -> str:
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            return _text(arg.value, label)
        raise ExpressionValidationError(f"{label} must be a string literal")

    def _int_arg(arg: ast.AST, label: str) -> int:
        if isinstance(arg, ast.UnaryOp) and isinstance(arg.op, ast.USub) and isinstance(arg.operand, ast.Constant):
            if isinstance(arg.operand.value, int) and not isinstance(arg.operand.value, bool):
                return -arg.operand.value
        if isinstance(arg, ast.Constant) and isinstance(arg.value, int) and not isinstance(arg.value, bool):
            return arg.value
        raise ExpressionValidationError(f"{label} must be an integer literal")

    def _convert_call(fname: str, args: list[ast.expr], depth: int) -> ExpressionNode:
        if fname == "obs":
            if len(args) not in (1, 2):
                raise ExpressionValidationError("obs() expects 1 or 2 arguments: obs(reference[, unit])")
            return ObservableValue(_str_arg(args[0], "reference"), _str_arg(args[1], "unit") if len(args) == 2 else None)
        if fname == "param":
            if len(args) not in (1, 2):
                raise ExpressionValidationError("param() expects 1 or 2 arguments: param(name[, unit])")
            return ContractParameter(_str_arg(args[0], "name"), _str_arg(args[1], "unit") if len(args) == 2 else None)
        if fname == "state":
            if len(args) not in (1, 2):
                raise ExpressionValidationError("state() expects 1 or 2 arguments: state(name[, unit])")
            return StateVariable(_str_arg(args[0], "name"), _str_arg(args[1], "unit") if len(args) == 2 else None)
        if fname == "ref":
            if len(args) != 1:
                raise ExpressionValidationError("ref() expects exactly 1 argument: ref(reference_id)")
            return ExpressionReference(_str_arg(args[0], "reference_id"))
        if fname == "terminal":
            if len(args) not in (1, 2):
                raise ExpressionValidationError("terminal() expects 1 or 2 arguments")
            return TerminalObservation(
                _str_arg(args[0], "reference"), expected_unit=_str_arg(args[1], "unit") if len(args) == 2 else None
            )
        if fname == "historical":
            if len(args) not in (1, 2):
                raise ExpressionValidationError("historical() expects 1 or 2 arguments: historical(ref[, offset])")
            return HistoricalObservation(
                _str_arg(args[0], "reference"), offset=_int_arg(args[1], "offset") if len(args) == 2 else 0
            )
        if fname == "path_max":
            if len(args) not in (1, 2):
                raise ExpressionValidationError("path_max() expects 1 or 2 arguments")
            return PathMaximum(_str_arg(args[0], "reference"), _str_arg(args[1], "unit") if len(args) == 2 else None)
        if fname == "path_min":
            if len(args) not in (1, 2):
                raise ExpressionValidationError("path_min() expects 1 or 2 arguments")
            return PathMinimum(_str_arg(args[0], "reference"), _str_arg(args[1], "unit") if len(args) == 2 else None)
        if fname == "obs_count":
            if len(args) != 1:
                raise ExpressionValidationError("obs_count() expects exactly 1 argument")
            return ObservationCount(_str_arg(args[0], "reference"))
        if fname == "convert_unit":
            if len(args) != 2:
                raise ExpressionValidationError("convert_unit() expects 2 arguments: convert_unit(expr, target_unit)")
            return QuantityConversion(_convert(args[0], depth + 1), _str_arg(args[1], "target_unit"))
        if fname == "convert_ccy":
            if len(args) != 3:
                raise ExpressionValidationError(
                    "convert_ccy() expects 3 arguments: convert_ccy(expr, target_currency, fx_ref_or_expr)"
                )
            operand = _convert(args[0], depth + 1)
            ccy = _str_arg(args[1], "target_currency")
            if isinstance(args[2], ast.Constant) and isinstance(args[2].value, str):
                return CurrencyConversion(operand, target_currency=ccy, fx_reference=_str_arg(args[2], "fx_reference"))
            return CurrencyConversion(operand, target_currency=ccy, fx_rate=_convert(args[2], depth + 1))
        if fname == "round":
            if len(args) not in (2, 3):
                raise ExpressionValidationError("round() expects 2 or 3 arguments: round(expr, decimals[, mode])")
            operand = _convert(args[0], depth + 1)
            decs = _int_arg(args[1], "decimals")
            mode = RoundingMode(_str_arg(args[2], "rounding_mode")) if len(args) == 3 else RoundingMode.HALF_EVEN
            return Round(operand, decimals=decs, rounding_mode=mode)

        conv_args = tuple(_convert(a, depth + 1) for a in args)
        if fname == "min":
            return Minimum(conv_args)
        if fname == "max":
            if len(conv_args) == 2:
                a0, a1 = conv_args
                if isinstance(a1, Constant) and a1.is_numeric and a1.value.value == Decimal("0") and a1.value.unit == "1":
                    return PositivePart(a0)
                if isinstance(a0, Constant) and a0.is_numeric and a0.value.value == Decimal("0") and a0.value.unit == "1":
                    return PositivePart(a1)
            return Maximum(conv_args)
        if fname == "abs":
            if len(conv_args) != 1:
                raise ExpressionValidationError("abs() expects exactly 1 argument")
            return Absolute(conv_args[0])
        if fname in ("positive_part", "pos"):
            if len(conv_args) != 1:
                raise ExpressionValidationError(f"{fname}() expects exactly 1 argument")
            return PositivePart(conv_args[0])
        if fname in ("negative_part", "neg"):
            if len(conv_args) != 1:
                raise ExpressionValidationError(f"{fname}() expects exactly 1 argument")
            return NegativePart(conv_args[0])
        if fname == "sum":
            return Sum(conv_args)
        if fname == "prod":
            return Product(conv_args)
        if fname == "mean":
            return ArithmeticMean(conv_args)

        # Fallback: registered allowlisted function
        if not fn_reg.has(fname):
            raise ExpressionSecurityError(f"Unregistered / disallowed function call {fname!r}")
        spec = fn_reg.get(fname)
        spec.validate_arity(len(conv_args))
        return RegisteredFunction(fname, conv_args)

    result = _convert(tree, 1)
    if expression_depth(result) > lim.max_depth:
        raise ExpressionSecurityError(f"Expression depth exceeds limit ({lim.max_depth})")
    if expression_node_count(result) > lim.max_nodes:
        raise ExpressionSecurityError(f"Expression node count exceeds limit ({lim.max_nodes})")
    return result


def from_declarative_expression(
    decl_expr: DeclarativeExpression,
    *,
    observable_names: Collection[str] = (),
    parameter_names: Collection[str] = (),
) -> ExpressionNode:
    """Bridge an ``observables.derived.expression.DeclarativeExpression`` into a payoff :class:`ExpressionNode`."""
    if not isinstance(decl_expr, DeclarativeExpression):
        raise TypeError(f"Expected DeclarativeExpression (got {type(decl_expr).__name__})")
    return parse_expression(
        decl_expr,
        observable_names=observable_names,
        parameter_names=parameter_names,
    )

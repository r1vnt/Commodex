"""Static type inference verifying numeric vs boolean consistency across payoff expression ASTs (Section 6.5)."""

from __future__ import annotations

from collections.abc import Mapping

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
from .base import ExpressionCycleError, ExpressionNode, ExpressionTypeError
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
from .piecewise import Piecewise
from .quantities import QuantityConversion
from .references import ExpressionReference
from .state import StateVariable
from .temporal import HistoricalObservation, TerminalObservation
from .types import ExpressionTypeInfo, ExpressionValueType
from .variables import ContractParameter, ObservableValue, Variable

__all__ = ("infer_expression_type",)


def infer_expression_type(
    expr: ExpressionNode,
    *,
    function_registry: FunctionRegistry | None = None,
    reference_registry: Mapping[str, ExpressionNode] | None = None,
) -> ExpressionTypeInfo:
    """Statically infer :class:`ExpressionTypeInfo` (NUMERIC vs BOOLEAN), raising :class:`ExpressionTypeError` on mismatch."""
    if not isinstance(expr, ExpressionNode):
        raise TypeError(f"Expected ExpressionNode (got {type(expr).__name__})")

    fn_reg = function_registry or DEFAULT_FUNCTION_REGISTRY
    ref_reg = reference_registry or {}

    def _infer(node: ExpressionNode, ref_stack: tuple[str, ...]) -> ExpressionTypeInfo:
        if isinstance(node, Constant):
            vtype = ExpressionValueType.BOOLEAN if node.is_boolean else ExpressionValueType.NUMERIC
            return ExpressionTypeInfo(value_type=vtype, is_constant=True)

        if isinstance(
            node,
            (
                Variable,
                ObservableValue,
                ContractParameter,
                StateVariable,
                TerminalObservation,
                HistoricalObservation,
                PathMaximum,
                PathMinimum,
                ObservationCount,
            ),
        ):
            return ExpressionTypeInfo(value_type=ExpressionValueType.NUMERIC, is_constant=False)

        if isinstance(node, ExpressionReference):
            if node.reference_id in ref_stack:
                chain = " -> ".join((*ref_stack, node.reference_id))
                raise ExpressionCycleError(f"Cyclic expression reference during type inference: {chain}")
            if node.reference_id in ref_reg:
                return _infer(ref_reg[node.reference_id], (*ref_stack, node.reference_id))
            return ExpressionTypeInfo(value_type=ExpressionValueType.UNKNOWN, is_constant=False)

        if isinstance(node, (Add, Subtract, Multiply, Divide, Power)):
            left_info = _infer(node.children()[0], ref_stack)
            right_info = _infer(node.children()[1], ref_stack)
            _require_numeric(left_info, node)
            _require_numeric(right_info, node)
            return ExpressionTypeInfo(
                value_type=ExpressionValueType.NUMERIC,
                is_constant=(left_info.is_constant and right_info.is_constant),
            )

        if isinstance(node, (Negate, PositivePart, NegativePart, Absolute, Round, QuantityConversion)):
            child_info = _infer(node.operand, ref_stack)
            _require_numeric(child_info, node)
            return ExpressionTypeInfo(value_type=ExpressionValueType.NUMERIC, is_constant=child_info.is_constant)

        if isinstance(node, CurrencyConversion):
            op_info = _infer(node.operand, ref_stack)
            _require_numeric(op_info, node)
            is_const = op_info.is_constant and node.fx_reference is None
            if node.fx_rate is not None:
                fx_info = _infer(node.fx_rate, ref_stack)
                _require_numeric(fx_info, node)
                is_const = is_const and fx_info.is_constant
            return ExpressionTypeInfo(value_type=ExpressionValueType.NUMERIC, is_constant=is_const)

        if isinstance(node, (Minimum, Maximum, Sum, Product, ArithmeticMean)):
            infos = [_infer(op, ref_stack) for op in node.operands]
            for info in infos:
                _require_numeric(info, node)
            return ExpressionTypeInfo(
                value_type=ExpressionValueType.NUMERIC,
                is_constant=all(i.is_constant for i in infos),
            )

        if isinstance(node, WeightedMean):
            v_infos = [_infer(v, ref_stack) for v in node.values]
            w_infos = [_infer(w, ref_stack) for w in node.weights]
            for info in v_infos + w_infos:
                _require_numeric(info, node)
            return ExpressionTypeInfo(
                value_type=ExpressionValueType.NUMERIC,
                is_constant=all(i.is_constant for i in v_infos + w_infos),
            )

        if isinstance(node, (GreaterThan, GreaterThanOrEqual, LessThan, LessThanOrEqual)):
            l_info = _infer(node.left, ref_stack)
            r_info = _infer(node.right, ref_stack)
            _require_numeric(l_info, node)
            _require_numeric(r_info, node)
            return ExpressionTypeInfo(
                value_type=ExpressionValueType.BOOLEAN,
                is_constant=(l_info.is_constant and r_info.is_constant),
            )

        if isinstance(node, (Equal, NotEqual)):
            l_info = _infer(node.left, ref_stack)
            r_info = _infer(node.right, ref_stack)
            if (
                l_info.value_type is not ExpressionValueType.UNKNOWN
                and r_info.value_type is not ExpressionValueType.UNKNOWN
                and l_info.value_type is not r_info.value_type
            ):
                raise ExpressionTypeError(
                    f"{type(node).__name__} cannot compare {l_info.value_type.value} with {r_info.value_type.value}"
                )
            return ExpressionTypeInfo(
                value_type=ExpressionValueType.BOOLEAN,
                is_constant=(l_info.is_constant and r_info.is_constant),
            )

        if isinstance(node, (And, Or)):
            infos = [_infer(op, ref_stack) for op in node.operands]
            for info in infos:
                _require_boolean(info, node)
            return ExpressionTypeInfo(
                value_type=ExpressionValueType.BOOLEAN,
                is_constant=all(i.is_constant for i in infos),
            )

        if isinstance(node, Not):
            info = _infer(node.operand, ref_stack)
            _require_boolean(info, node)
            return ExpressionTypeInfo(value_type=ExpressionValueType.BOOLEAN, is_constant=info.is_constant)

        if isinstance(node, IfElse):
            cond_info = _infer(node.condition, ref_stack)
            _require_boolean(cond_info, node)
            t_info = _infer(node.if_true, ref_stack)
            f_info = _infer(node.if_false, ref_stack)
            branch_type = _unify_types(t_info.value_type, f_info.value_type, node)
            return ExpressionTypeInfo(
                value_type=branch_type,
                is_constant=(cond_info.is_constant and t_info.is_constant and f_info.is_constant),
            )

        if isinstance(node, Piecewise):
            branch_type = ExpressionValueType.UNKNOWN
            is_const = True
            for case in node.cases:
                c_info = _infer(case.condition, ref_stack)
                _require_boolean(c_info, node)
                e_info = _infer(case.expression, ref_stack)
                branch_type = _unify_types(branch_type, e_info.value_type, node)
                is_const = is_const and c_info.is_constant and e_info.is_constant
            if node.default is not None:
                d_info = _infer(node.default, ref_stack)
                branch_type = _unify_types(branch_type, d_info.value_type, node)
                is_const = is_const and d_info.is_constant
            return ExpressionTypeInfo(value_type=branch_type, is_constant=is_const)

        if isinstance(node, RegisteredFunction):
            spec = fn_reg.get(node.name)
            spec.validate_arity(len(node.arguments))
            arg_infos = [_infer(a, ref_stack) for a in node.arguments]
            return ExpressionTypeInfo(
                value_type=spec.return_type,
                is_constant=all(i.is_constant for i in arg_infos),
            )

        raise ExpressionTypeError(f"Unsupported expression node {type(node).__name__}")

    return _infer(expr, ())


def _require_numeric(info: ExpressionTypeInfo, parent: ExpressionNode) -> None:
    if info.value_type not in (ExpressionValueType.NUMERIC, ExpressionValueType.UNKNOWN):
        raise ExpressionTypeError(
            f"{type(parent).__name__} requires numeric operands (got {info.value_type.value})"
        )


def _require_boolean(info: ExpressionTypeInfo, parent: ExpressionNode) -> None:
    if info.value_type not in (ExpressionValueType.BOOLEAN, ExpressionValueType.UNKNOWN):
        raise ExpressionTypeError(
            f"{type(parent).__name__} requires boolean operands (got {info.value_type.value})"
        )


def _unify_types(
    left: ExpressionValueType,
    right: ExpressionValueType,
    parent: ExpressionNode,
) -> ExpressionValueType:
    if left is ExpressionValueType.UNKNOWN:
        return right
    if right is ExpressionValueType.UNKNOWN:
        return left
    if left is not right:
        raise ExpressionTypeError(
            f"{type(parent).__name__} branches have incompatible types: {left.value} vs {right.value}"
        )
    return left

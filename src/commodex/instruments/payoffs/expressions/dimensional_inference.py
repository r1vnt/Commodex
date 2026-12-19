"""Static unit & dimensional inference built on Core Units via payoffs.primitives.dimensional (Section 6.5)."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal

from ..primitives.dimensional import (
    are_units_compatible,
    divide_dimensional,
    is_dimensionless_unit,
    multiply_dimensional,
    power_dimensional,
)
from ..primitives.types import DimensionalError, DimensionalValue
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
from .base import ExpressionCycleError, ExpressionNode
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
from .types import DimensionInferenceResult
from .variables import ContractParameter, ObservableValue, Variable

__all__ = ("infer_expression_dimensions",)


def _combine_mul(u1: str | None, u2: str | None) -> str | None:
    if u1 is None or u2 is None:
        return None
    return multiply_dimensional(DimensionalValue(Decimal("1"), u1), DimensionalValue(Decimal("1"), u2)).unit


def _combine_div(u1: str | None, u2: str | None) -> str | None:
    if u1 is None or u2 is None:
        return None
    return divide_dimensional(DimensionalValue(Decimal("1"), u1), DimensionalValue(Decimal("1"), u2)).unit


def infer_expression_dimensions(
    expr: ExpressionNode,
    *,
    variable_units: Mapping[str, str] | None = None,
    observable_units: Mapping[str, str] | None = None,
    parameter_units: Mapping[str, str] | None = None,
    state_units: Mapping[str, str] | None = None,
    function_registry: FunctionRegistry | None = None,
    reference_registry: Mapping[str, ExpressionNode] | None = None,
) -> DimensionInferenceResult:
    """Propagate Core Units dimensions across ``expr`` and report any static dimensional incompatibilities."""
    if not isinstance(expr, ExpressionNode):
        raise TypeError(f"Expected ExpressionNode (got {type(expr).__name__})")

    var_u = variable_units or {}
    obs_u = observable_units or {}
    param_u = parameter_units or {}
    st_u = state_units or {}
    fn_reg = function_registry or DEFAULT_FUNCTION_REGISTRY
    ref_reg = reference_registry or {}

    issues: list[str] = []

    def _infer(node: ExpressionNode, ref_stack: tuple[str, ...]) -> str | None:
        if isinstance(node, Constant):
            if node.is_numeric:
                assert isinstance(node.value, DimensionalValue)
                return node.value.unit
            return None

        if isinstance(node, Variable):
            return node.expected_unit or var_u.get(node.name)

        if isinstance(node, (ObservableValue, TerminalObservation, HistoricalObservation, PathMaximum, PathMinimum)):
            return node.expected_unit or obs_u.get(node.reference)

        if isinstance(node, ObservationCount):
            return "1"

        if isinstance(node, ContractParameter):
            return node.expected_unit or param_u.get(node.name)

        if isinstance(node, StateVariable):
            return node.expected_unit or st_u.get(node.name)

        if isinstance(node, ExpressionReference):
            if node.reference_id in ref_stack:
                chain = " -> ".join((*ref_stack, node.reference_id))
                raise ExpressionCycleError(f"Cyclic expression reference during dimensional inference: {chain}")
            if node.reference_id in ref_reg:
                return _infer(ref_reg[node.reference_id], (*ref_stack, node.reference_id))
            return None

        if isinstance(node, (Negate, PositivePart, NegativePart, Absolute, Round)):
            return _infer(node.operand, ref_stack)

        if isinstance(node, QuantityConversion):
            src_u = _infer(node.operand, ref_stack)
            if src_u is not None and not are_units_compatible(src_u, node.target_unit):
                issues.append(
                    f"QuantityConversion cannot convert incompatible unit {src_u!r} to {node.target_unit!r}"
                )
            return node.target_unit

        if isinstance(node, CurrencyConversion):
            src_u = _infer(node.operand, ref_stack)
            if node.fx_rate is not None:
                _infer(node.fx_rate, ref_stack)
            if src_u is None:
                return node.target_currency
            # Replace source currency component with target currency when expressible
            from ....core.units import registry as unit_registry

            u_obj = unit_registry.parse_unit(src_u)
            dim_map = dict(u_obj.dimensionality)
            ccy_dims = [k for k in dim_map if k.startswith("[currency_") and k.endswith("]")]
            if len(ccy_dims) == 1 and dim_map[ccy_dims[0]] == 1:
                src_ccy = ccy_dims[0][len("[currency_") : -1]
                # Multiply by (target_currency / src_ccy)
                return _combine_mul(src_u, f"{node.target_currency}/{src_ccy}")
            return node.target_currency

        if isinstance(node, (Add, Subtract)):
            lu = _infer(node.left, ref_stack)
            ru = _infer(node.right, ref_stack)
            return _require_compatible(lu, ru, type(node).__name__, issues)

        if isinstance(node, Multiply):
            return _combine_mul(_infer(node.left, ref_stack), _infer(node.right, ref_stack))

        if isinstance(node, Divide):
            return _combine_div(_infer(node.left, ref_stack), _infer(node.right, ref_stack))

        if isinstance(node, Power):
            bu = _infer(node.base, ref_stack)
            eu = _infer(node.exponent, ref_stack)
            if eu is not None and not is_dimensionless_unit(eu):
                issues.append(f"Power exponent must be dimensionless (got {eu!r})")
            if bu is None:
                return None
            if is_dimensionless_unit(bu):
                return "1"
            if isinstance(node.exponent, Constant) and node.exponent.is_numeric:
                assert isinstance(node.exponent.value, DimensionalValue)
                try:
                    return power_dimensional(DimensionalValue(Decimal("1"), bu), node.exponent.value).unit
                except DimensionalError as exc:
                    issues.append(str(exc))
                    return None
            return None

        if isinstance(node, (Minimum, Maximum, Sum, ArithmeticMean)):
            units = [_infer(op, ref_stack) for op in node.operands]
            acc: str | None = None
            for u in units:
                acc = _require_compatible(acc, u, type(node).__name__, issues)
            return acc

        if isinstance(node, Product):
            units = [_infer(op, ref_stack) for op in node.operands]
            acc = units[0]
            for u in units[1:]:
                acc = _combine_mul(acc, u)
            return acc

        if isinstance(node, WeightedMean):
            val_units = [_infer(v, ref_stack) for v in node.values]
            wt_units = [_infer(w, ref_stack) for w in node.weights]
            v_acc: str | None = None
            for vu in val_units:
                v_acc = _require_compatible(v_acc, vu, "WeightedMean.values", issues)
            w_acc: str | None = None
            for wu in wt_units:
                w_acc = _require_compatible(w_acc, wu, "WeightedMean.weights", issues)
            return v_acc

        if isinstance(node, (GreaterThan, GreaterThanOrEqual, LessThan, LessThanOrEqual, Equal, NotEqual)):
            lu = _infer(node.left, ref_stack)
            ru = _infer(node.right, ref_stack)
            _require_compatible(lu, ru, type(node).__name__, issues)
            return None

        if isinstance(node, (And, Or, Not)):
            for child in node.children():
                _infer(child, ref_stack)
            return None

        if isinstance(node, IfElse):
            _infer(node.condition, ref_stack)
            tu = _infer(node.if_true, ref_stack)
            fu = _infer(node.if_false, ref_stack)
            return _require_compatible(tu, fu, "IfElse", issues)

        if isinstance(node, Piecewise):
            acc = None
            for case in node.cases:
                _infer(case.condition, ref_stack)
                acc = _require_compatible(acc, _infer(case.expression, ref_stack), "Piecewise", issues)
            if node.default is not None:
                acc = _require_compatible(acc, _infer(node.default, ref_stack), "Piecewise", issues)
            return acc

        if isinstance(node, RegisteredFunction):
            arg_units = [_infer(a, ref_stack) for a in node.arguments]
            if fn_reg.has(node.name):
                spec = fn_reg.get(node.name)
                if spec.requires_dimensionless:
                    for au in arg_units:
                        if au is not None and not is_dimensionless_unit(au):
                            issues.append(f"Function {node.name!r} requires a dimensionless argument (got {au!r})")
                    return "1"
                if spec.preserves_first_arg_unit and arg_units:
                    if node.name in ("min", "max", "cap", "floor", "clamp"):
                        acc = None
                        for au in arg_units:
                            acc = _require_compatible(acc, au, f"function:{node.name}", issues)
                        return acc
                    return arg_units[0]
            return None

        return None

    inferred_unit = _infer(expr, ())
    is_dimless = is_dimensionless_unit(inferred_unit) if inferred_unit is not None else None
    return DimensionInferenceResult(
        unit=inferred_unit,
        is_dimensionless=is_dimless,
        is_compatible=(len(issues) == 0),
        issues=tuple(issues),
    )


def _require_compatible(
    left_unit: str | None,
    right_unit: str | None,
    context_name: str,
    issues: list[str],
) -> str | None:
    if left_unit is None:
        return right_unit
    if right_unit is None:
        return left_unit
    if not are_units_compatible(left_unit, right_unit):
        issues.append(
            f"Incompatible dimensions in {context_name}: {left_unit!r} vs {right_unit!r}"
        )
    return left_unit

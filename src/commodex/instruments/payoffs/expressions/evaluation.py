"""Deterministic unit-aware full and partial expression evaluators with short-circuit semantics (Section 6.5 & 6.6)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

from ....core.units import registry as unit_registry
from ..primitives.absolute import abs_value
from ..primitives.aggregation import product as prim_product
from ..primitives.aggregation import summation as prim_summation
from ..primitives.arithmetic import add, divide, multiply, negate, subtract
from ..primitives.comparisons import eq, ge, gt, le, lt, ne
from ..primitives.dimensional import convert_dimensional_value, multiply_dimensional
from ..primitives.extrema import maximum, minimum
from ..primitives.logical import logical_not
from ..primitives.negative_part import negative_part
from ..primitives.positive_part import positive_part
from ..primitives.powers import power
from ..primitives.rounding import round_value
from ..primitives.types import (
    BooleanValue,
    DimensionalError,
    DimensionalValue,
    PrimitiveDomainError,
    _exact_decimal,
)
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
from .base import (
    ExpressionCycleError,
    ExpressionEvaluationError,
    ExpressionLimits,
    ExpressionNode,
    ExpressionSecurityError,
    ExpressionTypeError,
)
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
from .nodes import ALLOWED_NODE_CLASSES
from .path import ObservationCount, PathMaximum, PathMinimum
from .piecewise import Piecewise, PiecewiseCase
from .quantities import QuantityConversion
from .references import ExpressionReference
from .state import StateVariable
from .temporal import HistoricalObservation, TerminalObservation
from .types import (
    ExpressionDependency,
    ExpressionDependencyKind,
    ExpressionEvaluationResult,
    ExpressionEvaluationStatus,
)
from .variables import ContractParameter, ObservableValue, Variable
from .walking import expression_depth, expression_node_count

__all__ = (
    "evaluate_expression",
    "partially_evaluate_expression",
)

_UNRESOLVED = object()


def _coerce_value(raw: Any, expected_unit: str | None, label: str) -> DimensionalValue | BooleanValue:
    if isinstance(raw, BooleanValue):
        return raw
    if isinstance(raw, bool):
        return BooleanValue(raw)
    if isinstance(raw, DimensionalValue):
        dv = raw
    elif hasattr(raw, "value") and hasattr(raw, "unit") and not isinstance(raw, (Decimal, int, str)):
        dv = DimensionalValue(_exact_decimal(raw.value, label), unit=raw.unit or "1")
    else:
        dv = DimensionalValue(_exact_decimal(raw, label), unit=expected_unit or "1")
    if expected_unit is not None and dv.unit != expected_unit:
        dv = convert_dimensional_value(dv, expected_unit)
    return dv


def _coerce_series(raw_series: Any, expected_unit: str | None, label: str) -> tuple[DimensionalValue, ...]:
    if hasattr(raw_series, "points"):
        raw_items = raw_series.points
    elif hasattr(raw_series, "observations"):
        raw_items = raw_series.observations
    elif isinstance(raw_series, Sequence) and not isinstance(raw_series, (str, bytes)):
        raw_items = raw_series
    else:
        raise ExpressionEvaluationError(f"Path/series for {label!r} must be a sequence or observation path")
    out: list[DimensionalValue] = []
    for idx, item in enumerate(raw_items):
        val = _coerce_value(item, expected_unit, f"{label}[{idx}]")
        if not isinstance(val, DimensionalValue):
            raise ExpressionTypeError(f"Path entry {label}[{idx}] must be numeric")
        out.append(val)
    return tuple(out)


def _apply_currency_conversion(
    val: DimensionalValue,
    fx: DimensionalValue,
    target_currency: str,
) -> DimensionalValue:
    """Convert ``val``'s currency component to ``target_currency`` via explicit FX rate ``fx``."""
    u_obj = unit_registry.parse_unit(val.unit)
    dim_map = dict(u_obj.dimensionality)
    ccy_dims = [k for k in dim_map if k.startswith("[currency_") and k.endswith("]")]
    if len(ccy_dims) != 1 or dim_map[ccy_dims[0]] != 1:
        raise DimensionalError(
            f"CurrencyConversion requires an operand with exactly one numerator currency dimension (got {val.unit!r})"
        )
    src_ccy = ccy_dims[0][len("[currency_") : -1]
    if src_ccy == target_currency:
        return val

    if fx.is_dimensionless:
        fx_dim = DimensionalValue(fx.value, unit=f"{target_currency}/{src_ccy}")
    else:
        # Verify fx has dimensionality target_currency / src_ccy
        expected_fx_unit = f"{target_currency}/{src_ccy}"
        fx_dim = convert_dimensional_value(fx, expected_fx_unit)

    return multiply_dimensional(val, fx_dim)


class _EvalRuntime:
    def __init__(
        self,
        *,
        context: Any,
        parameters: Mapping[str, Any] | None,
        observations: Mapping[str, Any] | None,
        state: Mapping[str, Any] | None,
        variables: Mapping[str, Any] | None,
        paths: Mapping[str, Any] | None,
        fx_rates: Mapping[str, Any] | None,
        function_registry: FunctionRegistry,
        reference_registry: Mapping[str, ExpressionNode],
        partial: bool,
    ) -> None:
        self.context = context
        self.parameters = parameters or {}
        self.observations = observations or {}
        self.state = state or {}
        self.variables = variables or {}
        self.paths = paths or {}
        self.fx_rates = fx_rates or {}
        self.fn_reg = function_registry
        self.ref_reg = reference_registry
        self.partial = partial
        self.resolved_deps: list[ExpressionDependency] = []
        self.unresolved_deps: list[ExpressionDependency] = []
        self.rounding_stages_applied: int = 0

    def _record_resolved(self, dep: ExpressionDependency) -> None:
        if dep not in self.resolved_deps:
            self.resolved_deps.append(dep)

    def _record_unresolved(self, dep: ExpressionDependency) -> None:
        if dep not in self.unresolved_deps:
            self.unresolved_deps.append(dep)

    def _lookup_context_obs(self, ref: str) -> tuple[Any, bool]:
        if self.context is None:
            return None, False
        if isinstance(self.context, Mapping):
            if ref in self.context and self.context[ref] is not None:
                return self.context[ref], True
            return None, False
        if hasattr(self.context, "get_observation_value") and callable(self.context.get_observation_value):
            val, ok, _ = self.context.get_observation_value(ref)
            if ok:
                return val, True
        return None, False

    def _lookup_context_param(self, name: str) -> tuple[Any, bool]:
        if self.context is None:
            return None, False
        if isinstance(self.context, Mapping):
            if name in self.context and self.context[name] is not None:
                return self.context[name], True
            return None, False
        params = getattr(self.context, "contractual_parameters", None)
        if params is not None:
            val = params.get(name, None)
            if val is not None:
                return val, True
        return None, False

    def _lookup_context_state(self, name: str) -> tuple[Any, bool]:
        if self.context is None:
            return None, False
        if isinstance(self.context, Mapping):
            if name in self.context and self.context[name] is not None:
                return self.context[name], True
            return None, False
        st = getattr(self.context, "contractual_state", None)
        if st is not None:
            if name in st.values and st.values[name] is not None:
                return st.values[name], True
            if name in ("cumulative_quantity", "inventory_level", "exercise_count", "barrier_triggered", "step_index"):
                attr = getattr(st, name, None)
                if attr is not None:
                    return attr, True
            if name in st.metadata and st.metadata[name] is not None:
                return st.metadata[name], True
        return None, False

    def _resolve_observable(self, ref: str, expected_unit: str | None) -> Any:
        dep = ExpressionDependency(ExpressionDependencyKind.OBSERVABLE, ref, expected_unit)
        if ref in self.observations and self.observations[ref] is not None:
            self._record_resolved(dep)
            return _coerce_value(self.observations[ref], expected_unit, ref)
        val, ok = self._lookup_context_obs(ref)
        if ok:
            self._record_resolved(dep)
            return _coerce_value(val, expected_unit, ref)
        self._record_unresolved(dep)
        if self.partial:
            return _UNRESOLVED
        raise ExpressionEvaluationError(f"Unresolved required observable {ref!r}")

    def _resolve_parameter(self, name: str, expected_unit: str | None) -> Any:
        dep = ExpressionDependency(ExpressionDependencyKind.PARAMETER, name, expected_unit)
        if name in self.parameters and self.parameters[name] is not None:
            self._record_resolved(dep)
            return _coerce_value(self.parameters[name], expected_unit, name)
        val, ok = self._lookup_context_param(name)
        if ok:
            self._record_resolved(dep)
            return _coerce_value(val, expected_unit, name)
        self._record_unresolved(dep)
        if self.partial:
            return _UNRESOLVED
        raise ExpressionEvaluationError(f"Unresolved required contract parameter {name!r}")

    def _resolve_state(self, name: str, expected_unit: str | None) -> Any:
        dep = ExpressionDependency(ExpressionDependencyKind.STATE, name, expected_unit)
        if name in self.state and self.state[name] is not None:
            self._record_resolved(dep)
            return _coerce_value(self.state[name], expected_unit, name)
        val, ok = self._lookup_context_state(name)
        if ok:
            self._record_resolved(dep)
            return _coerce_value(val, expected_unit, name)
        self._record_unresolved(dep)
        if self.partial:
            return _UNRESOLVED
        raise ExpressionEvaluationError(f"Unresolved required state variable {name!r}")

    def _resolve_variable(self, name: str, expected_unit: str | None) -> Any:
        dep = ExpressionDependency(ExpressionDependencyKind.VARIABLE, name, expected_unit)
        for src in (self.variables, self.observations, self.parameters, self.state):
            if name in src and src[name] is not None:
                self._record_resolved(dep)
                return _coerce_value(src[name], expected_unit, name)
        for lookup in (self._lookup_context_obs, self._lookup_context_param, self._lookup_context_state):
            val, ok = lookup(name)
            if ok:
                self._record_resolved(dep)
                return _coerce_value(val, expected_unit, name)
        self._record_unresolved(dep)
        if self.partial:
            return _UNRESOLVED
        raise ExpressionEvaluationError(f"Unresolved required variable {name!r}")

    def _resolve_path(self, ref: str, expected_unit: str | None) -> tuple[DimensionalValue, ...] | Any:
        dep = ExpressionDependency(ExpressionDependencyKind.OBSERVABLE, ref, expected_unit, "path")
        raw = self.paths.get(ref)
        if raw is None and ref in self.observations:
            cand = self.observations[ref]
            if isinstance(cand, Sequence) and not isinstance(cand, (str, bytes)):
                raw = cand
        if raw is None:
            val, ok = self._lookup_context_obs(ref)
            if ok and (isinstance(val, Sequence) and not isinstance(val, (str, bytes)) or hasattr(val, "points")):
                raw = val
        if raw is None:
            self._record_unresolved(dep)
            if self.partial:
                return _UNRESOLVED
            raise ExpressionEvaluationError(f"Unresolved required observation path {ref!r}")
        self._record_resolved(dep)
        return _coerce_series(raw, expected_unit, ref)

    def _resolve_fx(self, fx_ref: str, target_currency: str) -> Any:
        dep = ExpressionDependency(ExpressionDependencyKind.FX, fx_ref, detail=target_currency)
        for src in (self.fx_rates, self.observations, self.parameters):
            if fx_ref in src and src[fx_ref] is not None:
                self._record_resolved(dep)
                val = _coerce_value(src[fx_ref], None, fx_ref)
                if not isinstance(val, DimensionalValue):
                    raise ExpressionTypeError(f"FX rate {fx_ref!r} must be numeric")
                return val
        val, ok = self._lookup_context_obs(fx_ref)
        if ok:
            self._record_resolved(dep)
            dv = _coerce_value(val, None, fx_ref)
            if not isinstance(dv, DimensionalValue):
                raise ExpressionTypeError(f"FX rate {fx_ref!r} must be numeric")
            return dv
        self._record_unresolved(dep)
        if self.partial:
            return _UNRESOLVED
        raise ExpressionEvaluationError(f"Unresolved required FX reference {fx_ref!r}")

    def eval_node(self, node: ExpressionNode, ref_stack: tuple[str, ...]) -> tuple[Any, ExpressionNode]:
        """Return ``(value_or_UNRESOLVED, residual_expression_node)``."""
        if type(node) not in ALLOWED_NODE_CLASSES:
            raise ExpressionSecurityError(f"Disallowed expression node class: {type(node).__name__}")

        if isinstance(node, Constant):
            return node.value, node

        if isinstance(node, Variable):
            val = self._resolve_variable(node.name, node.expected_unit)
            return val, (Constant(val) if val is not _UNRESOLVED else node)

        if isinstance(node, ObservableValue):
            val = self._resolve_observable(node.reference, node.expected_unit)
            return val, (Constant(val) if val is not _UNRESOLVED else node)

        if isinstance(node, TerminalObservation):
            val = self._resolve_observable(node.reference, node.expected_unit)
            return val, (Constant(val) if val is not _UNRESOLVED else node)

        if isinstance(node, HistoricalObservation):
            series = self._resolve_path(node.reference, node.expected_unit)
            if series is _UNRESOLVED:
                # Fallback to single observation when offset == 0
                if node.offset == 0:
                    single = self._resolve_observable(node.reference, node.expected_unit)
                    if single is not _UNRESOLVED:
                        return single, Constant(single)
                return _UNRESOLVED, node
            idx = len(series) - 1 + node.offset
            if idx < 0 or idx >= len(series):
                raise PrimitiveDomainError(
                    f"HistoricalObservation offset {node.offset} out of bounds for {node.reference!r} (len={len(series)})"
                )
            val = series[idx]
            return val, Constant(val)

        if isinstance(node, PathMaximum):
            series = self._resolve_path(node.reference, node.expected_unit)
            if series is _UNRESOLVED:
                return _UNRESOLVED, node
            val = maximum(*series)
            return val, Constant(val)

        if isinstance(node, PathMinimum):
            series = self._resolve_path(node.reference, node.expected_unit)
            if series is _UNRESOLVED:
                return _UNRESOLVED, node
            val = minimum(*series)
            return val, Constant(val)

        if isinstance(node, ObservationCount):
            series = self._resolve_path(node.reference, None)
            if series is _UNRESOLVED:
                return _UNRESOLVED, node
            val = DimensionalValue(Decimal(len(series)), unit="1")
            return val, Constant(val)

        if isinstance(node, ContractParameter):
            val = self._resolve_parameter(node.name, node.expected_unit)
            return val, (Constant(val) if val is not _UNRESOLVED else node)

        if isinstance(node, StateVariable):
            val = self._resolve_state(node.name, node.expected_unit)
            return val, (Constant(val) if val is not _UNRESOLVED else node)

        if isinstance(node, ExpressionReference):
            ref_id = node.reference_id
            if ref_id in ref_stack:
                chain = " -> ".join((*ref_stack, ref_id))
                raise ExpressionCycleError(f"Cyclic expression reference during evaluation: {chain}")
            dep = ExpressionDependency(ExpressionDependencyKind.REFERENCE, ref_id)
            if ref_id not in self.ref_reg:
                self._record_unresolved(dep)
                if self.partial:
                    return _UNRESOLVED, node
                raise ExpressionEvaluationError(f"Unresolved expression reference {ref_id!r}")
            self._record_resolved(dep)
            return self.eval_node(self.ref_reg[ref_id], (*ref_stack, ref_id))

        # Short-circuit conditional evaluation (Section 6.6)
        if isinstance(node, IfElse):
            cond_val, cond_res = self.eval_node(node.condition, ref_stack)
            if cond_val is _UNRESOLVED:
                _, t_res = self.eval_node(node.if_true, ref_stack)
                _, f_res = self.eval_node(node.if_false, ref_stack)
                return _UNRESOLVED, IfElse(cond_res, t_res, f_res)
            if not isinstance(cond_val, BooleanValue):
                raise ExpressionTypeError("IfElse condition must evaluate to a boolean")
            # Short-circuit: ONLY evaluate the active branch!
            branch = node.if_true if cond_val.value else node.if_false
            return self.eval_node(branch, ref_stack)

        # Short-circuit piecewise evaluation (Section 6.6)
        if isinstance(node, Piecewise):
            remaining_cases: list[PiecewiseCase] = []
            for case in node.cases:
                c_val, c_res = self.eval_node(case.condition, ref_stack)
                if c_val is _UNRESOLVED:
                    _, e_res = self.eval_node(case.expression, ref_stack)
                    remaining_cases.append(PiecewiseCase(c_res, e_res, label=case.label))
                    continue
                if not isinstance(c_val, BooleanValue):
                    raise ExpressionTypeError("Piecewise case condition must evaluate to a boolean")
                if c_val.value:
                    if not remaining_cases:
                        return self.eval_node(case.expression, ref_stack)
                    _, e_res = self.eval_node(case.expression, ref_stack)
                    return _UNRESOLVED, Piecewise(tuple(remaining_cases), default=e_res)
                # False case pruned safely
            if remaining_cases:
                d_res = None
                if node.default is not None:
                    _, d_res = self.eval_node(node.default, ref_stack)
                return _UNRESOLVED, Piecewise(tuple(remaining_cases), default=d_res)
            if node.default is not None:
                return self.eval_node(node.default, ref_stack)
            raise PrimitiveDomainError("No Piecewise case matched and no default expression was provided")

        # Short-circuit logical And / Or (Section 6.6)
        if isinstance(node, And):
            unresolved_ops: list[ExpressionNode] = []
            for op in node.operands:
                v, res = self.eval_node(op, ref_stack)
                if v is _UNRESOLVED:
                    unresolved_ops.append(res)
                    continue
                if not isinstance(v, BooleanValue):
                    raise ExpressionTypeError("And operands must evaluate to boolean")
                if not v.value:
                    return BooleanValue(False), Constant(BooleanValue(False))
            if unresolved_ops:
                return _UNRESOLVED, (unresolved_ops[0] if len(unresolved_ops) == 1 else And(tuple(unresolved_ops)))
            return BooleanValue(True), Constant(BooleanValue(True))

        if isinstance(node, Or):
            unresolved_ops = []
            for op in node.operands:
                v, res = self.eval_node(op, ref_stack)
                if v is _UNRESOLVED:
                    unresolved_ops.append(res)
                    continue
                if not isinstance(v, BooleanValue):
                    raise ExpressionTypeError("Or operands must evaluate to boolean")
                if v.value:
                    return BooleanValue(True), Constant(BooleanValue(True))
            if unresolved_ops:
                return _UNRESOLVED, (unresolved_ops[0] if len(unresolved_ops) == 1 else Or(tuple(unresolved_ops)))
            return BooleanValue(False), Constant(BooleanValue(False))

        if isinstance(node, Not):
            v, res = self.eval_node(node.operand, ref_stack)
            if v is _UNRESOLVED:
                return _UNRESOLVED, Not(res)
            if not isinstance(v, BooleanValue):
                raise ExpressionTypeError("Not operand must evaluate to boolean")
            out = logical_not(v)
            return out, Constant(out)

        # Unary numeric operations
        if isinstance(node, (Negate, PositivePart, NegativePart, Absolute)):
            v, res = self.eval_node(node.operand, ref_stack)
            if v is _UNRESOLVED:
                return _UNRESOLVED, type(node)(res)
            _require_dim(v, type(node).__name__)
            if isinstance(node, Negate):
                out = negate(v)
            elif isinstance(node, PositivePart):
                out = positive_part(v)
            elif isinstance(node, NegativePart):
                out = negative_part(v)
            else:
                out = abs_value(v)
            return out, Constant(out)

        if isinstance(node, Round):
            v, res = self.eval_node(node.operand, ref_stack)
            if v is _UNRESOLVED:
                return _UNRESOLVED, Round(res, decimals=node.decimals, rounding_mode=node.rounding_mode)
            _require_dim(v, "Round")
            self.rounding_stages_applied += 1
            out = round_value(v, decimals=node.decimals, rounding_mode=node.rounding_mode)
            return out, Constant(out)

        if isinstance(node, QuantityConversion):
            v, res = self.eval_node(node.operand, ref_stack)
            if v is _UNRESOLVED:
                return _UNRESOLVED, QuantityConversion(res, target_unit=node.target_unit)
            _require_dim(v, "QuantityConversion")
            out = convert_dimensional_value(v, node.target_unit)
            return out, Constant(out)

        if isinstance(node, CurrencyConversion):
            v, v_res = self.eval_node(node.operand, ref_stack)
            if node.fx_rate is not None:
                fx_val, fx_res = self.eval_node(node.fx_rate, ref_stack)
            else:
                assert node.fx_reference is not None
                fx_val = self._resolve_fx(node.fx_reference, node.target_currency)
                fx_res = Constant(fx_val) if fx_val is not _UNRESOLVED else None

            if v is _UNRESOLVED or fx_val is _UNRESOLVED:
                return _UNRESOLVED, CurrencyConversion(
                    v_res,
                    target_currency=node.target_currency,
                    fx_reference=node.fx_reference if fx_res is None else None,
                    fx_rate=fx_res if node.fx_rate is not None or fx_res is not None else None,
                )
            _require_dim(v, "CurrencyConversion.operand")
            _require_dim(fx_val, "CurrencyConversion.fx_rate")
            out = _apply_currency_conversion(v, fx_val, node.target_currency)
            return out, Constant(out)

        # Binary arithmetic
        if isinstance(node, (Add, Subtract, Multiply, Divide, Power)):
            l_val, l_res = self.eval_node(node.children()[0], ref_stack)
            r_val, r_res = self.eval_node(node.children()[1], ref_stack)
            if l_val is _UNRESOLVED or r_val is _UNRESOLVED:
                return _UNRESOLVED, type(node)(l_res, r_res)
            _require_dim(l_val, type(node).__name__)
            _require_dim(r_val, type(node).__name__)
            if isinstance(node, Add):
                out = add(l_val, r_val)
            elif isinstance(node, Subtract):
                out = subtract(l_val, r_val)
            elif isinstance(node, Multiply):
                out = multiply(l_val, r_val)
            elif isinstance(node, Divide):
                out = divide(l_val, r_val)
            else:
                out = power(l_val, r_val)
            return out, Constant(out)

        # Comparisons
        if isinstance(node, (GreaterThan, GreaterThanOrEqual, LessThan, LessThanOrEqual, Equal, NotEqual)):
            l_val, l_res = self.eval_node(node.left, ref_stack)
            r_val, r_res = self.eval_node(node.right, ref_stack)
            if l_val is _UNRESOLVED or r_val is _UNRESOLVED:
                return _UNRESOLVED, type(node)(l_res, r_res)
            if isinstance(node, (Equal, NotEqual)) and isinstance(l_val, BooleanValue) and isinstance(r_val, BooleanValue):
                res_bool = BooleanValue(l_val.value == r_val.value if isinstance(node, Equal) else l_val.value != r_val.value)
                return res_bool, Constant(res_bool)
            _require_dim(l_val, type(node).__name__)
            _require_dim(r_val, type(node).__name__)
            if isinstance(node, GreaterThan):
                out_b = gt(l_val, r_val)
            elif isinstance(node, GreaterThanOrEqual):
                out_b = ge(l_val, r_val)
            elif isinstance(node, LessThan):
                out_b = lt(l_val, r_val)
            elif isinstance(node, LessThanOrEqual):
                out_b = le(l_val, r_val)
            elif isinstance(node, Equal):
                out_b = eq(l_val, r_val)
            else:
                out_b = ne(l_val, r_val)
            return out_b, Constant(out_b)

        # N-ary extrema & aggregation
        if isinstance(node, (Minimum, Maximum, Sum, Product, ArithmeticMean)):
            eval_results = [self.eval_node(op, ref_stack) for op in node.operands]
            if any(v is _UNRESOLVED for v, _ in eval_results):
                return _UNRESOLVED, type(node)(tuple(res for _, res in eval_results))
            vals = [v for v, _ in eval_results]
            for v in vals:
                _require_dim(v, type(node).__name__)
            if isinstance(node, Minimum):
                out = minimum(*vals)
            elif isinstance(node, Maximum):
                out = maximum(*vals)
            elif isinstance(node, Sum):
                out = prim_summation(vals)
            elif isinstance(node, Product):
                out = prim_product(vals)
            else:
                total = prim_summation(vals)
                out = divide(total, DimensionalValue(Decimal(len(vals)), unit="1"))
            return out, Constant(out)

        if isinstance(node, WeightedMean):
            v_evals = [self.eval_node(v, ref_stack) for v in node.values]
            w_evals = [self.eval_node(w, ref_stack) for w in node.weights]
            if any(v is _UNRESOLVED for v, _ in v_evals) or any(w is _UNRESOLVED for w, _ in w_evals):
                return _UNRESOLVED, WeightedMean(
                    values=tuple(r for _, r in v_evals),
                    weights=tuple(r for _, r in w_evals),
                )
            v_vals = [v for v, _ in v_evals]
            w_vals = [w for w, _ in w_evals]
            for item in v_vals + w_vals:
                _require_dim(item, "WeightedMean")
            weighted_terms = [multiply(w, v) for w, v in zip(w_vals, v_vals)]
            numerator = prim_summation(weighted_terms)
            denominator = prim_summation(w_vals)
            if denominator.value == Decimal("0"):
                raise PrimitiveDomainError("WeightedMean total weight cannot be zero")
            out = divide(numerator, denominator)
            if out.unit != v_vals[0].unit:
                out = convert_dimensional_value(out, v_vals[0].unit)
            return out, Constant(out)

        if isinstance(node, RegisteredFunction):
            spec = self.fn_reg.get(node.name)
            spec.validate_arity(len(node.arguments))
            arg_evals = [self.eval_node(a, ref_stack) for a in node.arguments]
            if any(v is _UNRESOLVED for v, _ in arg_evals):
                return _UNRESOLVED, RegisteredFunction(node.name, tuple(r for _, r in arg_evals))
            out = spec.fn(*(v for v, _ in arg_evals))
            return out, Constant(out)

        raise ExpressionSecurityError(f"Unsupported expression node {type(node).__name__}")


def _require_dim(val: Any, op_name: str) -> None:
    if not isinstance(val, DimensionalValue):
        raise ExpressionTypeError(f"{op_name} requires numeric DimensionalValue operands (got {type(val).__name__})")


def _check_limits(expr: ExpressionNode, limits: ExpressionLimits) -> None:
    if expression_depth(expr) > limits.max_depth:
        raise ExpressionSecurityError(f"Expression depth exceeds limit ({limits.max_depth})")
    if expression_node_count(expr) > limits.max_nodes:
        raise ExpressionSecurityError(f"Expression node count exceeds limit ({limits.max_nodes})")


def evaluate_expression(
    expr: ExpressionNode,
    context: Any = None,
    *,
    parameters: Mapping[str, Any] | None = None,
    observations: Mapping[str, Any] | None = None,
    state: Mapping[str, Any] | None = None,
    variables: Mapping[str, Any] | None = None,
    paths: Mapping[str, Any] | None = None,
    fx_rates: Mapping[str, Any] | None = None,
    function_registry: FunctionRegistry | None = None,
    reference_registry: Mapping[str, ExpressionNode] | None = None,
    limits: ExpressionLimits | None = None,
) -> DimensionalValue | BooleanValue:
    """Deterministically evaluate ``expr`` against ``context`` and explicit value mappings (Section 6.5)."""
    if not isinstance(expr, ExpressionNode):
        raise TypeError(f"Expected ExpressionNode (got {type(expr).__name__})")
    _check_limits(expr, limits or ExpressionLimits())

    runtime = _EvalRuntime(
        context=context,
        parameters=parameters,
        observations=observations,
        state=state,
        variables=variables,
        paths=paths,
        fx_rates=fx_rates,
        function_registry=function_registry or DEFAULT_FUNCTION_REGISTRY,
        reference_registry=reference_registry or {},
        partial=False,
    )
    value, _ = runtime.eval_node(expr, ())
    assert isinstance(value, (DimensionalValue, BooleanValue))
    return value


def partially_evaluate_expression(
    expr: ExpressionNode,
    context: Any = None,
    *,
    parameters: Mapping[str, Any] | None = None,
    observations: Mapping[str, Any] | None = None,
    state: Mapping[str, Any] | None = None,
    variables: Mapping[str, Any] | None = None,
    paths: Mapping[str, Any] | None = None,
    fx_rates: Mapping[str, Any] | None = None,
    function_registry: FunctionRegistry | None = None,
    reference_registry: Mapping[str, ExpressionNode] | None = None,
    limits: ExpressionLimits | None = None,
) -> ExpressionEvaluationResult:
    """Partially evaluate ``expr``, returning a residual AST for unresolved inputs (never coercing missing data to 0)."""
    if not isinstance(expr, ExpressionNode):
        raise TypeError(f"Expected ExpressionNode (got {type(expr).__name__})")
    _check_limits(expr, limits or ExpressionLimits())

    runtime = _EvalRuntime(
        context=context,
        parameters=parameters,
        observations=observations,
        state=state,
        variables=variables,
        paths=paths,
        fx_rates=fx_rates,
        function_registry=function_registry or DEFAULT_FUNCTION_REGISTRY,
        reference_registry=reference_registry or {},
        partial=True,
    )
    value, residual = runtime.eval_node(expr, ())
    if value is not _UNRESOLVED:
        status = ExpressionEvaluationStatus.EVALUATED
        out_val: DimensionalValue | BooleanValue | None = value
        out_res: ExpressionNode | None = None
    elif runtime.resolved_deps:
        status = ExpressionEvaluationStatus.PARTIAL
        out_val = None
        out_res = residual
    else:
        status = ExpressionEvaluationStatus.UNRESOLVED
        out_val = None
        out_res = residual

    return ExpressionEvaluationResult(
        status=status,
        value=out_val,
        residual=out_res,
        resolved_dependencies=tuple(runtime.resolved_deps),
        unresolved_dependencies=tuple(runtime.unresolved_deps),
        rounding_stages_applied=runtime.rounding_stages_applied,
    )

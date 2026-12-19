"""Comprehensive security, structural, type, dimensional, cycle, and domain validation (Section 6.5 & 6.6)."""

from __future__ import annotations

from collections.abc import Mapping

from ..primitives.types import DimensionalError, PrimitiveDomainError, PrimitiveError
from .base import (
    ExpressionCycleError,
    ExpressionError,
    ExpressionLimits,
    ExpressionNode,
    ExpressionSecurityError,
    ExpressionTypeError,
    ExpressionValidationError,
)
from .dependency_graph import detect_expression_cycles, get_expression_dependencies
from .dimensional_inference import infer_expression_dimensions
from .functions import DEFAULT_FUNCTION_REGISTRY, FunctionRegistry, RegisteredFunction
from .nodes import ALLOWED_NODE_CLASSES
from .type_inference import infer_expression_type
from .types import (
    ExpressionDependency,
    ExpressionValidationIssue,
    ExpressionValidationReport,
    ExpressionValueType,
)
from .walking import expression_depth, expression_node_count, walk_expression

__all__ = ("validate_expression",)


def validate_expression(
    expr: ExpressionNode,
    *,
    limits: ExpressionLimits | None = None,
    function_registry: FunctionRegistry | None = None,
    reference_registry: Mapping[str, ExpressionNode] | None = None,
    variable_units: Mapping[str, str] | None = None,
    observable_units: Mapping[str, str] | None = None,
    parameter_units: Mapping[str, str] | None = None,
    state_units: Mapping[str, str] | None = None,
    raise_on_error: bool = False,
) -> ExpressionValidationReport:
    """Validate ``expr`` against all Section 6.6 security, structural, type, dimensional, and domain rules."""
    if not isinstance(expr, ExpressionNode):
        raise TypeError(f"Expected ExpressionNode (got {type(expr).__name__})")

    lim = limits or ExpressionLimits()
    fn_reg = function_registry or DEFAULT_FUNCTION_REGISTRY
    ref_reg = reference_registry or {}
    issues: list[ExpressionValidationIssue] = []

    # 1. Allowlist & arity check across all AST nodes
    depth = expression_depth(expr)
    count = expression_node_count(expr)

    if depth > lim.max_depth:
        issues.append(
            ExpressionValidationIssue(
                code="DEPTH_LIMIT_EXCEEDED",
                message=f"Expression depth {depth} exceeds max_depth {lim.max_depth}",
            )
        )
    if count > lim.max_nodes:
        issues.append(
            ExpressionValidationIssue(
                code="NODE_COUNT_LIMIT_EXCEEDED",
                message=f"Expression node count {count} exceeds max_nodes {lim.max_nodes}",
            )
        )

    for node in walk_expression(expr, order="preorder"):
        if type(node) not in ALLOWED_NODE_CLASSES:
            issues.append(
                ExpressionValidationIssue(
                    code="DISALLOWED_NODE_TYPE",
                    message=f"Node class {type(node).__name__} is not on the expression allowlist",
                    node_type=type(node).__name__,
                )
            )
            continue
        if len(node.children()) > lim.max_arity:
            issues.append(
                ExpressionValidationIssue(
                    code="ARITY_LIMIT_EXCEEDED",
                    message=f"{type(node).__name__} has {len(node.children())} children (limit {lim.max_arity})",
                    node_type=node.node_type,
                    symbolic=node.to_symbolic(),
                )
            )
        if isinstance(node, RegisteredFunction):
            if not fn_reg.has(node.name):
                issues.append(
                    ExpressionValidationIssue(
                        code="UNREGISTERED_FUNCTION",
                        message=f"Function {node.name!r} is not registered in the allowlisted FunctionRegistry",
                        node_type=node.node_type,
                        symbolic=node.to_symbolic(),
                    )
                )
            else:
                spec = fn_reg.get(node.name)
                try:
                    spec.validate_arity(len(node.arguments))
                except ExpressionValidationError as exc:
                    issues.append(
                        ExpressionValidationIssue(
                            code="INVALID_FUNCTION_ARITY",
                            message=str(exc),
                            node_type=node.node_type,
                            symbolic=node.to_symbolic(),
                        )
                    )

    # 2. Cyclic reference detection
    cycles = detect_expression_cycles(expr, ref_reg)
    for cycle in cycles:
        issues.append(
            ExpressionValidationIssue(
                code="CYCLIC_REFERENCE",
                message=f"Cyclic expression reference detected: {' -> '.join(cycle)}",
            )
        )

    deps: tuple[ExpressionDependency, ...] = ()
    if not cycles:
        deps = get_expression_dependencies(expr, reference_registry=ref_reg)

    # 3. Type inference
    inferred_type = ExpressionValueType.UNKNOWN
    if not cycles and not any(i.code in ("DISALLOWED_NODE_TYPE", "UNREGISTERED_FUNCTION", "INVALID_FUNCTION_ARITY") for i in issues):
        try:
            t_info = infer_expression_type(expr, function_registry=fn_reg, reference_registry=ref_reg)
            inferred_type = t_info.value_type
        except (ExpressionTypeError, ExpressionSecurityError, ExpressionCycleError) as exc:
            issues.append(
                ExpressionValidationIssue(
                    code="TYPE_ERROR",
                    message=str(exc),
                )
            )

    # 4. Dimensional inference
    inferred_unit: str | None = None
    if not cycles and not any(i.code == "DISALLOWED_NODE_TYPE" for i in issues):
        dim_res = infer_expression_dimensions(
            expr,
            variable_units=variable_units,
            observable_units=observable_units,
            parameter_units=parameter_units,
            state_units=state_units,
            function_registry=fn_reg,
            reference_registry=ref_reg,
        )
        inferred_unit = dim_res.unit
        for dim_issue in dim_res.issues:
            issues.append(
                ExpressionValidationIssue(
                    code="DIMENSIONAL_ERROR",
                    message=dim_issue,
                )
            )

    # 5. Static numerical domain check on pure constant subtrees (zero external dependencies)
    if not issues:
        from .evaluation import evaluate_expression

        for node in walk_expression(expr, order="postorder"):
            node_deps = get_expression_dependencies(node, reference_registry=ref_reg)
            non_fn_deps = [d for d in node_deps if d.kind.value != "function"]
            if not non_fn_deps:
                try:
                    evaluate_expression(node, function_registry=fn_reg, reference_registry=ref_reg, limits=lim)
                except DimensionalError as exc:
                    issues.append(
                        ExpressionValidationIssue(
                            code="STATIC_DIMENSIONAL_ERROR",
                            message=str(exc),
                            node_type=node.node_type,
                            symbolic=node.to_symbolic(),
                        )
                    )
                    break
                except PrimitiveDomainError as exc:
                    issues.append(
                        ExpressionValidationIssue(
                            code="STATIC_DOMAIN_ERROR",
                            message=str(exc),
                            node_type=node.node_type,
                            symbolic=node.to_symbolic(),
                        )
                    )
                    break
                except (ExpressionError, PrimitiveError) as exc:
                    issues.append(
                        ExpressionValidationIssue(
                            code="STATIC_EVALUATION_ERROR",
                            message=str(exc),
                            node_type=node.node_type,
                            symbolic=node.to_symbolic(),
                        )
                    )
                    break

    report = ExpressionValidationReport(
        is_valid=(len(issues) == 0),
        issues=tuple(issues),
        depth=depth,
        node_count=count,
        inferred_type=inferred_type,
        inferred_unit=inferred_unit,
        dependencies=deps,
    )

    if raise_on_error and not report.is_valid:
        first = report.issues[0]
        if first.code in ("DEPTH_LIMIT_EXCEEDED", "NODE_COUNT_LIMIT_EXCEEDED", "ARITY_LIMIT_EXCEEDED", "DISALLOWED_NODE_TYPE", "UNREGISTERED_FUNCTION"):
            raise ExpressionSecurityError(first.message)
        if first.code == "CYCLIC_REFERENCE":
            raise ExpressionCycleError(first.message)
        if first.code == "TYPE_ERROR":
            raise ExpressionTypeError(first.message)
        if first.code in ("DIMENSIONAL_ERROR", "STATIC_DIMENSIONAL_ERROR"):
            raise DimensionalError(first.message)
        if first.code == "STATIC_DOMAIN_ERROR":
            raise PrimitiveDomainError(first.message)
        raise ExpressionValidationError(first.message)

    return report

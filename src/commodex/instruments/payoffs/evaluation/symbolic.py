"""Symbolic (unevaluated mathematical) payoff evaluation backend (Section 34.1 & 34.3)."""

from __future__ import annotations

from typing import Any

from ..enums import EvaluationMode, EvaluationStatus
from ..expressions.aggregation import ArithmeticMean, Product, Sum, WeightedMean
from ..expressions.arithmetic import (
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
from ..expressions.base import ExpressionNode
from ..expressions.comparisons import (
    Equal,
    GreaterThan,
    GreaterThanOrEqual,
    LessThan,
    LessThanOrEqual,
    NotEqual,
)
from ..expressions.conditional import IfElse
from ..expressions.constants import Constant
from ..expressions.logical import And, Not, Or
from ..expressions.state import StateVariable
from ..expressions.variables import ContractParameter, ObservableValue, Variable
from ..primitives.types import BooleanValue, DimensionalValue
from ..results.base import PayoffResult as StructuredPayoffResult
from ..results.diagnostics import DiagnosticSeverity, PayoffDiagnostic
from ..types import PayoffDefinition, PayoffRequirement
from .base import build_payoff_reference
from .context_resolution import resolve_evaluation_context
from .requirement_resolution import get_required_inputs
from .types import EvaluationBackendKind, EvaluationOptions, EvaluationOutcome

__all__ = (
    "render_expression_symbolic",
    "evaluate_symbolically",
)


def _fmt_const(val: DimensionalValue | BooleanValue) -> str:
    if isinstance(val, BooleanValue):
        return "True" if val.value else "False"
    s = format(val.value.normalize(), "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def render_expression_symbolic(node: ExpressionNode) -> str:
    """Render an :class:`ExpressionNode` AST into a clean canonical human-readable mathematical string."""
    if isinstance(node, Constant):
        return _fmt_const(node.value)
    if isinstance(node, ObservableValue):
        return node.reference
    if isinstance(node, ContractParameter):
        return node.name
    if isinstance(node, Variable):
        return node.name
    if isinstance(node, StateVariable):
        return f"state[{node.name}]"
    if isinstance(node, Negate):
        return f"(-{render_expression_symbolic(node.operand)})"
    if isinstance(node, Absolute):
        return f"|{render_expression_symbolic(node.operand)}|"
    if isinstance(node, PositivePart):
        return f"max({render_expression_symbolic(node.operand)}, 0)"
    if isinstance(node, NegativePart):
        return f"max(-{render_expression_symbolic(node.operand)}, 0)"
    if isinstance(node, Add):
        return f"({render_expression_symbolic(node.left)} + {render_expression_symbolic(node.right)})"
    if isinstance(node, Subtract):
        return f"({render_expression_symbolic(node.left)} - {render_expression_symbolic(node.right)})"
    if isinstance(node, Multiply):
        return f"({render_expression_symbolic(node.left)} * {render_expression_symbolic(node.right)})"
    if isinstance(node, Divide):
        return f"({render_expression_symbolic(node.left)} / {render_expression_symbolic(node.right)})"
    if isinstance(node, Power):
        return f"({render_expression_symbolic(node.base)} ^ {render_expression_symbolic(node.exponent)})"
    if isinstance(node, Maximum):
        return f"max({render_expression_symbolic(node.left)}, {render_expression_symbolic(node.right)})"
    if isinstance(node, Minimum):
        return f"min({render_expression_symbolic(node.left)}, {render_expression_symbolic(node.right)})"
    if isinstance(node, Sum):
        return "(" + " + ".join(render_expression_symbolic(o) for o in node.operands) + ")"
    if isinstance(node, Product):
        return "(" + " * ".join(render_expression_symbolic(o) for o in node.operands) + ")"
    if isinstance(node, ArithmeticMean):
        return f"(({' + '.join(render_expression_symbolic(o) for o in node.operands)}) / {len(node.operands)})"
    if isinstance(node, WeightedMean):
        terms = [f"{render_expression_symbolic(w)}*{render_expression_symbolic(o)}" for w, o in zip(node.weights, node.operands, strict=True)]
        return f"weighted_mean({', '.join(terms)})"
    if isinstance(node, Round):
        return f"round({render_expression_symbolic(node.operand)}, {node.decimals})"
    if isinstance(node, IfElse):
        return (
            f"if({render_expression_symbolic(node.condition)}, "
            f"{render_expression_symbolic(node.if_true)}, {render_expression_symbolic(node.if_false)})"
        )
    if isinstance(node, Equal):
        return f"({render_expression_symbolic(node.left)} == {render_expression_symbolic(node.right)})"
    if isinstance(node, NotEqual):
        return f"({render_expression_symbolic(node.left)} != {render_expression_symbolic(node.right)})"
    if isinstance(node, GreaterThan):
        return f"({render_expression_symbolic(node.left)} > {render_expression_symbolic(node.right)})"
    if isinstance(node, GreaterThanOrEqual):
        return f"({render_expression_symbolic(node.left)} >= {render_expression_symbolic(node.right)})"
    if isinstance(node, LessThan):
        return f"({render_expression_symbolic(node.left)} < {render_expression_symbolic(node.right)})"
    if isinstance(node, LessThanOrEqual):
        return f"({render_expression_symbolic(node.left)} <= {render_expression_symbolic(node.right)})"
    if isinstance(node, And):
        return "(" + " AND ".join(render_expression_symbolic(o) for o in node.operands) + ")"
    if isinstance(node, Or):
        return "(" + " OR ".join(render_expression_symbolic(o) for o in node.operands) + ")"
    if isinstance(node, Not):
        return f"NOT({render_expression_symbolic(node.operand)})"
    return repr(node)


def evaluate_symbolically(
    payoff: Any,
    context: Any = None,
    *,
    options: EvaluationOptions | None = None,
) -> EvaluationOutcome:
    """Return an unevaluated canonical mathematical representation without consuming market data (Section 34.3)."""
    rc = resolve_evaluation_context(context, mode_override=EvaluationMode.SYMBOLIC)
    ref = build_payoff_reference(payoff)
    pid = ref.payoff_id

    expr: ExpressionNode | None = None
    if isinstance(payoff, ExpressionNode):
        expr = payoff
        sym = render_expression_symbolic(expr)
    elif isinstance(payoff, PayoffDefinition) and payoff.expression is not None and isinstance(payoff.expression.root, ExpressionNode):
        expr = payoff.expression.root
        sym = render_expression_symbolic(expr)
    else:
        inputs = get_required_inputs(payoff)
        sym = f"{type(payoff).__name__}({pid}; inputs=[{', '.join(inputs)}])"

    reqs = tuple(
        PayoffRequirement(requirement_id=f"symbolic:{k}", input_name=k)
        for k in get_required_inputs(payoff)
    )
    structured = StructuredPayoffResult(
        payoff_reference=ref,
        evaluation_status=EvaluationStatus.COMPLETE,
        evaluation_mode=EvaluationMode.SYMBOLIC,
        components=(),
        outstanding_requirements=(),
        state_before=rc.state_before,
        diagnostics=(
            PayoffDiagnostic(
                code="SYMBOLIC_REPRESENTATION",
                message=sym,
                severity=DiagnosticSeverity.INFO,
                metadata={"required_inputs": tuple(r.input_name for r in reqs)},
            ),
        ),
        context_fingerprint=rc.context_fingerprint,
    )
    return EvaluationOutcome(
        payoff_id=pid,
        backend=EvaluationBackendKind.SYMBOLIC,
        result=structured,
        residual_expression=expr,
        symbolic_representation=sym,
    )

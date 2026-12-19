"""Short-circuiting three-valued ``IfElsePayoff`` and ``ConditionalPayoff`` (Sections 16 & 30.1).

Guarantees:
- Three-valued Kleene guard: if ``condition`` evaluates to ``TruthValue.UNKNOWN``,
  returns ``EvaluationStatus.UNRESOLVED`` with unresolved keys — NEVER selects the false branch.
- Short-circuit branch evaluation: only the selected branch is evaluated, so unresolved
  inputs in the unselected branch never block evaluation.
- Supports arbitrary nesting (``IfElsePayoff`` or ``PiecewisePayoff`` inside either branch).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ..base import BasePayoff, NonLinearPayoff, PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, _normalize_ccy
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import ConditionProtocol

__all__ = (
    "IfElsePayoff",
    "ConditionalPayoff",
)


@dataclass(frozen=True, kw_only=True)
class IfElsePayoff(NonLinearPayoff):
    """Evaluates ``if_true`` branch if ``condition`` is ``TRUE``, ``if_false`` if ``FALSE``, else ``UNRESOLVED``."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.CONDITIONAL,
            PayoffCapability.COMPOSITE,
        }
    )

    condition: ConditionProtocol
    currency: str
    if_true_payoff: BasePayoff | None = None
    if_false_payoff: BasePayoff | None = None
    if_true_amount: Decimal | None = None
    if_false_amount: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        if self.if_true_payoff is None and self.if_true_amount is None:
            raise ValueError(f"{type(self).__name__} requires either if_true_payoff or if_true_amount")
        if self.if_true_payoff is not None and not isinstance(self.if_true_payoff, BasePayoff):
            raise TypeError("if_true_payoff must be a BasePayoff or None")
        if self.if_false_payoff is not None and not isinstance(self.if_false_payoff, BasePayoff):
            raise TypeError("if_false_payoff must be a BasePayoff or None")
        if self.if_true_amount is not None:
            object.__setattr__(self, "if_true_amount", _exact_decimal(self.if_true_amount, "if_true_amount"))
        object.__setattr__(self, "if_false_amount", _exact_decimal(self.if_false_amount, "if_false_amount"))

    def get_underlying_references(self) -> tuple[str, ...]:
        refs = list(self.condition.get_required_keys())
        if self.if_true_payoff is not None:
            refs.extend(self.if_true_payoff.get_underlying_references())
        if self.if_false_payoff is not None:
            refs.extend(self.if_false_payoff.get_underlying_references())
        return tuple(dict.fromkeys(refs))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:cond:{k}",
                dependency_kind="condition_input",
                target_reference=k,
            )
            for k in self.condition.get_required_keys()
        ]
        if self.if_true_payoff is not None:
            deps.extend(self.if_true_payoff.get_dependencies())
        if self.if_false_payoff is not None:
            deps.extend(self.if_false_payoff.get_dependencies())
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        ce = self.condition.evaluate_condition(context)
        if ce.is_unknown:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=ce.unresolved_keys,
                diagnostics=(
                    f"truth_value={ce.truth_value.value}",  # type: ignore[union-attr]
                    f"condition_status={ce.status.value}",  # type: ignore[union-attr]
                    ce.detail,
                ),
            )

        if ce.is_true:
            if self.if_true_payoff is not None:
                res = self.if_true_payoff.evaluate(context)
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=res.status,
                    outcome_type=res.outcome_type,
                    mode=eval_mode,
                    value=res.value,
                    quantity=res.quantity,
                    currency=res.currency or self.currency,
                    unit=res.unit,
                    unresolved_requirements=res.unresolved_requirements,
                    component_results=(res,),
                    diagnostics=(
                        f"truth_value={ce.truth_value.value}",  # type: ignore[union-attr]
                        f"condition_status={ce.status.value}",  # type: ignore[union-attr]
                        "branch=true",
                        ce.detail,
                    ),
                )
            assert self.if_true_amount is not None
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=self.if_true_amount,
                currency=self.currency,
                unit=self.currency,
                diagnostics=(
                    f"truth_value={ce.truth_value.value}",  # type: ignore[union-attr]
                    f"condition_status={ce.status.value}",  # type: ignore[union-attr]
                    "branch=true",
                    ce.detail,
                ),
            )

        # FALSE branch (short-circuit: true branch never evaluated)
        if self.if_false_payoff is not None:
            res = self.if_false_payoff.evaluate(context)
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=res.status,
                outcome_type=res.outcome_type,
                mode=eval_mode,
                value=res.value,
                quantity=res.quantity,
                currency=res.currency or self.currency,
                unit=res.unit,
                unresolved_requirements=res.unresolved_requirements,
                component_results=(res,),
                diagnostics=(
                    f"truth_value={ce.truth_value.value}",  # type: ignore[union-attr]
                    f"condition_status={ce.status.value}",  # type: ignore[union-attr]
                    "branch=false",
                    ce.detail,
                ),
            )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=self.if_false_amount,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"truth_value={ce.truth_value.value}",  # type: ignore[union-attr]
                f"condition_status={ce.status.value}",  # type: ignore[union-attr]
                "branch=false",
                ce.detail,
            ),
        )


@dataclass(frozen=True, kw_only=True)
class ConditionalPayoff(IfElsePayoff):
    """Backward-compatible alias for :class:`IfElsePayoff` (Section 16)."""

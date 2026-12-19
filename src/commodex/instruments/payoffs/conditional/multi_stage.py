"""Multi-stage conditional payoff (e.g. autocallable, early-redemption, and step-down structures) (Section 16)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import BasePayoff, NonLinearPayoff, PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, _normalize_ccy
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .conditions import AnyCondition

__all__ = (
    "StageRule",
    "MultiStageConditionalPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class StageRule:
    """Single stage inside a sequential :class:`MultiStageConditionalPayoff`."""

    stage_id: str
    condition: AnyCondition
    payoff: BasePayoff | None = None
    fixed_amount: Decimal | None = None
    stop_if_triggered: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "stage_id", _text(self.stage_id, "stage_id"))
        if self.payoff is None and self.fixed_amount is None:
            raise ValueError(f"StageRule {self.stage_id!r} requires either payoff or fixed_amount")
        if self.payoff is not None and not isinstance(self.payoff, BasePayoff):
            raise TypeError("StageRule payoff must be a BasePayoff or None")
        if self.fixed_amount is not None:
            object.__setattr__(self, "fixed_amount", _exact_decimal(self.fixed_amount, "fixed_amount"))
        if not isinstance(self.stop_if_triggered, bool):
            raise TypeError("stop_if_triggered must be a bool")


@dataclass(frozen=True, kw_only=True)
class MultiStageConditionalPayoff(NonLinearPayoff):
    """Evaluates ordered conditional stages sequentially; halts as ``PARTIAL``/``UNRESOLVED`` on any unconfirmed stage."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.CONDITIONAL,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.COMPOSITE,
        }
    )

    stages: tuple[StageRule, ...]
    currency: str
    terminal_fallback_payoff: BasePayoff | None = None
    terminal_fallback_amount: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        super().__post_init__()
        ss = tuple(self.stages)
        if not ss:
            raise ValueError("MultiStageConditionalPayoff requires at least one StageRule")
        seen: set[str] = set()
        for s in ss:
            if not isinstance(s, StageRule):
                raise TypeError("All stages must be StageRule instances")
            if s.stage_id in seen:
                raise ValueError(f"Duplicate stage_id: {s.stage_id!r}")
            seen.add(s.stage_id)
        object.__setattr__(self, "stages", ss)
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        if self.terminal_fallback_payoff is not None and not isinstance(self.terminal_fallback_payoff, BasePayoff):
            raise TypeError("terminal_fallback_payoff must be a BasePayoff or None")
        object.__setattr__(
            self, "terminal_fallback_amount", _exact_decimal(self.terminal_fallback_amount, "terminal_fallback_amount")
        )

    def get_underlying_references(self) -> tuple[str, ...]:
        refs: list[str] = []
        for s in self.stages:
            refs.extend(s.condition.get_required_keys())
            if s.payoff is not None:
                refs.extend(s.payoff.get_underlying_references())
        if self.terminal_fallback_payoff is not None:
            refs.extend(self.terminal_fallback_payoff.get_underlying_references())
        return tuple(dict.fromkeys(refs))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for s in self.stages:
            for k in s.condition.get_required_keys():
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{s.stage_id}:{k}",
                        dependency_kind="condition_input",
                        target_reference=k,
                    )
                )
            if s.payoff is not None:
                deps.extend(s.payoff.get_dependencies())
        if self.terminal_fallback_payoff is not None:
            deps.extend(self.terminal_fallback_payoff.get_dependencies())
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        accumulated = Decimal("0")
        comp_results: list[PayoffResult] = []
        triggered_stages: list[str] = []

        for idx, stage in enumerate(self.stages):
            ce = stage.condition.evaluate_condition(context)
            if ce.is_unconfirmed:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.PARTIAL if idx > 0 else EvaluationStatus.UNRESOLVED,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=ce.unresolved_keys,
                    component_results=tuple(comp_results),
                    diagnostics=(
                        f"halted_at_stage={stage.stage_id}",
                        f"triggered_stages={','.join(triggered_stages)}",
                    ),
                )

            if ce.is_triggered:
                triggered_stages.append(stage.stage_id)
                if stage.payoff is not None:
                    res = stage.payoff.evaluate(context)
                    comp_results.append(res)
                    if res.status is not EvaluationStatus.COMPLETE or res.value is None:
                        return PayoffResult(
                            payoff_id=self.payoff_id,
                            status=EvaluationStatus.PARTIAL,
                            outcome_type=res.outcome_type,
                            mode=eval_mode,
                            value=None,
                            currency=self.currency,
                            unresolved_requirements=res.unresolved_requirements,
                            component_results=tuple(comp_results),
                            diagnostics=(f"stage_payoff_unresolved={stage.stage_id}",),
                        )
                    stage_val = res.value
                else:
                    assert stage.fixed_amount is not None
                    stage_val = stage.fixed_amount
                    comp_results.append(
                        PayoffResult(
                            payoff_id=f"{self.payoff_id}:{stage.stage_id}",
                            status=EvaluationStatus.COMPLETE,
                            outcome_type=PayoffOutcomeType.CASH,
                            mode=eval_mode,
                            value=stage_val,
                            currency=self.currency,
                            unit=self.currency,
                        )
                    )
                accumulated += stage_val
                if stage.stop_if_triggered:
                    return PayoffResult(
                        payoff_id=self.payoff_id,
                        status=EvaluationStatus.COMPLETE,
                        outcome_type=PayoffOutcomeType.CASH,
                        mode=eval_mode,
                        value=accumulated,
                        currency=self.currency,
                        unit=self.currency,
                        component_results=tuple(comp_results),
                        diagnostics=(
                            f"terminated_at_stage={stage.stage_id}",
                            f"triggered_stages={','.join(triggered_stages)}",
                        ),
                    )

        # No stopping stage triggered -> apply terminal fallback if nothing triggered (or add fallback)
        if not triggered_stages:
            if self.terminal_fallback_payoff is not None:
                fb_res = self.terminal_fallback_payoff.evaluate(context)
                comp_results.append(fb_res)
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=fb_res.status,
                    outcome_type=fb_res.outcome_type,
                    mode=eval_mode,
                    value=fb_res.value,
                    quantity=fb_res.quantity,
                    currency=fb_res.currency or self.currency,
                    unit=fb_res.unit,
                    unresolved_requirements=fb_res.unresolved_requirements,
                    component_results=tuple(comp_results),
                    diagnostics=("branch=terminal_fallback",),
                )
            accumulated = self.terminal_fallback_amount

        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=accumulated,
            currency=self.currency,
            unit=self.currency,
            component_results=tuple(comp_results),
            diagnostics=(f"triggered_stages={','.join(triggered_stages) or 'none'}",),
        )

"""Composable structured payoff building blocks preserving component identities and weights (Section 28)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..base import PayoffProtocol
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseStructuredPayoff

__all__ = (
    "StructuredComponent",
    "StructuredCompositePayoff",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class StructuredComponent:
    """Single named economic component inside a composite structured product."""

    component_id: str
    payoff: PayoffProtocol
    weight: Decimal = Decimal("1")
    cancellable_on_termination: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "component_id", _text(self.component_id, "component_id"))
        object.__setattr__(self, "weight", _exact_decimal(self.weight, "weight"))
        if not isinstance(self.cancellable_on_termination, bool):
            raise TypeError("cancellable_on_termination must be a bool")


@dataclass(frozen=True, kw_only=True)
class StructuredCompositePayoff(BaseStructuredPayoff):
    """Combines multiple reusable economic components ``sum_k weight_k * payoff_k`` preserving component traces."""

    components: tuple[StructuredComponent, ...]

    def __post_init__(self) -> None:
        super().__post_init__()
        cs = tuple(self.components)
        if not cs:
            raise ValueError("StructuredCompositePayoff requires at least one StructuredComponent")
        for c in cs:
            if not isinstance(c, StructuredComponent):
                raise TypeError("components must contain StructuredComponent instances")
        object.__setattr__(self, "components", cs)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for c in self.components:
            deps.extend(c.payoff.get_dependencies())
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        total = _ZERO
        comp_results: list[PayoffResult] = []
        unresolved: list[str] = []
        realised = 0

        for c in self.components:
            r = c.payoff.evaluate(context)
            comp_results.append(r)
            if r.status is EvaluationStatus.COMPLETE and r.value is not None:
                total += c.weight * r.value
                realised += 1
            else:
                unresolved.extend(r.unresolved_requirements)

        if unresolved:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if realised > 0 else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(unresolved)),
                component_results=tuple(comp_results),
            )

        signed = apply_rounding(
            total * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            currency=self.currency,
            unit=self.currency,
            component_results=tuple(comp_results),
            diagnostics=(f"components={len(self.components)}",),
        )

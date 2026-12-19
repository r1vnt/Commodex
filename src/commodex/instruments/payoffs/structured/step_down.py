"""Step-down structured payoff with monotonically non-increasing scheduled barriers, strikes, or coupons (Section 28)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..types import PayoffDependency, PayoffResult
from .base import BaseStructuredPayoff, resolve_structured_value
from .step_up import StepPeriodSpec

__all__ = ("StepDownPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class StepDownPayoff(BaseStructuredPayoff):
    """Validates non-increasing step-down schedule (step-down coupons, strikes, or autocall triggers)."""

    periods: tuple[StepPeriodSpec, ...]
    is_option: bool = False

    def __post_init__(self) -> None:
        super().__post_init__()
        ps = tuple(self.periods)
        if not ps:
            raise ValueError("StepDownPayoff requires at least one StepPeriodSpec")
        for idx, p in enumerate(ps):
            if not isinstance(p, StepPeriodSpec):
                raise TypeError("periods must contain StepPeriodSpec instances")
            if idx > 0 and p.level > ps[idx - 1].level:
                raise ValueError(
                    f"StepDownPayoff requires non-increasing levels: period {p.period_id!r} ({p.level}) > previous ({ps[idx - 1].level})"
                )
        object.__setattr__(self, "periods", ps)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return tuple(
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:{p.period_id}",
                dependency_kind="observable",
                target_reference=p.observation_key,
            )
            for p in self.periods
            if p.observation_key is not None
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        total = _ZERO
        comp: list[PayoffResult] = []
        missing: list[str] = []
        realised = 0

        for p in self.periods:
            if p.observation_key is None:
                amt = self.notional * p.level
                realised += 1
            else:
                spot, ok = resolve_structured_value(context, p.observation_key)
                if not ok or spot is None:
                    missing.append(p.observation_key)
                    continue
                realised += 1
                diff = spot - p.level
                amt = p.quantity * (max(diff, _ZERO) if self.is_option else diff)
            total += amt
            comp.append(
                PayoffResult(
                    payoff_id=f"{self.payoff_id}:{p.period_id}",
                    status=EvaluationStatus.COMPLETE,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=amt,
                    currency=self.currency,
                    unit=self.currency,
                )
            )

        if missing:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if realised > 0 else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(missing)),
                component_results=tuple(comp),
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
            component_results=tuple(comp),
        )

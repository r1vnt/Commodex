"""Issuer-callable structured payoff requiring explicit call election (Section 28.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..base import PayoffProtocol
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from ..vanilla.base import _extract_exercise_decision
from .base import BaseStructuredPayoff, resolve_structured_value
from .termination import TerminationReason, TerminationState

__all__ = ("CallableStructuredPayoff",)

_ZERO = Decimal("0")


def _resolve_bool_election(context: Any, key: str) -> bool | None:
    dec = _extract_exercise_decision(context)
    if dec is not None:
        return dec.exercised
    if isinstance(context, Mapping) and key in context and context[key] is not None:
        val = context[key]
        if isinstance(val, bool):
            return val
    if context is not None and hasattr(context, "get_observation_value"):
        val, ok, _ = context.get_observation_value(key)
        if ok and isinstance(val, bool):
            return val
    params = getattr(context, "contractual_parameters", None) if context is not None else None
    if params is not None:
        val = params.get(key)
        if isinstance(val, bool):
            return val
    return None


@dataclass(frozen=True, kw_only=True)
class CallableStructuredPayoff(BaseStructuredPayoff):
    """Structured product with explicit issuer call right preserving previously accrued obligations."""

    continuation_payoff: PayoffProtocol
    call_redemption_amount: Decimal
    call_election_key: str = "issuer_called"
    accrued_obligation_key: str | None = None
    accrued_obligation_amount: Decimal = _ZERO

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "call_redemption_amount", _exact_decimal(self.call_redemption_amount, "call_redemption_amount"))
        object.__setattr__(self, "call_election_key", _text(self.call_election_key, "call_election_key"))
        if self.accrued_obligation_key is not None:
            object.__setattr__(self, "accrued_obligation_key", _text(self.accrued_obligation_key, "accrued_obligation_key"))
        object.__setattr__(
            self, "accrued_obligation_amount", _exact_decimal(self.accrued_obligation_amount, "accrued_obligation_amount")
        )

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:call_election",
                dependency_kind="exercise_decision",
                target_reference=self.call_election_key,
            ),
            *self.continuation_payoff.get_dependencies(),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        called = _resolve_bool_election(context, self.call_election_key)
        if called is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.call_election_key,),
            )

        if called:
            accrued, ok_a = resolve_structured_value(
                context, self.accrued_obligation_key, static_value=self.accrued_obligation_amount
            )
            if not ok_a or accrued is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.UNRESOLVED,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=(self.accrued_obligation_key or "accrued_obligation",),
                )
            total = self.call_redemption_amount + accrued
            tstate = TerminationState(
                is_terminated=True,
                reason=TerminationReason.ISSUER_CALL,
                preserved_accrued_amount=accrued,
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
                resulting_state=tstate.to_payoff_state(f"{self.payoff_id}:termination"),
                diagnostics=("issuer_called=True",),
            )

        inner = self.continuation_payoff.evaluate(context)
        if inner.status is not EvaluationStatus.COMPLETE or inner.value is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=inner.status,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=inner.unresolved_requirements,
                component_results=(inner,),
            )
        signed = apply_rounding(
            inner.value * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            currency=self.currency,
            unit=self.currency,
            component_results=(inner,),
            diagnostics=("issuer_called=False",),
        )

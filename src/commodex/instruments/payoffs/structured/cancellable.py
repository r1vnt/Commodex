"""Cancellable structured payoff terminating future periods while preserving accrued obligations (Section 28.1)."""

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
from .base import BaseStructuredPayoff, resolve_structured_value
from .callable import _resolve_bool_election
from .termination import TerminationPolicy, TerminationReason, TerminationState

__all__ = ("CancellableStructuredPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class CancellableStructuredPayoff(BaseStructuredPayoff):
    """Contractual right to cancel remaining periods against optional break fee while preserving accrued obligations."""

    remaining_payoff: PayoffProtocol
    cancellation_election_key: str = "cancelled"
    cancellation_fee: Decimal = _ZERO  # Signed break fee applied when cancelled
    accrued_obligation_key: str | None = None
    accrued_obligation_amount: Decimal = _ZERO

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "cancellation_election_key", _text(self.cancellation_election_key, "cancellation_election_key"))
        object.__setattr__(self, "cancellation_fee", _exact_decimal(self.cancellation_fee, "cancellation_fee"))
        if self.accrued_obligation_key is not None:
            object.__setattr__(self, "accrued_obligation_key", _text(self.accrued_obligation_key, "accrued_obligation_key"))
        object.__setattr__(
            self, "accrued_obligation_amount", _exact_decimal(self.accrued_obligation_amount, "accrued_obligation_amount")
        )

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:cancellation",
                dependency_kind="exercise_decision",
                target_reference=self.cancellation_election_key,
            ),
            *self.remaining_payoff.get_dependencies(),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        cancelled = _resolve_bool_election(context, self.cancellation_election_key)
        if cancelled is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.cancellation_election_key,),
            )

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

        if cancelled:
            total = accrued + self.cancellation_fee
            tstate = TerminationState(
                is_terminated=True,
                reason=TerminationReason.CANCELLATION,
                policy=TerminationPolicy.SETTLE_WITH_BREAK_FEE,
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
                diagnostics=("cancelled=True",),
            )

        inner = self.remaining_payoff.evaluate(context)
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
        total = accrued + inner.value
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
            component_results=(inner,),
            diagnostics=("cancelled=False",),
        )

"""Extendible structured payoff adding extension periods upon explicit election (Section 28.1)."""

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
from .callable import _resolve_bool_election

__all__ = ("ExtendibleStructuredPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class ExtendibleStructuredPayoff(BaseStructuredPayoff):
    """Structured product with explicit right to extend maturity into ``extension_payoff``."""

    base_payoff: PayoffProtocol
    extension_payoff: PayoffProtocol
    extension_election_key: str = "extended"
    extension_fee: Decimal = _ZERO

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "extension_election_key", _text(self.extension_election_key, "extension_election_key"))
        object.__setattr__(self, "extension_fee", _exact_decimal(self.extension_fee, "extension_fee"))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:extension_election",
                dependency_kind="exercise_decision",
                target_reference=self.extension_election_key,
            ),
            *self.base_payoff.get_dependencies(),
            *self.extension_payoff.get_dependencies(),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        extended = _resolve_bool_election(context, self.extension_election_key)
        if extended is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.extension_election_key,),
            )

        base_res = self.base_payoff.evaluate(context)
        if base_res.status is not EvaluationStatus.COMPLETE or base_res.value is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=base_res.status,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=base_res.unresolved_requirements,
                component_results=(base_res,),
            )

        if not extended:
            signed = apply_rounding(
                base_res.value * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
            )
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=signed,
                currency=self.currency,
                unit=self.currency,
                component_results=(base_res,),
                diagnostics=("extended=False",),
            )

        ext_res = self.extension_payoff.evaluate(context)
        if ext_res.status is not EvaluationStatus.COMPLETE or ext_res.value is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=ext_res.unresolved_requirements,
                component_results=(base_res, ext_res),
            )

        total = base_res.value + ext_res.value + self.extension_fee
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
            component_results=(base_res, ext_res),
            diagnostics=("extended=True",),
        )

"""Pay-for-performance capacity bonus/penalty during system-stress events (Section 22.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..conditional.conditions import AnyCondition
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffResult
from .base import BaseCapacityPayoff

__all__ = ("CapacityPerformancePenaltyPayoff",)


@dataclass(frozen=True, kw_only=True)
class CapacityPerformancePenaltyPayoff(BaseCapacityPayoff):
    """System-stress performance adjustment ``(Q_delivered - Q_expected) * rate`` with optional stop-loss cap."""

    expected_capacity: Decimal
    delivered_capacity_key: str
    penalty_rate: Decimal
    bonus_rate: Decimal = Decimal("0")
    stress_condition: AnyCondition | None = None
    annual_stop_loss: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        ec = _exact_decimal(self.expected_capacity, "expected_capacity")
        if ec < Decimal("0"):
            raise ValueError("expected_capacity must be >= 0")
        object.__setattr__(self, "expected_capacity", ec)
        object.__setattr__(self, "delivered_capacity_key", _text(self.delivered_capacity_key, "delivered_capacity_key"))
        pr = _exact_decimal(self.penalty_rate, "penalty_rate")
        br = _exact_decimal(self.bonus_rate, "bonus_rate")
        if pr < Decimal("0") or br < Decimal("0"):
            raise ValueError("penalty_rate and bonus_rate must be >= 0")
        object.__setattr__(self, "penalty_rate", pr)
        object.__setattr__(self, "bonus_rate", br)
        if self.annual_stop_loss is not None:
            sl = _exact_decimal(self.annual_stop_loss, "annual_stop_loss")
            if sl < Decimal("0"):
                raise ValueError("annual_stop_loss must be >= 0")
            object.__setattr__(self, "annual_stop_loss", sl)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        if self.stress_condition is not None:
            ce = self.stress_condition.evaluate_condition(context)
            if ce.is_unconfirmed:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.UNRESOLVED,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=ce.unresolved_keys,
                )
            if not ce.is_triggered:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.COMPLETE,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=Decimal("0"),
                    currency=self.currency,
                    unit=self.currency,
                    diagnostics=("stress_event=False",),
                )

        q_del, ok_d = resolve_linear_input(context, self.delivered_capacity_key)
        if not ok_d or q_del is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.delivered_capacity_key,),
            )

        diff = q_del - self.expected_capacity
        if diff >= Decimal("0"):
            amt = diff * self.bonus_rate
        else:
            pen = (-diff) * self.penalty_rate
            if self.annual_stop_loss is not None and pen > self.annual_stop_loss:
                pen = self.annual_stop_loss
            amt = -pen

        signed = apply_rounding(
            amt * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=diff * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"performance_deviation={format(diff.normalize(), 'f')}",),
        )

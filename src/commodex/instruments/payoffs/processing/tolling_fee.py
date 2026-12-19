"""Tolling fee payoff — capacity + variable processing tariff without owning commodity margin (Section 22.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffResult
from .base import BaseProcessingPayoff

__all__ = ("TollingFeePayoff",)


@dataclass(frozen=True, kw_only=True)
class TollingFeePayoff(BaseProcessingPayoff):
    """Contractual tolling fee: ``fixed_capacity_fee + Q_processed * variable_tolling_rate``."""

    fixed_capacity_fee: Decimal = Decimal("0")
    variable_tolling_rate: Decimal = Decimal("0")
    start_up_count_key: str | None = None
    start_up_fee: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        super().__post_init__()
        for attr in ("fixed_capacity_fee", "variable_tolling_rate", "start_up_fee"):
            v = _exact_decimal(getattr(self, attr), attr)
            if v < Decimal("0"):
                raise ValueError(f"{attr} must be >= 0")
            object.__setattr__(self, attr, v)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        rq, miss = self._resolve_run_quantity(context)
        if miss or rq is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=miss,
            )

        starts_cost = Decimal("0")
        if self.start_up_count_key is not None:
            from ..linear.base import resolve_linear_input

            sc, ok_s = resolve_linear_input(context, self.start_up_count_key)
            if not ok_s or sc is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.PARTIAL,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=(self.start_up_count_key,),
                )
            starts_cost = sc * self.start_up_fee

        total = self.fixed_capacity_fee + rq * self.variable_tolling_rate + starts_cost
        signed = apply_rounding(
            total * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=rq * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"process_category={self.process_category.value}",),
        )

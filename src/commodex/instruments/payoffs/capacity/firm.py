"""Firm capacity payoff with mandatory curtailment compensation if operator breaches firmness (Section 22.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffResult
from .reservation_fee import ReservationFeePayoff, compute_reservation_fee

__all__ = ("FirmCapacityPayoff",)


@dataclass(frozen=True, kw_only=True)
class FirmCapacityPayoff(ReservationFeePayoff):
    """Firm capacity reservation deducting operator curtailment compensation if firm rights are curtailed."""

    curtailed_capacity_key: str | None = None
    curtailment_compensation_rate: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.curtailed_capacity_key is not None:
            object.__setattr__(
                self, "curtailed_capacity_key", _text(self.curtailed_capacity_key, "curtailed_capacity_key")
            )
        ccr = _exact_decimal(self.curtailment_compensation_rate, "curtailment_compensation_rate")
        if ccr < Decimal("0"):
            raise ValueError("curtailment_compensation_rate must be >= 0")
        object.__setattr__(self, "curtailment_compensation_rate", ccr)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q, ok_q = resolve_linear_input(
            context, self.reserved_capacity_key, static_value=self.reserved_capacity, is_parameter=True
        )
        if not ok_q or q is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.reserved_capacity_key or "reserved_capacity",),
            )
        base_fee, miss = compute_reservation_fee(q, self.rate_spec, billing_periods=self.billing_periods, context=context)
        if miss or base_fee is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=miss,
            )

        comp = Decimal("0")
        if self.curtailed_capacity_key is not None:
            curt, ok_c = resolve_linear_input(context, self.curtailed_capacity_key)
            if not ok_c or curt is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.PARTIAL,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=(self.curtailed_capacity_key,),
                )
            comp = curt * self.curtailment_compensation_rate

        net = base_fee - comp
        signed = apply_rounding(
            net * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=q * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                "capacity_firmness=firm",
                f"curtailment_compensation={format(comp.normalize(), 'f')}",
            ),
        )

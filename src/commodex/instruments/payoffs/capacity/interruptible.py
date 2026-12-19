"""Interruptible capacity payoff with contractual interruption discount and curtailment rebate (Section 22.1)."""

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

__all__ = ("InterruptibleCapacityPayoff",)


@dataclass(frozen=True, kw_only=True)
class InterruptibleCapacityPayoff(ReservationFeePayoff):
    """Interruptible capacity tariff applying discount factor and per-interruption rebate credit."""

    interruptible_discount: Decimal = Decimal("0")  # Fraction in [0, 1)
    interrupted_periods_key: str | None = None
    rebate_per_interrupted_period: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        super().__post_init__()
        disc = _exact_decimal(self.interruptible_discount, "interruptible_discount")
        if disc < Decimal("0") or disc >= Decimal("1"):
            raise ValueError("interruptible_discount must lie in [0, 1)")
        object.__setattr__(self, "interruptible_discount", disc)
        if self.interrupted_periods_key is not None:
            object.__setattr__(
                self, "interrupted_periods_key", _text(self.interrupted_periods_key, "interrupted_periods_key")
            )
        reb = _exact_decimal(self.rebate_per_interrupted_period, "rebate_per_interrupted_period")
        if reb < Decimal("0"):
            raise ValueError("rebate_per_interrupted_period must be >= 0")
        object.__setattr__(self, "rebate_per_interrupted_period", reb)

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

        rebate = Decimal("0")
        if self.interrupted_periods_key is not None:
            n_int, ok_i = resolve_linear_input(context, self.interrupted_periods_key)
            if not ok_i or n_int is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.PARTIAL,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=(self.interrupted_periods_key,),
                )
            rebate = n_int * self.rebate_per_interrupted_period

        net_fee = max(base_fee * (Decimal("1") - self.interruptible_discount) - rebate, Decimal("0"))
        signed = apply_rounding(
            net_fee * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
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
                "capacity_firmness=interruptible",
                f"rebate_applied={format(rebate.normalize(), 'f')}",
            ),
        )

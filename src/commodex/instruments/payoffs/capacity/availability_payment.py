"""Availability-dependent capacity payment scaling by observed availability factor (Section 22.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .reservation_fee import ReservationFeePayoff, compute_reservation_fee

__all__ = ("AvailabilityPaymentPayoff",)


@dataclass(frozen=True, kw_only=True)
class AvailabilityPaymentPayoff(ReservationFeePayoff):
    """Capacity payment scaled by observed availability ``alpha`` (with optional target availability deadband)."""

    availability_key: str
    target_availability: Decimal = Decimal("1")  # Full payment earned at/above target_availability
    zero_payment_below: Decimal | None = None  # Optional cliff threshold below which payment is 0

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "availability_key", _text(self.availability_key, "availability_key"))
        ta = _exact_decimal(self.target_availability, "target_availability")
        if ta <= Decimal("0") or ta > Decimal("1"):
            raise ValueError("target_availability must lie in (0, 1]")
        object.__setattr__(self, "target_availability", ta)
        if self.zero_payment_below is not None:
            zb = _exact_decimal(self.zero_payment_below, "zero_payment_below")
            if zb < Decimal("0") or zb > ta:
                raise ValueError("zero_payment_below must lie in [0, target_availability]")
            object.__setattr__(self, "zero_payment_below", zb)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            *super().get_dependencies(),
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:availability",
                dependency_kind="operational_observable",
                target_reference=self.availability_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q, ok_q = resolve_linear_input(
            context, self.reserved_capacity_key, static_value=self.reserved_capacity, is_parameter=True
        )
        av, ok_av = resolve_linear_input(context, self.availability_key)
        missing: list[str] = []
        if not ok_q or q is None:
            missing.append(self.reserved_capacity_key or "reserved_capacity")
        if not ok_av or av is None:
            missing.append(self.availability_key)
        if missing or q is None or av is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if (q is not None or av is not None) else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )
        if av < Decimal("0") or av > Decimal("1"):
            raise ValueError(f"Observed availability must lie in [0, 1] (got {av})")

        base_amt, miss = compute_reservation_fee(
            q, self.rate_spec, billing_periods=self.billing_periods, billing_time_basis=self.billing_time_basis, context=context
        )
        if miss or base_amt is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=miss,
            )

        if self.zero_payment_below is not None and av < self.zero_payment_below:
            scale = Decimal("0")
        else:
            scale = min(Decimal("1"), av / self.target_availability)

        signed = apply_rounding(
            base_amt * scale * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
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
                f"observed_availability={format(av.normalize(), 'f')}",
                f"payment_scale={format(scale.normalize(), 'f')}",
            ),
        )

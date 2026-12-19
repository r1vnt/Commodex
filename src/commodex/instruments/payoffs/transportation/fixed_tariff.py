"""Fixed transport reservation / demand tariff payoff (Section 22.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..capacity.base import CapacityRateSpec, CapacityRateTimeBasis
from ..capacity.reservation_fee import compute_reservation_fee
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffResult
from .base import BaseTransportationPayoff

__all__ = ("FixedTariffPayoff",)


@dataclass(frozen=True, kw_only=True)
class FixedTariffPayoff(BaseTransportationPayoff):
    """Fixed pipeline/transmission demand charge ``Q_booked * R_tariff * billing_periods``."""

    tariff_spec: CapacityRateSpec
    booked_capacity: Decimal | None = None
    booked_capacity_key: str | None = None
    billing_periods: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.tariff_spec, CapacityRateSpec):
            raise TypeError("tariff_spec must be a CapacityRateSpec")
        if self.tariff_spec.time_basis is CapacityRateTimeBasis.PER_ENERGY_UNIT:
            raise ValueError("FixedTariffPayoff cannot use PER_ENERGY_UNIT basis (use VariableTariffPayoff)")
        if self.booked_capacity is not None:
            object.__setattr__(self, "booked_capacity", _exact_decimal(self.booked_capacity, "booked_capacity"))
        if self.booked_capacity_key is not None:
            object.__setattr__(self, "booked_capacity_key", _text(self.booked_capacity_key, "booked_capacity_key"))
        if self.booked_capacity is None and self.booked_capacity_key is None:
            raise ValueError("FixedTariffPayoff requires booked_capacity or booked_capacity_key")
        bp = _exact_decimal(self.billing_periods, "billing_periods")
        if bp < Decimal("0"):
            raise ValueError("billing_periods must be >= 0")
        object.__setattr__(self, "billing_periods", bp)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q, ok_q = resolve_linear_input(
            context, self.booked_capacity_key, static_value=self.booked_capacity, is_parameter=True
        )
        if not ok_q or q is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.booked_capacity_key or "booked_capacity",),
            )
        amt, miss = compute_reservation_fee(q, self.tariff_spec, billing_periods=self.billing_periods, context=context)
        if miss or amt is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=miss,
            )
        signed = apply_rounding(
            amt * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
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
            diagnostics=(f"tariff_unit={self.tariff_spec.rate_unit_label}",),
        )

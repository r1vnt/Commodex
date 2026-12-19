"""Capacity reservation fee ``C = Q_reserved * R_capacity * N_periods`` respecting rate time basis (Section 22.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseCapacityPayoff, CapacityRateSpec, CapacityRateTimeBasis

__all__ = (
    "compute_reservation_fee",
    "ReservationFeePayoff",
)


def compute_reservation_fee(
    reserved_capacity: Decimal,
    rate_spec: CapacityRateSpec,
    *,
    billing_periods: Decimal = Decimal("1"),
    billing_time_basis: CapacityRateTimeBasis | None = None,
    context: Any = None,
) -> tuple[Decimal | None, tuple[str, ...]]:
    """Compute ``Q_reserved * R_capacity * billing_periods`` enforcing identical time basis."""
    if billing_time_basis is not None and billing_time_basis is not rate_spec.time_basis:
        raise ValueError(
            f"Incompatible capacity rate time basis: rate is {rate_spec.time_basis.value!r} "
            f"({rate_spec.rate_unit_label}), cannot multiply directly by billing_time_basis="
            f"{billing_time_basis.value!r}"
        )
    if rate_spec.time_basis is CapacityRateTimeBasis.PER_ENERGY_UNIT:
        raise ValueError(
            "Reservation fee cannot use PER_ENERGY_UNIT rate basis (EUR/MWh is a utilisation rate, not a capacity rate)"
        )
    q = _exact_decimal(reserved_capacity, "reserved_capacity")
    bp = _exact_decimal(billing_periods, "billing_periods")
    if q < Decimal("0") or bp < Decimal("0"):
        raise ValueError("reserved_capacity and billing_periods must be >= 0")
    r, miss = rate_spec.resolve_rate(context)
    if miss or r is None:
        return None, miss
    return q * r * bp, ()


@dataclass(frozen=True, kw_only=True)
class ReservationFeePayoff(BaseCapacityPayoff):
    """Fixed capacity reservation charge ``C = Q_reserved * R_capacity * billing_periods``."""

    rate_spec: CapacityRateSpec
    reserved_capacity: Decimal | None = None
    reserved_capacity_key: str | None = None
    billing_periods: Decimal = Decimal("1")
    billing_time_basis: CapacityRateTimeBasis | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.rate_spec, CapacityRateSpec):
            raise TypeError("rate_spec must be a CapacityRateSpec")
        if self.rate_spec.currency != self.currency:
            raise ValueError("rate_spec.currency must match payoff currency")
        if self.rate_spec.capacity_unit != self.capacity_unit:
            raise ValueError("rate_spec.capacity_unit must match capacity_unit")
        if self.rate_spec.time_basis is CapacityRateTimeBasis.PER_ENERGY_UNIT:
            raise ValueError("ReservationFeePayoff cannot use PER_ENERGY_UNIT time_basis")
        if self.billing_time_basis is not None:
            btb = (
                self.billing_time_basis
                if isinstance(self.billing_time_basis, CapacityRateTimeBasis)
                else CapacityRateTimeBasis(str(self.billing_time_basis))
            )
            if btb is not self.rate_spec.time_basis:
                raise ValueError(
                    f"billing_time_basis {btb.value!r} does not match rate_spec.time_basis {self.rate_spec.time_basis.value!r}"
                )
            object.__setattr__(self, "billing_time_basis", btb)
        if self.reserved_capacity is not None:
            rc = _exact_decimal(self.reserved_capacity, "reserved_capacity")
            if rc < Decimal("0"):
                raise ValueError("reserved_capacity must be >= 0")
            object.__setattr__(self, "reserved_capacity", rc)
        if self.reserved_capacity_key is not None:
            object.__setattr__(self, "reserved_capacity_key", _text(self.reserved_capacity_key, "reserved_capacity_key"))
        if self.reserved_capacity is None and self.reserved_capacity_key is None:
            raise ValueError("ReservationFeePayoff requires reserved_capacity or reserved_capacity_key")
        bp = _exact_decimal(self.billing_periods, "billing_periods")
        if bp < Decimal("0"):
            raise ValueError("billing_periods must be >= 0")
        object.__setattr__(self, "billing_periods", bp)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        if self.reserved_capacity_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:reserved_capacity",
                    dependency_kind="observable",
                    target_reference=self.reserved_capacity_key,
                )
            )
        if self.rate_spec.rate_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:rate",
                    dependency_kind="observable",
                    target_reference=self.rate_spec.rate_key,
                )
            )
        return tuple(deps)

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
        amt, miss = compute_reservation_fee(
            q,
            self.rate_spec,
            billing_periods=self.billing_periods,
            billing_time_basis=self.billing_time_basis,
            context=context,
        )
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
            diagnostics=(
                f"rate_unit={self.rate_spec.rate_unit_label}",
                f"billing_periods={format(self.billing_periods.normalize(), 'f')}",
            ),
        )

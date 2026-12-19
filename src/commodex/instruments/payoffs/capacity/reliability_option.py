"""Capacity-market reliability option combining capacity premium and scarcity-price strike liability (Section 22.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from ..vanilla.intrinsic import call_intrinsic_per_unit
from .base import BaseCapacityPayoff, CapacityRateSpec
from .reservation_fee import compute_reservation_fee

__all__ = ("ReliabilityOptionPayoff",)


@dataclass(frozen=True, kw_only=True)
class ReliabilityOptionPayoff(BaseCapacityPayoff):
    """Reliability option: ``Q_cap * R_cap * N_periods - Q_energy_equiv * max(P_spot - K_scarcity, 0)``.

    Explicitly separates the capacity reservation premium (e.g. EUR/MW/month) from the
    energy-basis scarcity liability (e.g. MWh * EUR/MWh) so rate time bases are never conflated.
    """

    reserved_capacity: Decimal
    capacity_rate_spec: CapacityRateSpec
    billing_periods: Decimal = Decimal("1")
    spot_price_key: str
    scarcity_strike: Decimal
    scarcity_hours: Decimal = Decimal("1")  # Converts MW capacity to MWh energy liability over scarcity hours
    stop_loss_cap: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        rc = _exact_decimal(self.reserved_capacity, "reserved_capacity")
        if rc < Decimal("0"):
            raise ValueError("reserved_capacity must be >= 0")
        object.__setattr__(self, "reserved_capacity", rc)
        if not isinstance(self.capacity_rate_spec, CapacityRateSpec):
            raise TypeError("capacity_rate_spec must be a CapacityRateSpec")
        bp = _exact_decimal(self.billing_periods, "billing_periods")
        if bp < Decimal("0"):
            raise ValueError("billing_periods must be >= 0")
        object.__setattr__(self, "billing_periods", bp)
        object.__setattr__(self, "spot_price_key", _text(self.spot_price_key, "spot_price_key"))
        object.__setattr__(self, "scarcity_strike", _exact_decimal(self.scarcity_strike, "scarcity_strike"))
        sh = _exact_decimal(self.scarcity_hours, "scarcity_hours")
        if sh < Decimal("0"):
            raise ValueError("scarcity_hours must be >= 0")
        object.__setattr__(self, "scarcity_hours", sh)
        if self.stop_loss_cap is not None:
            sl = _exact_decimal(self.stop_loss_cap, "stop_loss_cap")
            if sl < Decimal("0"):
                raise ValueError("stop_loss_cap must be >= 0")
            object.__setattr__(self, "stop_loss_cap", sl)

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.spot_price_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:spot_price",
                dependency_kind="observable",
                target_reference=self.spot_price_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        prem, miss_r = compute_reservation_fee(
            self.reserved_capacity, self.capacity_rate_spec, billing_periods=self.billing_periods, context=context
        )
        spot, ok_s = resolve_linear_input(context, self.spot_price_key)
        missing = [*miss_r, *([] if (ok_s and spot is not None) else [self.spot_price_key])]
        if missing or prem is None or spot is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        energy_equiv = self.reserved_capacity * self.scarcity_hours
        scarcity_liability = energy_equiv * call_intrinsic_per_unit(spot, self.scarcity_strike)
        if self.stop_loss_cap is not None and scarcity_liability > self.stop_loss_cap:
            scarcity_liability = self.stop_loss_cap

        net = prem - scarcity_liability
        signed = apply_rounding(
            net * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=self.reserved_capacity * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"capacity_premium={format(prem.normalize(), 'f')}",
                f"scarcity_liability={format(scarcity_liability.normalize(), 'f')}",
            ),
        )

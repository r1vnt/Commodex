"""Variable capacity utilisation charge on actual energy/volume throughput (Section 22.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..types import PayoffDependency, PayoffResult
from .base import BaseCapacityPayoff, CapacityRateSpec, CapacityRateTimeBasis

__all__ = ("UtilisationFeePayoff",)


@dataclass(frozen=True, kw_only=True)
class UtilisationFeePayoff(BaseCapacityPayoff):
    """Variable utilisation fee ``Q_utilised * R_util`` requiring ``PER_ENERGY_UNIT`` rate basis."""

    utilised_quantity_key: str
    utilisation_rate_spec: CapacityRateSpec

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "utilised_quantity_key", _text(self.utilised_quantity_key, "utilised_quantity_key"))
        if not isinstance(self.utilisation_rate_spec, CapacityRateSpec):
            raise TypeError("utilisation_rate_spec must be a CapacityRateSpec")
        if self.utilisation_rate_spec.time_basis is not CapacityRateTimeBasis.PER_ENERGY_UNIT:
            raise ValueError(
                "UtilisationFeePayoff requires utilisation_rate_spec.time_basis=PER_ENERGY_UNIT "
                "(do not mix MW/month reservation tariffs with MWh utilisation charges)"
            )
        if self.utilisation_rate_spec.currency != self.currency:
            raise ValueError("utilisation_rate_spec.currency must match currency")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:utilised_quantity",
                dependency_kind="observable",
                target_reference=self.utilised_quantity_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q, ok_q = resolve_linear_input(context, self.utilised_quantity_key)
        r, miss_r = self.utilisation_rate_spec.resolve_rate(context)
        missing = [*([] if (ok_q and q is not None) else [self.utilised_quantity_key]), *miss_r]
        if missing or q is None or r is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )
        if q < Decimal("0"):
            raise ValueError("utilised_quantity cannot be negative")
        signed = apply_rounding(
            q * r * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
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
            diagnostics=(f"rate_unit={self.utilisation_rate_spec.rate_unit_label}",),
        )

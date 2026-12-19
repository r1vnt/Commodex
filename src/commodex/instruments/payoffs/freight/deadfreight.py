"""Deadfreight payoff ``max(Q_min - Q_loaded, 0) * (R_freight - R_saved_expenses)`` (Section 23.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseFreightPayoff, FreightQuantityBasis

__all__ = ("DeadfreightPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class DeadfreightPayoff(BaseFreightPayoff):
    """Unfulfilled cargo commitment charge: ``max(Q_min - Q_loaded, 0) * max(R_freight - saved_expenses, 0)``."""

    quantity_basis: FreightQuantityBasis = FreightQuantityBasis.TONNES
    quantity_unit: str = "t"
    minimum_cargo_quantity: Decimal | None = None
    minimum_cargo_quantity_key: str | None = None
    loaded_cargo_quantity_key: str
    freight_rate: Decimal | None = None
    freight_rate_key: str | None = None
    saved_expenses_per_unit: Decimal = _ZERO  # Deducted loading/discharging/port savings per unshipped unit

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.minimum_cargo_quantity is not None:
            mcq = _exact_decimal(self.minimum_cargo_quantity, "minimum_cargo_quantity")
            if mcq < _ZERO:
                raise ValueError("minimum_cargo_quantity must be >= 0")
            object.__setattr__(self, "minimum_cargo_quantity", mcq)
        if self.minimum_cargo_quantity_key is not None:
            object.__setattr__(
                self, "minimum_cargo_quantity_key", _text(self.minimum_cargo_quantity_key, "minimum_cargo_quantity_key")
            )
        if self.minimum_cargo_quantity is None and self.minimum_cargo_quantity_key is None:
            raise ValueError("DeadfreightPayoff requires minimum_cargo_quantity or minimum_cargo_quantity_key")
        object.__setattr__(
            self, "loaded_cargo_quantity_key", _text(self.loaded_cargo_quantity_key, "loaded_cargo_quantity_key")
        )
        if self.freight_rate is not None:
            fr = _exact_decimal(self.freight_rate, "freight_rate")
            if fr < _ZERO:
                raise ValueError("freight_rate must be >= 0")
            object.__setattr__(self, "freight_rate", fr)
        if self.freight_rate_key is not None:
            object.__setattr__(self, "freight_rate_key", _text(self.freight_rate_key, "freight_rate_key"))
        if self.freight_rate is None and self.freight_rate_key is None:
            raise ValueError("DeadfreightPayoff requires freight_rate or freight_rate_key")
        se = _exact_decimal(self.saved_expenses_per_unit, "saved_expenses_per_unit")
        if se < _ZERO:
            raise ValueError("saved_expenses_per_unit must be >= 0")
        object.__setattr__(self, "saved_expenses_per_unit", se)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:loaded_cargo",
                dependency_kind="logistics_observable",
                target_reference=self.loaded_cargo_quantity_key,
            )
        ]
        if self.freight_rate_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:freight_rate",
                    dependency_kind="observable",
                    target_reference=self.freight_rate_key,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q_min, ok_m = resolve_linear_input(
            context,
            self.minimum_cargo_quantity_key,
            static_value=None if self.minimum_cargo_quantity_key is not None else self.minimum_cargo_quantity,
            is_parameter=True,
        )
        q_load, ok_l = resolve_linear_input(context, self.loaded_cargo_quantity_key)
        fr, ok_r = resolve_linear_input(
            context,
            self.freight_rate_key,
            static_value=None if self.freight_rate_key is not None else self.freight_rate,
            is_parameter=True,
        )
        missing = [
            *([] if (ok_m and q_min is not None) else [self.minimum_cargo_quantity_key or "minimum_cargo_quantity"]),
            *([] if (ok_l and q_load is not None) else [self.loaded_cargo_quantity_key]),
            *([] if (ok_r and fr is not None) else [self.freight_rate_key or "freight_rate"]),
        ]
        if missing or q_min is None or q_load is None or fr is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )
        if q_load < _ZERO:
            raise ValueError("loaded_cargo_quantity cannot be negative")

        shortfall = max(q_min - q_load, _ZERO)
        net_rate = max(fr - self.saved_expenses_per_unit, _ZERO)
        amt = shortfall * net_rate
        signed = apply_rounding(
            amt * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=shortfall * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"deadfreight_quantity={format(shortfall.normalize(), 'f')}",
                f"net_deadfreight_rate={format(net_rate.normalize(), 'f')}",
            ),
        )

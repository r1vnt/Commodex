"""Variable commodity/volume transportation tariff payoff ``Q_shipped * R_var`` (Section 22.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseTransportationPayoff

__all__ = ("VariableTariffPayoff",)


@dataclass(frozen=True, kw_only=True)
class VariableTariffPayoff(BaseTransportationPayoff):
    """Volumetric transport charge ``Q_shipped * variable_rate``."""

    shipped_quantity_key: str
    variable_rate: Decimal | None = None
    variable_rate_key: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "shipped_quantity_key", _text(self.shipped_quantity_key, "shipped_quantity_key"))
        if self.variable_rate is not None:
            vr = _exact_decimal(self.variable_rate, "variable_rate")
            if vr < Decimal("0"):
                raise ValueError("variable_rate must be >= 0")
            object.__setattr__(self, "variable_rate", vr)
        if self.variable_rate_key is not None:
            object.__setattr__(self, "variable_rate_key", _text(self.variable_rate_key, "variable_rate_key"))
        if self.variable_rate is None and self.variable_rate_key is None:
            raise ValueError("VariableTariffPayoff requires variable_rate or variable_rate_key")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:shipped_quantity",
                dependency_kind="observable",
                target_reference=self.shipped_quantity_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q, ok_q = resolve_linear_input(context, self.shipped_quantity_key)
        r, ok_r = resolve_linear_input(
            context, self.variable_rate_key, static_value=self.variable_rate, is_parameter=True
        )
        if not ok_q or q is None or not ok_r or r is None:
            miss = [*([] if (ok_q and q is not None) else [self.shipped_quantity_key]), *([] if (ok_r and r is not None) else [self.variable_rate_key or "variable_rate"])]
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(miss),
            )
        if q < Decimal("0"):
            raise ValueError("shipped_quantity cannot be negative")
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
        )

"""Combined fixed + variable throughput transportation tariff payoff (Section 22.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffResult
from .base import BaseTransportationPayoff

__all__ = ("ThroughputTransportPayoff",)


@dataclass(frozen=True, kw_only=True)
class ThroughputTransportPayoff(BaseTransportationPayoff):
    """Two-part transport tariff: ``fixed_charge + Q_throughput * variable_rate``."""

    throughput_quantity_key: str
    fixed_charge: Decimal = Decimal("0")
    variable_rate: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "throughput_quantity_key", _text(self.throughput_quantity_key, "throughput_quantity_key"))
        fc = _exact_decimal(self.fixed_charge, "fixed_charge")
        vr = _exact_decimal(self.variable_rate, "variable_rate")
        if fc < Decimal("0") or vr < Decimal("0"):
            raise ValueError("fixed_charge and variable_rate must be >= 0")
        object.__setattr__(self, "fixed_charge", fc)
        object.__setattr__(self, "variable_rate", vr)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q, ok_q = resolve_linear_input(context, self.throughput_quantity_key)
        if not ok_q or q is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.throughput_quantity_key,),
            )
        if q < Decimal("0"):
            raise ValueError("throughput_quantity cannot be negative")
        total = self.fixed_charge + q * self.variable_rate
        signed = apply_rounding(
            total * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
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

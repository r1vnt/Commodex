"""Physical point-to-point electricity/gas transmission service payoff (Section 22.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffResult
from .base import BaseTransportationPayoff, TransportMode

__all__ = ("TransmissionPayoff",)


@dataclass(frozen=True, kw_only=True)
class TransmissionPayoff(BaseTransportationPayoff):
    """Physical point-to-point transmission flow scaled by availability/curtailment factor."""

    transport_mode: TransportMode = TransportMode.TRANSMISSION
    scheduled_flow_key: str
    tariff_rate: Decimal = Decimal("0")
    availability_factor: Decimal = Decimal("1")
    availability_key: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "scheduled_flow_key", _text(self.scheduled_flow_key, "scheduled_flow_key"))
        tr = _exact_decimal(self.tariff_rate, "tariff_rate")
        if tr < Decimal("0"):
            raise ValueError("tariff_rate must be >= 0")
        object.__setattr__(self, "tariff_rate", tr)
        av = _exact_decimal(self.availability_factor, "availability_factor")
        if av < Decimal("0") or av > Decimal("1"):
            raise ValueError("availability_factor must lie in [0, 1]")
        object.__setattr__(self, "availability_factor", av)
        if self.availability_key is not None:
            object.__setattr__(self, "availability_key", _text(self.availability_key, "availability_key"))

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        flow, ok_f = resolve_linear_input(context, self.scheduled_flow_key)
        av, ok_a = resolve_linear_input(
            context,
            self.availability_key,
            static_value=None if self.availability_key is not None else self.availability_factor,
            is_parameter=True,
        )
        if not ok_f or flow is None or not ok_a or av is None:
            miss = [*([] if (ok_f and flow is not None) else [self.scheduled_flow_key]), *([] if (ok_a and av is not None) else [self.availability_key or "availability_factor"])]
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(miss),
            )
        delivered_flow = flow * av
        signed = apply_rounding(
            delivered_flow * self.tariff_rate * self.contract_multiplier * self.position_side.sign,
            self.rounding,
            unit=self.currency,
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=delivered_flow * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"delivered_flow={format(delivered_flow.normalize(), 'f')}",),
        )

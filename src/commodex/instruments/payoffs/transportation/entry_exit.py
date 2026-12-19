"""Entry-exit gas/power network tariff payoff (European TSO entry + exit + hub fees) (Section 22.2)."""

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

__all__ = ("EntryExitTariffPayoff",)


@dataclass(frozen=True, kw_only=True)
class EntryExitTariffPayoff(BaseTransportationPayoff):
    """Combines entry capacity/commodity charge + exit capacity/commodity charge + optional hub/VTP fee."""

    entry_quantity_key: str
    exit_quantity_key: str
    entry_tariff_rate: Decimal = Decimal("0")
    exit_tariff_rate: Decimal = Decimal("0")
    entry_fixed_charge: Decimal = Decimal("0")
    exit_fixed_charge: Decimal = Decimal("0")
    hub_fee: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "entry_quantity_key", _text(self.entry_quantity_key, "entry_quantity_key"))
        object.__setattr__(self, "exit_quantity_key", _text(self.exit_quantity_key, "exit_quantity_key"))
        for attr in ("entry_tariff_rate", "exit_tariff_rate", "entry_fixed_charge", "exit_fixed_charge", "hub_fee"):
            v = _exact_decimal(getattr(self, attr), attr)
            if v < Decimal("0"):
                raise ValueError(f"{attr} must be >= 0")
            object.__setattr__(self, attr, v)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q_in, ok_i = resolve_linear_input(context, self.entry_quantity_key)
        q_out, ok_o = resolve_linear_input(context, self.exit_quantity_key)
        if not ok_i or q_in is None or not ok_o or q_out is None:
            miss = [*([] if (ok_i and q_in is not None) else [self.entry_quantity_key]), *([] if (ok_o and q_out is not None) else [self.exit_quantity_key])]
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if (q_in is not None or q_out is not None) else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(miss),
            )
        entry_cost = self.entry_fixed_charge + q_in * self.entry_tariff_rate
        exit_cost = self.exit_fixed_charge + q_out * self.exit_tariff_rate
        total = entry_cost + exit_cost + self.hub_fee
        signed = apply_rounding(
            total * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=q_out * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"entry_cost={format(entry_cost.normalize(), 'f')}",
                f"exit_cost={format(exit_cost.normalize(), 'f')}",
            ),
        )

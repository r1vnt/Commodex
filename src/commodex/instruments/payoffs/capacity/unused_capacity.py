"""Unused capacity tracking ``max(Q_reserved - Q_utilised, 0)`` and UIOLI/unused charges (Section 22.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffResult
from .base import BaseCapacityPayoff

__all__ = ("UnusedCapacityPayoff",)


@dataclass(frozen=True, kw_only=True)
class UnusedCapacityPayoff(BaseCapacityPayoff):
    """Computes unused capacity ``max(Q_reserved - Q_utilised, 0)`` and optional fee/rebate per unused unit."""

    reserved_capacity: Decimal | None = None
    reserved_capacity_key: str | None = None
    utilised_capacity_key: str
    rate_per_unused_unit: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.reserved_capacity is not None:
            object.__setattr__(self, "reserved_capacity", _exact_decimal(self.reserved_capacity, "reserved_capacity"))
        if self.reserved_capacity_key is not None:
            object.__setattr__(self, "reserved_capacity_key", _text(self.reserved_capacity_key, "reserved_capacity_key"))
        if self.reserved_capacity is None and self.reserved_capacity_key is None:
            raise ValueError("UnusedCapacityPayoff requires reserved_capacity or reserved_capacity_key")
        object.__setattr__(self, "utilised_capacity_key", _text(self.utilised_capacity_key, "utilised_capacity_key"))
        object.__setattr__(self, "rate_per_unused_unit", _exact_decimal(self.rate_per_unused_unit, "rate_per_unused_unit"))

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q_res, ok_r = resolve_linear_input(
            context, self.reserved_capacity_key, static_value=self.reserved_capacity, is_parameter=True
        )
        q_use, ok_u = resolve_linear_input(context, self.utilised_capacity_key)
        if not ok_r or q_res is None or not ok_u or q_use is None:
            miss = [*([] if (ok_r and q_res is not None) else [self.reserved_capacity_key or "reserved_capacity"]), *([] if (ok_u and q_use is not None) else [self.utilised_capacity_key])]
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(miss),
            )
        unused = max(q_res - q_use, Decimal("0"))
        signed = apply_rounding(
            unused * self.rate_per_unused_unit * self.contract_multiplier * self.position_side.sign,
            self.rounding,
            unit=self.currency,
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=unused * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"unused_capacity={format(unused.normalize(), 'f')}",),
        )

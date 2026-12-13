"""Escalating contractual price specifications."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ....core.conventions.pricing.escalation import EscalationStep
from ..identifiers import _text
from .enums import EscalationMechanism, WindowOffsetUnit

__all__ = [
    "EscalationSpecification",
    "EscalationStep",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be an exact Decimal or int, not {type(value).__name__}")
    dec = Decimal(value)
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


@dataclass(frozen=True, slots=True)
class EscalationSpecification:
    """Declarative escalation rule governing time- or index-based price escalation."""

    mechanism: EscalationMechanism | str
    reference_index_id: str | None = None
    base_date: date | None = None
    base_index_level: Decimal | None = None
    rate_per_period: Decimal | None = None
    amount_per_period: Decimal | None = None
    period_unit: WindowOffsetUnit | str = WindowOffsetUnit.MONTHS
    periods_per_step: int = 12
    steps: tuple[EscalationStep, ...] = ()
    rate_cap: Decimal | None = None
    rate_floor: Decimal | None = None
    index_lag_periods: int = 0

    def __post_init__(self) -> None:
        mech = EscalationMechanism(self.mechanism)
        object.__setattr__(self, "mechanism", mech)
        ref_idx = _opt_text(self.reference_index_id, "reference_index_id")
        object.__setattr__(self, "reference_index_id", ref_idx)
        if self.base_date is not None and type(self.base_date) is not date:
            raise TypeError("base_date must be an exact date")
        if self.base_index_level is not None:
            lvl = _exact_decimal(self.base_index_level, "base_index_level")
            if lvl <= 0:
                raise ValueError("base_index_level must be strictly positive")
            object.__setattr__(self, "base_index_level", lvl)
        if self.rate_per_period is not None:
            object.__setattr__(self, "rate_per_period", _exact_decimal(self.rate_per_period, "rate_per_period"))
        if self.amount_per_period is not None:
            object.__setattr__(self, "amount_per_period", _exact_decimal(self.amount_per_period, "amount_per_period"))
        object.__setattr__(self, "period_unit", WindowOffsetUnit(self.period_unit))
        if isinstance(self.periods_per_step, bool) or not isinstance(self.periods_per_step, int) or self.periods_per_step < 1:
            raise ValueError("periods_per_step must be a positive integer")
        step_tuple = tuple(self.steps)
        if any(not isinstance(s, EscalationStep) for s in step_tuple):
            raise TypeError("steps must contain EscalationStep instances")
        object.__setattr__(self, "steps", step_tuple)
        if self.rate_cap is not None:
            object.__setattr__(self, "rate_cap", _exact_decimal(self.rate_cap, "rate_cap"))
        if self.rate_floor is not None:
            object.__setattr__(self, "rate_floor", _exact_decimal(self.rate_floor, "rate_floor"))
        if self.rate_cap is not None and self.rate_floor is not None and self.rate_floor > self.rate_cap:
            raise ValueError("rate_floor cannot exceed rate_cap")
        if isinstance(self.index_lag_periods, bool) or not isinstance(self.index_lag_periods, int) or self.index_lag_periods < 0:
            raise ValueError("index_lag_periods must be a non-negative integer")

        if mech is EscalationMechanism.INDEX_RATIO and ref_idx is None:
            raise ValueError("reference_index_id is required when mechanism='index_ratio'")
        if mech is EscalationMechanism.FIXED_RATE and self.rate_per_period is None:
            raise ValueError("rate_per_period is required when mechanism='fixed_rate'")
        if mech is EscalationMechanism.FIXED_AMOUNT and self.amount_per_period is None:
            raise ValueError("amount_per_period is required when mechanism='fixed_amount'")
        if mech is EscalationMechanism.STEPPED_SCHEDULE and not step_tuple:
            raise ValueError("steps is required when mechanism='stepped_schedule'")

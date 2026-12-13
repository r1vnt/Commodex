"""Contractual price escalation mechanisms (fixed rate, fixed increment, index ratio, stepped)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import cast

from ..enums import RoundingMode
from ..settlement.rounding import round_decimal
from .enums import EscalationMechanism

__all__ = [
    "EscalationRule",
    "EscalationStep",
    "evaluate_escalated_price",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


def _decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = True,
    allow_zero: bool = True,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    if not allow_zero and result == 0:
        raise ValueError(f"{name} must be non-zero")
    return result


@dataclass(frozen=True, slots=True)
class EscalationStep:
    """One dated contractual price in a stepped escalation schedule."""

    effective_date: date
    price: Decimal

    def __post_init__(self) -> None:
        _exact_date(self.effective_date, "effective_date")
        object.__setattr__(self, "price", _decimal(self.price, "price"))


@dataclass(frozen=True, slots=True)
class EscalationRule:
    """Contractual specification for price escalation over elapsed periods or indices."""

    mechanism: EscalationMechanism | str
    base_price: Decimal
    currency: str
    price_unit: str
    base_date: date | None = None
    rate_per_period: Decimal | None = None
    fixed_increment: Decimal | None = None
    index_id: str | None = None
    base_index_value: Decimal | None = None
    pass_through_fraction: Decimal = Decimal(1)
    steps: Iterable[EscalationStep] = ()
    cap_factor: Decimal | None = None
    floor_factor: Decimal | None = None
    rounding_mode: RoundingMode | str | None = None
    decimal_places: int | None = None

    def __post_init__(self) -> None:
        mech = EscalationMechanism(self.mechanism)
        object.__setattr__(self, "mechanism", mech)
        object.__setattr__(self, "base_price", _decimal(self.base_price, "base_price"))
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _text(self.price_unit, "price_unit"))
        if self.base_date is not None:
            _exact_date(self.base_date, "base_date")

        if self.rate_per_period is not None:
            object.__setattr__(
                self, "rate_per_period", _decimal(self.rate_per_period, "rate_per_period")
            )
        if self.fixed_increment is not None:
            object.__setattr__(
                self, "fixed_increment", _decimal(self.fixed_increment, "fixed_increment")
            )
        object.__setattr__(self, "index_id", _opt_text(self.index_id, "index_id"))
        if self.base_index_value is not None:
            object.__setattr__(
                self,
                "base_index_value",
                _decimal(
                    self.base_index_value, "base_index_value", allow_negative=False, allow_zero=False
                ),
            )
        object.__setattr__(
            self,
            "pass_through_fraction",
            _decimal(self.pass_through_fraction, "pass_through_fraction", allow_negative=False),
        )
        step_tuple = tuple(sorted(self.steps, key=lambda s: s.effective_date))
        if not all(isinstance(s, EscalationStep) for s in step_tuple):
            raise TypeError("steps must contain EscalationStep instances")
        if len({s.effective_date for s in step_tuple}) != len(step_tuple):
            raise ValueError("EscalationStep dates must be unique")
        object.__setattr__(self, "steps", step_tuple)

        if self.cap_factor is not None:
            object.__setattr__(
                self, "cap_factor", _decimal(self.cap_factor, "cap_factor", allow_negative=False)
            )
        if self.floor_factor is not None:
            object.__setattr__(
                self, "floor_factor", _decimal(self.floor_factor, "floor_factor", allow_negative=False)
            )
        if (
            self.cap_factor is not None
            and self.floor_factor is not None
            and self.floor_factor > self.cap_factor
        ):
            raise ValueError("floor_factor cannot exceed cap_factor")

        if mech is EscalationMechanism.FIXED_RATE and self.rate_per_period is None:
            raise ValueError("FIXED_RATE escalation requires rate_per_period")
        if mech is EscalationMechanism.FIXED_AMOUNT and self.fixed_increment is None:
            raise ValueError("FIXED_AMOUNT escalation requires fixed_increment")
        if mech is EscalationMechanism.INDEX_RATIO:
            if self.index_id is None or self.base_index_value is None:
                raise ValueError("INDEX_RATIO escalation requires index_id and base_index_value")
        if mech is EscalationMechanism.STEPPED_SCHEDULE and not step_tuple:
            raise ValueError("STEPPED_SCHEDULE escalation requires at least one EscalationStep")

        if self.rounding_mode is not None:
            object.__setattr__(self, "rounding_mode", RoundingMode(self.rounding_mode))
        if self.decimal_places is not None:
            if (
                isinstance(self.decimal_places, bool)
                or not isinstance(self.decimal_places, int)
                or self.decimal_places < 0
            ):
                raise ValueError("decimal_places must be a non-negative integer")


def evaluate_escalated_price(
    rule: EscalationRule,
    *,
    periods: int = 0,
    current_index_value: Decimal | int | None = None,
    effective_date: date | None = None,
) -> Decimal:
    """Compute the escalated contractual price under ``rule``."""
    if not isinstance(rule, EscalationRule):
        raise TypeError("rule must be an EscalationRule")
    mech = cast(EscalationMechanism, rule.mechanism)

    if mech is EscalationMechanism.FIXED_RATE:
        if isinstance(periods, bool) or not isinstance(periods, int) or periods < 0:
            raise ValueError("periods must be a non-negative integer")
        assert rule.rate_per_period is not None
        factor = (Decimal(1) + rule.rate_per_period) ** periods
        if rule.floor_factor is not None:
            factor = max(factor, rule.floor_factor)
        if rule.cap_factor is not None:
            factor = min(factor, rule.cap_factor)
        raw = rule.base_price * factor
    elif mech is EscalationMechanism.FIXED_AMOUNT:
        if isinstance(periods, bool) or not isinstance(periods, int) or periods < 0:
            raise ValueError("periods must be a non-negative integer")
        assert rule.fixed_increment is not None
        raw = rule.base_price + rule.fixed_increment * Decimal(periods)
    elif mech is EscalationMechanism.INDEX_RATIO:
        if current_index_value is None:
            raise ValueError("INDEX_RATIO escalation requires current_index_value")
        idx_now = _decimal(current_index_value, "current_index_value", allow_negative=False, allow_zero=False)
        assert rule.base_index_value is not None
        raw_ratio = idx_now / rule.base_index_value
        factor = Decimal(1) + rule.pass_through_fraction * (raw_ratio - Decimal(1))
        if rule.floor_factor is not None:
            factor = max(factor, rule.floor_factor)
        if rule.cap_factor is not None:
            factor = min(factor, rule.cap_factor)
        raw = rule.base_price * factor
    else:
        # EscalationMechanism.STEPPED_SCHEDULE
        if effective_date is None:
            raise ValueError("STEPPED_SCHEDULE escalation requires effective_date")
        target = _exact_date(effective_date, "effective_date")
        eligible = [step for step in rule.steps if step.effective_date <= target]
        raw = eligible[-1].price if eligible else rule.base_price

    if rule.decimal_places is not None:
        return round_decimal(
            raw,
            mode=rule.rounding_mode or RoundingMode.HALF_UP,
            decimal_places=rule.decimal_places,
        )
    return raw

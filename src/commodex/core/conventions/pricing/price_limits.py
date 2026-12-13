"""Contractual price ceilings (caps), floors, and collars."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import cast

from .enums import PriceLimitKind

__all__ = [
    "PriceLimitResult",
    "PriceLimitRule",
    "apply_price_limits",
]


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


@dataclass(frozen=True, slots=True)
class PriceLimitRule:
    """Contractual cap, floor, or collar applied to a constructed price."""

    kind: PriceLimitKind | str
    cap: Decimal | None = None
    floor: Decimal | None = None
    description: str = ""

    def __post_init__(self) -> None:
        kind = PriceLimitKind(self.kind)
        object.__setattr__(self, "kind", kind)
        cap_v = _decimal(self.cap, "cap") if self.cap is not None else None
        floor_v = _decimal(self.floor, "floor") if self.floor is not None else None
        if kind is PriceLimitKind.CAP:
            if cap_v is None or floor_v is not None:
                raise ValueError("CAP PriceLimitRule requires cap and forbids floor")
        elif kind is PriceLimitKind.FLOOR:
            if floor_v is None or cap_v is not None:
                raise ValueError("FLOOR PriceLimitRule requires floor and forbids cap")
        else:
            if cap_v is None or floor_v is None:
                raise ValueError("COLLAR PriceLimitRule requires both floor and cap")
            if floor_v > cap_v:
                raise ValueError("COLLAR floor cannot exceed cap")
        object.__setattr__(self, "cap", cap_v)
        object.__setattr__(self, "floor", floor_v)
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True)
class PriceLimitResult:
    """Auditable result of applying a contractual cap, floor, or collar."""

    raw_price: Decimal
    effective_price: Decimal
    was_capped: bool
    was_floored: bool
    adjustment: Decimal


def apply_price_limits(
    price: Decimal | int,
    rule: PriceLimitRule,
) -> PriceLimitResult:
    """Apply a contractual cap, floor, or collar to ``price``."""
    if not isinstance(rule, PriceLimitRule):
        raise TypeError("rule must be a PriceLimitRule")
    raw = _decimal(price, "price")
    effective = raw
    was_capped = False
    was_floored = False

    if rule.floor is not None and effective < rule.floor:
        effective = rule.floor
        was_floored = True
    if rule.cap is not None and effective > rule.cap:
        effective = rule.cap
        was_capped = True

    return PriceLimitResult(
        raw_price=raw,
        effective_price=effective,
        was_capped=was_capped,
        was_floored=was_floored,
        adjustment=effective - raw,
    )

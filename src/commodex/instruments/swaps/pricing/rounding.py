"""Rounding points: where a contract rounds, and in what order.

A contract may round at each fixing, at the average, at the converted
price, at the leg amount and at the net amount. Nothing is rounded before the
leg amount unless the contract says so, and the leg amount is rounded to the
payment currency's minor units unless stated.

The order matters. With legs of $1.005 and $2.013, rounding each leg first
gives a net of 2.01 - 1.01 = $1.00; rounding only the net gives
round(1.008) = $1.01. Which one applies is the swap's ``net_rounding`` term
(:class:`~commodex.instruments.swaps.enums.NetRounding`).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import (
    ROUND_CEILING,
    ROUND_DOWN,
    ROUND_FLOOR,
    ROUND_HALF_EVEN,
    ROUND_HALF_UP,
    ROUND_UP,
    Decimal,
)

from ..enums import NetRounding, RoundingPoint
from ..exceptions import InvalidSwapPriceRuleError

__all__ = [
    "ROUNDING_MODES",
    "RoundingStep",
    "net_amount",
    "round_at",
    "round_places",
]

ROUNDING_MODES = {"half_up": ROUND_HALF_UP, "half_even": ROUND_HALF_EVEN, "down": ROUND_DOWN, "up": ROUND_UP,
                  "floor": ROUND_FLOOR, "ceiling": ROUND_CEILING}


def round_places(value: Decimal, places: int | None, mode: str = "half_up") -> Decimal:
    """``value`` rounded to ``places`` decimals (unchanged when ``places`` is None)."""
    if places is None:
        return value
    if mode not in ROUNDING_MODES:
        raise InvalidSwapPriceRuleError(f"Rounding mode must be one of {sorted(ROUNDING_MODES)}")
    return value.quantize(Decimal(1).scaleb(-places), rounding=ROUNDING_MODES[mode])


@dataclass(frozen=True, slots=True, kw_only=True)
class RoundingStep:
    """One rounding the contract requires: a point, the decimal places and the mode."""

    point: RoundingPoint
    places: int
    mode: str = "half_up"

    def __post_init__(self):
        object.__setattr__(self, "point", RoundingPoint(self.point))
        if isinstance(self.places, bool) or not isinstance(self.places, int) or self.places < 0:
            raise InvalidSwapPriceRuleError("Rounding places is a non-negative int")
        if self.mode not in ROUNDING_MODES:
            raise InvalidSwapPriceRuleError(f"Rounding mode must be one of {sorted(ROUNDING_MODES)}")

    def apply(self, value: Decimal) -> Decimal:
        return round_places(value, self.places, self.mode)


def round_at(point: RoundingPoint | str, value: Decimal, steps: Iterable[RoundingStep]) -> Decimal:
    """``value`` rounded by the step stated for ``point``, if there is one."""
    point = RoundingPoint(point)
    stated = [s for s in steps if s.point is point]
    if len(stated) > 1:
        raise InvalidSwapPriceRuleError(f"Two roundings stated at {point.value}")
    return stated[0].apply(value) if stated else value


def net_amount(signed_unrounded: Iterable[Decimal], signed_rounded: Iterable[Decimal], *,
               rule: NetRounding | str, places: int, mode: str = "half_up") -> Decimal:
    """The net of several signed leg amounts under ``rule``.

    ``LEGS_THEN_NET`` sums the already rounded leg amounts (the result has
    no further rounding to do); ``NET_ONLY`` sums the unrounded amounts and
    rounds once.
    """
    rule = NetRounding(rule)
    if rule is NetRounding.LEGS_THEN_NET:
        return sum(signed_rounded, Decimal(0))
    return round_places(sum(signed_unrounded, Decimal(0)), places, mode)

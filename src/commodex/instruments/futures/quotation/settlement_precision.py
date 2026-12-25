"""Settlement price precision, kept apart from the trading tick.

Exchanges often publish settlement prices on a finer grid than trades may
use (a contract trading in 0.01 can settle in 0.0001), and some round a
calculated settlement such as an average. ``SettlementPrecision`` states
that grid and its source; it never applies to trade prices, which follow
the tick in ``ContractEconomics``.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal

from ..exceptions import FuturesValidationError, InvalidFuturesPriceError
from ..types import exact_decimal

__all__ = ["SettlementPrecision"]

_ROUNDING = {"half_up": ROUND_HALF_UP, "half_even": ROUND_HALF_EVEN}


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementPrecision:
    increment: Decimal  # the settlement price grid, e.g. 0.0001
    source: str  # the rule that states it
    rounding: str = "half_up"  # used only when a calculated settlement is rounded onto the grid

    def __post_init__(self):
        object.__setattr__(self, "increment", exact_decimal(self.increment, "increment", positive=True,
                                                            allow_zero=False))
        if not self.source:
            raise FuturesValidationError("State the rule that sets the settlement precision")
        if self.rounding not in _ROUNDING:
            raise FuturesValidationError(f"rounding is one of {', '.join(_ROUNDING)}")

    def is_on_grid(self, price) -> bool:
        value = exact_decimal(price, "price")
        return (value / self.increment) == (value / self.increment).to_integral_value()

    def check(self, price) -> Decimal:
        """``price`` if it lies on the settlement grid; published prices are never rounded silently."""
        value = exact_decimal(price, "price")
        if not self.is_on_grid(value):
            raise InvalidFuturesPriceError(f"Settlement price {value} is not a multiple of {self.increment} "
                                           f"({self.source})")
        return value

    def round(self, price) -> Decimal:
        """A calculated settlement (such as an average) rounded onto the grid under the stated rule."""
        value = exact_decimal(price, "price")
        steps = (value / self.increment).quantize(Decimal(1), rounding=_ROUNDING[self.rounding])
        return steps * self.increment

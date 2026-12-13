"""Minimum price increments (tick sizes), tiered tick tables, and tick-value derivation."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from ..enums import RoundingMode
from .price_scale import PriceScale, to_major_currency_price

__all__ = [
    "TickSizeRule",
    "TickSizeTier",
    "derive_tick_value",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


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
class TickSizeTier:
    """Price-band-specific minimum price increment (half-open ``[min_price, max_price)``)."""

    tick_size: Decimal
    min_price: Decimal | None = None
    max_price: Decimal | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "tick_size",
            _decimal(self.tick_size, "tick_size", allow_negative=False, allow_zero=False),
        )
        if self.min_price is not None:
            object.__setattr__(self, "min_price", _decimal(self.min_price, "min_price"))
        if self.max_price is not None:
            object.__setattr__(self, "max_price", _decimal(self.max_price, "max_price"))
        if (
            self.min_price is not None
            and self.max_price is not None
            and self.min_price >= self.max_price
        ):
            raise ValueError("TickSizeTier max_price must exceed min_price")

    def contains(self, price: Decimal) -> bool:
        return (self.min_price is None or self.min_price <= price) and (
            self.max_price is None or price < self.max_price
        )


@dataclass(frozen=True, slots=True)
class TickSizeRule:
    """Minimum price increment specification, with optional price-band tiers."""

    tick_size: Decimal
    tiers: Iterable[TickSizeTier] = ()
    unit_label: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "tick_size",
            _decimal(self.tick_size, "tick_size", allow_negative=False, allow_zero=False),
        )
        tier_tuple = tuple(self.tiers)
        if not all(isinstance(t, TickSizeTier) for t in tier_tuple):
            raise TypeError("tiers must contain TickSizeTier instances")
        object.__setattr__(self, "tiers", tier_tuple)
        object.__setattr__(self, "unit_label", _opt_text(self.unit_label, "unit_label"))

    def increment_for(self, price: Decimal | int | None = None) -> Decimal:
        """Return the applicable minimum price increment for ``price`` (or default ``tick_size``)."""
        if price is None or not self.tiers:
            return self.tick_size
        p = _decimal(price, "price")
        for tier in self.tiers:
            if tier.contains(p):
                return tier.tick_size
        return self.tick_size

    def is_valid_tick(self, price: Decimal | int) -> bool:
        """Return ``True`` if ``price`` is an exact integer multiple of its applicable tick size."""
        p = _decimal(price, "price")
        tick = self.increment_for(p)
        return Fraction(p) % Fraction(tick) == 0

    def ticks_between(self, start_price: Decimal | int, end_price: Decimal | int) -> Decimal:
        """Return signed number of default ticks from ``start_price`` to ``end_price``."""
        start = _decimal(start_price, "start_price")
        end = _decimal(end_price, "end_price")
        ratio = Fraction(end - start) / Fraction(self.tick_size)
        return Decimal(ratio.numerator) / Decimal(ratio.denominator)


def derive_tick_value(
    tick_size: Decimal | int,
    contract_size: Decimal | int,
    *,
    price_scale: PriceScale | None = None,
    rounding_mode: RoundingMode | str | None = None,
    decimal_places: int | None = None,
) -> Decimal:
    """Derive the monetary value of one minimum price tick in major settlement currency.

    For example, CBOT Corn with ``tick_size=Decimal("0.25")`` US cents/bushel,
    ``contract_size=5000`` bushels, and a ``US cents/bushel`` :class:`PriceScale`
    yields ``Decimal("12.50")`` USD per tick.
    """
    tick = _decimal(tick_size, "tick_size", allow_negative=False, allow_zero=False)
    size = _decimal(contract_size, "contract_size", allow_negative=False, allow_zero=False)
    if price_scale is not None:
        if not isinstance(price_scale, PriceScale):
            raise TypeError("price_scale must be a PriceScale")
        major_tick = to_major_currency_price(tick, price_scale)
    else:
        major_tick = tick
    raw = major_tick * size
    if decimal_places is None:
        return raw
    if isinstance(decimal_places, bool) or not isinstance(decimal_places, int) or decimal_places < 0:
        raise ValueError("decimal_places must be a non-negative integer")
    mode = RoundingMode.HALF_UP if rounding_mode is None else RoundingMode(rounding_mode)
    quantum = Decimal(1) if decimal_places == 0 else Decimal(1).scaleb(-decimal_places)
    return raw.quantize(quantum, rounding=mode.decimal_rounding)

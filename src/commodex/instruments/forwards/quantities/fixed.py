"""Absolute quantities, delivery rates, and fixed contractual quantities.

A forward's quantity is either an absolute amount (100,000 bbl, 87,600 MWh)
or a delivery rate (5,000 MMBtu/day, 10 MW). They are different types on
purpose: a rate only becomes an amount when integrated over a delivery
duration (:meth:`FlowRate.over`), and an amount spread over intervals stays
an amount per interval, never a rate.

Rate integration is exact: the rate's own time unit is used with exact
interval durations, so 5,000 MMBtu/day over 30 days is exactly 150,000 MMBtu.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction

from ....core.units import Q_
from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError

__all__ = [
    "ContractLots",
    "FlowRate",
    "LegQuantity",
    "MultiCommodityQuantity",
    "QuantityAmount",
    "contracted_total",
    "fixed_total",
]

# Exact lengths of the fixed time units a rate may be quoted per. Months and
# years are not fixed durations: quote those quantities as schedules.
_SECONDS = {
    "s": 1, "sec": 1, "second": 1, "min": 60, "minute": 60, "h": 3600, "hr": 3600, "hour": 3600,
    "d": 86400, "day": 86400, "wk": 604800, "week": 604800,
}


def _decimal(value: Fraction | Decimal) -> Decimal:
    """A readable Decimal for an exact value: whole numbers without exponent, else 28 significant digits."""
    if isinstance(value, Decimal):
        value = Fraction(value)
    if value.denominator == 1:
        return Decimal(value.numerator)
    return Decimal(value.numerator) / Decimal(value.denominator)


def _check_unit(unit: str) -> str:
    unit = _text(unit, "unit")
    try:
        Q_(Decimal(1), unit)
    except Exception as exc:
        raise ForwardValidationError(f"Unknown quantity unit {unit!r}") from exc
    return unit


@dataclass(frozen=True, slots=True)
class QuantityAmount:
    """An absolute quantity in one unit. Sign is allowed so amendments can carry signed changes.

    ``exact`` holds the exact rational value when ``magnitude`` can only be
    shown approximately (250/24 MWh); arithmetic uses it, so sums of many
    interval amounts stay exact.
    """

    magnitude: Decimal
    unit: str
    exact: Fraction | None = field(default=None, repr=False, compare=False)

    def __post_init__(self):
        if self.exact is not None:
            exact = Fraction(self.exact)
            object.__setattr__(self, "exact", exact)
            object.__setattr__(self, "magnitude", _decimal(exact))
        else:
            magnitude = _exact_decimal(self.magnitude, "quantity")
            object.__setattr__(self, "magnitude", magnitude)
            object.__setattr__(self, "exact", Fraction(magnitude))
        object.__setattr__(self, "unit", _check_unit(self.unit))

    @classmethod
    def from_fraction(cls, value: Fraction, unit: str) -> QuantityAmount:
        return cls(Decimal(0), unit, Fraction(value))

    def __eq__(self, other):
        if not isinstance(other, QuantityAmount):
            return NotImplemented
        return self.unit == other.unit and self.exact == other.exact

    def __hash__(self):
        return hash((self.unit, self.exact))

    def compatible(self, other) -> QuantityAmount:
        """``other``, checked to be a QuantityAmount in the same unit."""
        if not isinstance(other, QuantityAmount):
            raise ForwardValidationError("Expected a QuantityAmount")
        if other.unit != self.unit:
            raise ForwardValidationError(f"Convert {other.unit} to {self.unit} explicitly before combining")
        return other

    def __add__(self, other):
        return QuantityAmount.from_fraction(self.exact + self.compatible(other).exact, self.unit)

    def __sub__(self, other):
        return QuantityAmount.from_fraction(self.exact - self.compatible(other).exact, self.unit)

    def __neg__(self):
        return QuantityAmount.from_fraction(-self.exact, self.unit)

    def scaled(self, factor) -> QuantityAmount:
        if not isinstance(factor, Fraction):
            factor = Fraction(_exact_decimal(factor, "factor"))
        return QuantityAmount.from_fraction(self.exact * factor, self.unit)

    def to(self, unit: str) -> QuantityAmount:
        """The same quantity in a dimensionally compatible ``unit``."""
        unit = _check_unit(unit)
        if unit == self.unit:
            return self
        try:
            converted = Q_(self.magnitude, self.unit).to(unit).magnitude
        except Exception as exc:
            raise ForwardValidationError(f"Cannot convert {self.unit} to {unit}") from exc
        return QuantityAmount(Decimal(str(converted)), unit)

    @classmethod
    def zero(cls, unit: str) -> QuantityAmount:
        return cls(Decimal(0), unit)

    def is_zero(self) -> bool:
        return self.exact == 0


@dataclass(frozen=True, slots=True)
class FlowRate:
    """A delivery rate: an amount per fixed time unit (``bbl/day``) or a power (``MW``).

    ``volume_unit`` is what the rate delivers (``bbl``; ``MWh`` for ``MW``) and
    ``per_seconds`` the exact length of its time unit.
    """

    magnitude: Decimal
    unit: str
    volume_unit: str = ""
    per_seconds: int = 0

    def __post_init__(self):
        object.__setattr__(self, "magnitude", _exact_decimal(self.magnitude, "rate"))
        unit = _check_unit(self.unit)
        object.__setattr__(self, "unit", unit)
        if self.magnitude < 0:
            raise ForwardValidationError("A delivery rate must be non-negative")
        volume, per = _split_rate(unit)
        object.__setattr__(self, "volume_unit", volume)
        object.__setattr__(self, "per_seconds", per)

    def over(self, duration: timedelta) -> QuantityAmount:
        """The amount delivered at this rate over ``duration`` (exact)."""
        if not isinstance(duration, timedelta) or duration < timedelta():
            raise ForwardValidationError("Expected a non-negative delivery duration")
        micro = (duration.days * 86400 + duration.seconds) * 1_000_000 + duration.microseconds
        amount = Fraction(self.magnitude) * Fraction(micro, 1_000_000 * self.per_seconds)
        return QuantityAmount.from_fraction(amount, self.volume_unit)

    def over_hours(self, hours) -> QuantityAmount:
        amount = Fraction(self.magnitude) * Fraction(_exact_decimal(hours, "hours")) * 3600 / self.per_seconds
        return QuantityAmount.from_fraction(amount, self.volume_unit)

    @classmethod
    def implied(cls, amount: QuantityAmount, duration: timedelta, *, per: str = "hour") -> FlowRate:
        """The constant rate that delivers ``amount`` over ``duration``, quoted per ``per``."""
        if not isinstance(amount, QuantityAmount):
            raise ForwardValidationError("Expected a QuantityAmount")
        if per not in _SECONDS:
            raise ForwardValidationError(f"Unsupported rate time unit {per!r}")
        micro = (duration.days * 86400 + duration.seconds) * 1_000_000 + duration.microseconds
        if micro <= 0:
            raise ForwardValidationError("A rate needs a positive duration")
        rate = amount.exact * _SECONDS[per] * 1_000_000 / micro
        return cls(_decimal(rate), f"{amount.unit}/{per}")


def _split_rate(unit: str) -> tuple[str, int]:
    if "/" in unit:
        volume, _, per = unit.rpartition("/")
        if per in _SECONDS and volume:
            return _check_unit(volume), _SECONDS[per]
        raise ForwardValidationError(
            f"A rate must be quoted per a fixed time unit ({', '.join(sorted(_SECONDS))}), got {unit!r}")
    energy = unit[:-2] + "h_e" if unit.endswith("_e") else unit + "h"
    try:
        Q_(Decimal(1), unit).to("W" if not unit.endswith("_e") else "W_e")
        Q_(Decimal(1), energy)
    except Exception as exc:
        raise ForwardValidationError(f"{unit!r} is not a delivery rate: use amount per time, or a power unit") from exc
    return energy, 3600


def fixed_total(amount, unit: str) -> QuantityAmount:
    """A fixed total contractual quantity, e.g. ``fixed_total(100_000, "bbl")``."""
    total = QuantityAmount(amount, unit)
    if total.magnitude < 0:
        raise ForwardValidationError("A contracted quantity must be non-negative")
    return total


@dataclass(frozen=True, slots=True)
class ContractLots:
    """A fixed number of standardised lots, e.g. 20 lots of 1,000 bbl."""

    lots: int
    lot_size: QuantityAmount

    def __post_init__(self):
        if type(self.lots) is not int or self.lots < 0:
            raise ForwardValidationError("Lot count must be a non-negative whole number")
        if not isinstance(self.lot_size, QuantityAmount) or self.lot_size.magnitude <= 0:
            raise ForwardValidationError("Lot size must be a positive quantity")

    @property
    def total(self) -> QuantityAmount:
        return self.lot_size.scaled(self.lots)


def contracted_total(instrument) -> QuantityAmount:
    """The fixed total an instrument's quantity terms commit to (quantity x multiplier)."""
    definition = instrument.get_quantity_definition()
    if definition.quantity is None or not definition.unit:
        raise ForwardValidationError("The instrument has no fixed total quantity")
    amount = QuantityAmount(Decimal(str(definition.quantity)), definition.unit)
    if definition.multiplier is not None:
        amount = amount.scaled(Decimal(str(definition.multiplier)))
    return amount


@dataclass(frozen=True, slots=True)
class LegQuantity:
    """One commodity leg's own quantity, in its own unit."""

    leg_id: str
    commodity: str
    amount: QuantityAmount

    def __post_init__(self):
        object.__setattr__(self, "leg_id", _text(self.leg_id, "leg_id"))
        object.__setattr__(self, "commodity", _text(self.commodity, "commodity"))
        if not isinstance(self.amount, QuantityAmount) or self.amount.magnitude < 0:
            raise ForwardValidationError("A leg quantity must be a non-negative QuantityAmount")


@dataclass(frozen=True, slots=True)
class MultiCommodityQuantity:
    """Distinct quantities for separate legs. Legs are never summed across units or commodities."""

    legs: tuple[LegQuantity, ...]

    def __post_init__(self):
        legs = tuple(self.legs)
        if not legs or not all(isinstance(leg, LegQuantity) for leg in legs):
            raise ForwardValidationError("Expected one or more LegQuantity records")
        ids = [leg.leg_id for leg in legs]
        if len(set(ids)) != len(ids):
            raise ForwardValidationError("Leg ids must be unique")
        object.__setattr__(self, "legs", legs)

    def leg(self, leg_id: str) -> LegQuantity:
        for leg in self.legs:
            if leg.leg_id == leg_id:
                return leg
        raise ForwardValidationError(f"No leg {leg_id!r}")

    def commodities(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(leg.commodity for leg in self.legs))

    def total_for(self, commodity: str, unit: str | None = None) -> QuantityAmount:
        """Total of one commodity's legs, converted to ``unit`` (default: the first leg's unit)."""
        legs = [leg for leg in self.legs if leg.commodity == commodity]
        if not legs:
            raise ForwardValidationError(f"No legs for commodity {commodity!r}")
        unit = unit or legs[0].amount.unit
        total = QuantityAmount.zero(unit)
        for leg in legs:
            total = total + leg.amount.to(unit)
        return total

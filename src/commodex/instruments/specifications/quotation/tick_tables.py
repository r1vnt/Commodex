"""Effective-dated, context-specific price grids. Uncovered prices raise."""

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from fractions import Fraction
from math import ceil, floor
from types import MappingProxyType
from collections.abc import Mapping

from ....core.conventions import EffectivePeriod
from ....core.conventions.validation import _overlap
from ..identifiers import _text
from .enums import TickPurpose
from .price_units import PriceUnit
from .validation import decimal, increment

_SELECTORS = ("session", "order_type", "contract_id")


@dataclass(frozen=True, slots=True, kw_only=True)
class TickContext:
    effective_date: date | None = None
    maturity: date | None = None
    purpose: TickPurpose = TickPurpose.TRADING
    session: str | None = None
    order_type: str | None = None
    contract_id: str | None = None
    custom_increments: Mapping[str, Decimal] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "purpose", TickPurpose(self.purpose))
        for value in (self.effective_date, self.maturity):
            if value is not None and type(value) is not date:
                raise TypeError("Expected civil dates")
        for name in _SELECTORS:
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _text(getattr(self, name), name))
        values = {_text(k, "custom_id"): increment(v) for k, v in self.custom_increments.items()}
        object.__setattr__(self, "custom_increments", MappingProxyType(values))


def _active(period, day):
    return period == EffectivePeriod() or (day is not None and period.contains(day))


@dataclass(frozen=True, slots=True)
class TickSizeSpecification:
    """None means unrestricted unless custom_id names an external increment.

    Empty applies_to means ordinary execution only. Settlement, strike, spread,
    block and option premium rules require explicit purposes.
    """

    increment: Decimal | None
    quotation_unit: str
    currency: str
    grid_origin: Decimal = Decimal(0)
    applies_to: tuple[TickPurpose, ...] = ()
    effective_from: date | None = None
    effective_to: date | None = None
    maturity_period: EffectivePeriod = EffectivePeriod()
    session: str | None = None
    order_type: str | None = None
    contract_id: str | None = None
    custom_id: str | None = None

    def __post_init__(self):
        unit = PriceUnit(self.quotation_unit, self.currency)
        object.__setattr__(self, "quotation_unit", unit.quotation_unit)
        object.__setattr__(self, "currency", unit.currency)
        if self.increment is not None:
            object.__setattr__(self, "increment", increment(self.increment))
            if self.custom_id is not None:
                raise ValueError("Specify a fixed or external increment")
        object.__setattr__(self, "grid_origin", decimal(self.grid_origin, "grid_origin"))
        if isinstance(self.applies_to, str):
            raise TypeError("Supply a collection of tick purposes")
        object.__setattr__(self, "applies_to", tuple(map(TickPurpose, self.applies_to)))
        EffectivePeriod(self.effective_from, self.effective_to)
        if not isinstance(self.maturity_period, EffectivePeriod):
            raise TypeError("Expected an EffectivePeriod for maturities")
        for name in (*_SELECTORS, "custom_id"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _text(getattr(self, name), name))

    @property
    def purposes(self):
        return self.applies_to or (TickPurpose.TRADING,)

    @property
    def effective_period(self):
        return EffectivePeriod(self.effective_from, self.effective_to)

    def matches(self, context):
        return (
            context.purpose in self.purposes
            and _active(self.effective_period, context.effective_date)
            and _active(self.maturity_period, context.maturity)
            and all(getattr(self, key) in (None, getattr(context, key)) for key in _SELECTORS)
        )

    def resolve(self, context):
        if self.custom_id is None:
            return self
        if self.custom_id not in context.custom_increments:
            raise ValueError(f"Missing custom increment {self.custom_id}")
        return replace(self, increment=context.custom_increments[self.custom_id], custom_id=None)


@dataclass(frozen=True, slots=True)
class TickBand:
    tick: TickSizeSpecification
    lower: Decimal | None = None
    upper: Decimal | None = None
    include_lower: bool = True
    include_upper: bool = False

    def __post_init__(self):
        if not isinstance(self.tick, TickSizeSpecification):
            raise TypeError("Expected TickSizeSpecification")
        if type(self.include_lower) is not bool or type(self.include_upper) is not bool:
            raise TypeError("Band endpoint flags must be boolean")
        for key in ("lower", "upper"):
            if getattr(self, key) is not None:
                object.__setattr__(self, key, decimal(getattr(self, key), key))
        if self.lower is not None and self.upper is not None and self.lower >= self.upper:
            raise ValueError("Price band must have positive width")
        if self.tick.increment is None and self.tick.custom_id is None:
            if self.lower is not None or self.upper is not None:
                raise ValueError("An unrestricted grid must cover all prices")
        elif self.tick.increment is not None:
            low, high = self.limits()
            if low is not None and high is not None and low > high:
                raise ValueError("Band contains no grid prices")

    def contains(self, price):
        return (
            self.lower is None or price > self.lower or self.include_lower and price == self.lower
        ) and (
            self.upper is None or price < self.upper or self.include_upper and price == self.upper
        )

    def coordinate(self, price):
        return (Fraction(price) - Fraction(self.tick.grid_origin)) / Fraction(self.tick.increment)

    def limits(self):
        """Inclusive integer grid coordinates, independent of Decimal context."""
        low = high = None
        if self.lower is not None:
            x = self.coordinate(self.lower)
            low = ceil(x) if self.include_lower else floor(x) + 1
        if self.upper is not None:
            x = self.coordinate(self.upper)
            high = floor(x) if self.include_upper else ceil(x) - 1
        return low, high


def _conflict(left, right):
    for a, b in ((left, right), (right, left)):
        if a.upper is not None and b.lower is not None:
            if a.upper < b.lower or a.upper == b.lower and not (a.include_upper and b.include_lower):
                return False
    x, y = left.tick, right.tick
    return (
        not set(x.purposes).isdisjoint(y.purposes)
        and _overlap(x.effective_period, y.effective_period)
        and _overlap(x.maturity_period, y.maturity_period)
        and all(a is None or b is None or a == b for a, b in (
            (getattr(x, key), getattr(y, key)) for key in _SELECTORS
        ))
    )


@dataclass(frozen=True, slots=True)
class TickTable:
    bands: tuple[TickBand, ...]

    def __post_init__(self):
        bands = tuple(self.bands)
        if not bands or not all(isinstance(b, TickBand) for b in bands):
            raise ValueError("Supply one or more tick bands")
        if len({(b.tick.quotation_unit, b.tick.currency) for b in bands}) != 1:
            raise ValueError("Tick table mixes quotation units or currencies")
        for i, band in enumerate(bands):
            if any(_conflict(band, other) for other in bands[:i]):
                raise ValueError("Ambiguous overlapping tick bands")
        object.__setattr__(self, "bands", tuple(sorted(
            bands, key=lambda b: (b.lower is not None, b.lower)
        )))


TickGrid = TickSizeSpecification | TickTable


def active_bands(grid: TickGrid, context: TickContext | None):
    context = context or TickContext()
    if not isinstance(context, TickContext):
        raise TypeError("Expected TickContext")
    bands = grid.bands if isinstance(grid, TickTable) else (TickBand(grid),)
    result = tuple(
        replace(b, tick=b.tick.resolve(context)) if b.tick.custom_id else b
        for b in bands if b.tick.matches(context)
    )
    if not result:
        raise ValueError("No tick rule applies to this context")
    return result

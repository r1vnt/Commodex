"""Exact grid navigation over the union of applicable quotation bands.

A table counts successive admissible prices, including across gaps. Its zero
index is the first nonnegative grid price, or the last negative price if none
exists. A single grid counts from its declared origin. Inputs outside the
covered price ranges raise, so no fallback increment is inferred.
"""

from decimal import Decimal, localcontext
from fractions import Fraction
from math import ceil, floor

from ....core.conventions.settlement.rounding import round_to_tick as core_round
from .enums import RoundingMode
from .tick_tables import TickGrid, TickSizeSpecification, TickTable, active_bands
from .validation import decimal


def validate_tick_grid(grid: TickGrid) -> None:
    """Immutable grids validate their complete schedule during construction."""
    if not isinstance(grid, (TickSizeSpecification, TickTable)):
        raise TypeError("Expected a tick specification or table")


def _select(bands, price):
    if price is None:
        if len(bands) == 1 and bands[0].lower is None and bands[0].upper is None:
            return bands[0]
        raise ValueError("Supply a price for a banded grid")
    price = decimal(price)
    for band in bands:
        if band.contains(price):
            return band
    raise ValueError("Price outside covered tick bands")


def get_applicable_tick(grid: TickGrid, price=None, *, context=None) -> TickSizeSpecification:
    return _select(active_bands(grid, context), price).tick


def get_tick_size(grid: TickGrid, price=None, *, context=None) -> Decimal | None:
    return get_applicable_tick(grid, price, context=context).increment


def is_valid_tick_price(price, grid: TickGrid, *, context=None) -> bool:
    price = decimal(price)
    band = _select(active_bands(grid, context), price)
    return band.tick.increment is None or band.coordinate(price).denominator == 1


def _point(band, index):
    tick = band.tick
    origin, step = tick.grid_origin, tick.increment
    with localcontext() as ctx:
        ctx.prec = max(ctx.prec, len(str(abs(index))) + len(step.as_tuple().digits)
                       + len(origin.as_tuple().digits)
                       + abs(step.as_tuple().exponent - origin.as_tuple().exponent) + 2)
        return origin + step * index


def _neighbor(bands, price, up, strict=False):
    for band in (bands if up else reversed(bands)):
        low, high = band.limits()
        x = band.coordinate(price)
        if up:
            index = floor(x) + 1 if strict else ceil(x)
            if low is not None:
                index = max(low, index)
            if high is None or index <= high:
                return _point(band, index)
        else:
            index = ceil(x) - 1 if strict else floor(x)
            if high is not None:
                index = min(high, index)
            if low is None or index >= low:
                return _point(band, index)
    return None


def _require(value):
    if value is None:
        raise ValueError("No valid price in the requested direction")
    return value


def _discrete(bands):
    if bands[0].tick.increment is None:
        raise ValueError("Unrestricted prices have no discrete tick coordinates")


def _step(price, grid, context, up):
    price = decimal(price)
    bands = active_bands(grid, context)
    _select(bands, price)
    _discrete(bands)
    return _require(_neighbor(bands, price, up, strict=True))


def next_valid_price(price, grid: TickGrid, *, context=None) -> Decimal:
    return _step(price, grid, context, True)


def previous_valid_price(price, grid: TickGrid, *, context=None) -> Decimal:
    return _step(price, grid, context, False)


def round_to_tick(price, grid: TickGrid, *, mode=RoundingMode.HALF_UP, context=None) -> Decimal:
    mode = RoundingMode(mode)
    price = decimal(price)
    bands = active_bands(grid, context)
    band = _select(bands, price)
    tick = band.tick
    if tick.increment is None:
        return price
    if isinstance(grid, TickSizeSpecification):
        with localcontext() as ctx:
            values = (price, tick.grid_origin, tick.increment)
            ctx.prec = max(ctx.prec, max(v.adjusted() for v in values)
                           - min(v.as_tuple().exponent for v in values) + 4)
            return tick.grid_origin + core_round(price - tick.grid_origin, tick.increment, mode=mode)
    low = _neighbor(bands, price, False)
    high = _neighbor(bands, price, True)
    if mode == RoundingMode.FLOOR:
        return _require(low)
    if mode == RoundingMode.CEILING:
        return _require(high)
    if mode == RoundingMode.TOWARDS_ZERO:
        return _require(high if price < 0 else low)
    if low is None or high is None:
        return _require(high if low is None else low)
    midpoint = (Fraction(low) + Fraction(high)) / 2
    if price != midpoint:
        return high if price > midpoint else low
    if mode == RoundingMode.HALF_EVEN:
        return low if price_to_ticks(low, grid, context=context) % 2 == 0 else high
    return low if price < 0 else high


def floor_to_tick(price, grid: TickGrid, *, context=None) -> Decimal:
    return round_to_tick(price, grid, mode=RoundingMode.FLOOR, context=context)


def ceil_to_tick(price, grid: TickGrid, *, context=None) -> Decimal:
    return round_to_tick(price, grid, mode=RoundingMode.CEILING, context=context)


def _coordinates(grid, bands):
    """Assign contiguous tick indices without enumerating the price lattice."""
    _discrete(bands)
    if isinstance(grid, TickSizeSpecification):
        return ((bands[0], 0),)
    anchor = _neighbor(bands, Decimal(0), True)
    if anchor is None:
        anchor = _neighbor(bands, Decimal(0), False)
    offsets = []
    offset = 0
    previous_end = None
    zero = None
    for band in bands:
        low, high = band.limits()
        if previous_end is not None:
            offset = previous_end + 1 - low
        offsets.append((band, offset))
        if band.contains(anchor):
            zero = int(band.coordinate(anchor)) + offset
        if high is not None:
            previous_end = high + offset
    if zero is None:
        raise ValueError("No tick index anchor in the active grid")
    return tuple((band, offset - zero) for band, offset in offsets)


def price_to_ticks(price, grid: TickGrid, *, context=None) -> int:
    price = decimal(price)
    bands = active_bands(grid, context)
    selected = _select(bands, price)
    offset = next(k for band, k in _coordinates(grid, bands) if band is selected)
    index = selected.coordinate(price)
    if index.denominator != 1:
        raise ValueError("Off-grid price")
    return int(index) + offset


def ticks_to_price(ticks: int, grid: TickGrid, *, context=None) -> Decimal:
    if type(ticks) is not int:
        raise TypeError("Expected an integer tick count")
    for band, offset in _coordinates(grid, active_bands(grid, context)):
        low, high = band.limits()
        index = ticks - offset
        if (low is None or low <= index) and (high is None or index <= high):
            return _point(band, index)
    raise ValueError("Tick count outside covered grid")

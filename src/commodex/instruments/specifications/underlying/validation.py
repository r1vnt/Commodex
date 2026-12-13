"""Compatibility of price dimensions, without market prices or FX calculations."""

from ..quotation import PriceUnit
from ..identifiers import _text
from .enums import UnderlyingType


def validate_price_units(expected: PriceUnit, actual: PriceUnit, *, fx_benchmark_id=None):
    if expected.currency != actual.currency:
        if not fx_benchmark_id:
            raise ValueError("Currency mismatch requires an explicit FX benchmark")
        _text(fx_benchmark_id, "fx_benchmark_id")

    def dimensions(price):
        return {("[currency]" if key.startswith("[currency_") else key): power
                for key, power in price.unit.dimensionality.items()}

    if dimensions(expected) != dimensions(actual):
        raise ValueError("Incompatible underlying price units")


def validate_underlying(entry, *, expected=None, resolve=None):
    """Check declared price relationships, optionally resolving specification edges."""
    from ..enums import InstrumentType
    from .futures import FuturesUnderlying

    unit = entry.price_unit
    if entry.reference and resolve is not None:
        target = resolve(entry.reference)
        if isinstance(entry.source, FuturesUnderlying) and (
            target.product_id != entry.source.product_id or target.instrument_type != InstrumentType.FUTURE
        ):
            raise ValueError("Futures specification does not match the selected product")
        actual = getattr(target.quotation, "price_unit", None)
        if actual is None and (unit or expected):
            raise ValueError("Cannot verify the referenced quotation unit")
        if unit and actual:
            validate_price_units(unit, actual, fx_benchmark_id=entry.fx_benchmark_id)
        unit = unit or actual
    ratio = entry.underlying_type == UnderlyingType.RATIO
    common = None if ratio else unit or expected
    for component in entry.components:
        observed = validate_underlying(component, expected=common, resolve=resolve)
        common = common or observed
    if not ratio:
        unit = unit or common
    if expected and unit:
        validate_price_units(expected, unit, fx_benchmark_id=entry.fx_benchmark_id)
    return unit

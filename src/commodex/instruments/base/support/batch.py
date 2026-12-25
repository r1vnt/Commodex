"""Batch evaluation and exact batch arithmetic, shared by every instrument family.

Ordering
    :func:`ordered_map` evaluates sources in input order, optionally on worker
    threads in bounded chunks, and always yields results in input order.

Measures
    A :class:`Measure` reads one named value, with its unit (a currency or a
    quantity unit), from a result. A family supplies only its measures.

Exactness
    Money stays ``Decimal`` and totals per currency never mix currencies;
    rounding happens only when asked, once, on the total. Quantities convert
    with exact factors from the units' legal definitions and add as exact
    fractions. Missing values are listed, never counted as zero.

Axes
    :class:`ScenarioGrid` holds results on an explicit scenario axis (rows)
    and instrument axis (columns), with a missing-value mask per measure.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from fractions import Fraction
from itertools import islice
from types import MappingProxyType

from ..exceptions import InstrumentQuantityError, InstrumentResolutionError

__all__ = [
    "BatchItem",
    "Measure",
    "QuantityTotal",
    "ScenarioGrid",
    "aggregate_quantities",
    "capture",
    "conversion_factor",
    "exact_decimal_of",
    "exact_factor",
    "money_totals",
    "ordered_map",
    "source_key",
]


# --- Evaluation -------------------------------------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class BatchItem:
    index: int
    key: str
    result: object = None
    error: Exception | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


def ordered_map(function: Callable[[int, object], object], sources: Iterable, *, workers: int = 1,
                chunk_size: int = 256):
    """Yield ``function(index, source)`` for every source, in input order.

    With ``workers > 1`` sources are evaluated on threads in chunks of
    ``chunk_size``; only use that with thread-safe providers.
    """
    if any(type(n) is not int or n < 1 for n in (workers, chunk_size)):
        raise ValueError("Expected positive worker and chunk counts")
    indexed = enumerate(sources)
    if workers == 1:
        for index, source in indexed:
            yield function(index, source)
        return
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while chunk := tuple(islice(indexed, chunk_size)):
            yield from pool.map(lambda pair: function(*pair), chunk)


def capture(evaluate: Callable[[], object], *, describe: str, fail_fast: bool,
            error: type[Exception] = InstrumentResolutionError) -> tuple[object, Exception | None]:
    """``(result, None)`` or, unless ``fail_fast``, ``(None, error)`` with the original as its cause."""
    try:
        return evaluate(), None
    except Exception as exc:
        if fail_fast:
            raise
        wrapped = error(f"{describe} ({type(exc).__name__}: {exc})")
        wrapped.__cause__ = exc
        return None, wrapped


def source_key(source, index: int, paths: Iterable[str] = ("instrument_id", "instrument.instrument_id")) -> str:
    """The first identifier found along ``paths``, else ``#index``."""
    for path in paths:
        value = source
        for part in path.split("."):
            value = getattr(value, part, None)
        if value is not None:
            return str(value)
    return f"#{index}"


# --- Measures ---------------------------------------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class Measure:
    """A named value read from a result, with its unit; ``applies`` says which results carry it."""

    name: str
    read: Callable[[object], tuple[Decimal | None, str | None]]
    monetary: bool
    applies: Callable[[object], bool] | None = None

    def value_of(self, item) -> tuple[Decimal | None, str | None]:
        if not item.ok or (self.applies is not None and not self.applies(item.result)):
            return None, None
        return self.read(item.result)


def _lookup(measure, measures: Mapping[str, Measure]) -> Measure:
    if isinstance(measure, Measure):
        return measure
    try:
        return measures[measure]
    except KeyError:
        raise KeyError(f"Unknown measure {measure!r}; known: {', '.join(measures)}") from None


def money_totals(items: Iterable, measure, *, measures: Mapping[str, Measure] = MappingProxyType({}),
                 round_to_currency: bool = False, rounding: str = ROUND_HALF_EVEN
                 ) -> tuple[Mapping[str, Decimal], tuple[str, ...]]:
    """Exact totals per currency, plus the keys of items whose value is missing."""
    m = _lookup(measure, measures)
    if not m.monetary:
        raise TypeError(f"{m.name} is not a monetary measure")
    totals: dict[str, Decimal] = {}
    missing = []
    for item in items:
        value, currency = m.value_of(item)
        if value is None:
            missing.append(item.key)
            continue
        totals[currency] = totals.get(currency, Decimal(0)) + value
    if round_to_currency:
        from ....core.units.currencies import resolve_currency

        totals = {c: v.quantize(Decimal(1).scaleb(-resolve_currency(c).minor_digits), rounding=rounding)
                  for c, v in totals.items()}
    return MappingProxyType(dict(sorted(totals.items()))), tuple(missing)


# --- Quantities -------------------------------------------------------------------------------------------------------

# Exact sizes by legal definition, in the SI unit of each dimension, keyed by the unit registry's canonical name.
_F = Fraction
_EXACT = {
    "volume": {"meter ** 3": _F(1), "m3": _F(1), "liter": _F(1, 1000), "bbl": _F("0.158987294928"),
               "oil_barrel": _F("0.158987294928"), "gallon_petroleum": _F("0.003785411784")},
    "mass": {"kilogram": _F(1), "gram": _F(1, 1000), "metric_ton": _F(1000), "mt": _F(1000),
             "pound": _F("0.45359237"), "commodity_short_ton": _F("907.18474"),
             "commodity_long_ton": _F("1016.0469088"), "toz": _F("0.0311034768"), "ounce": _F("0.028349523125")},
    "energy": {"joule": _F(1), "megajoule": _F(10**6), "gigajoule": _F(10**9), "kilowatt_hour": _F(3_600_000),
               "megawatt_hour": _F(3_600_000_000), "gigawatt_hour": _F(3_600_000_000_000),
               "btu_it": _F("1055.05585262"), "MMBtu_it": _F("1055055852.62"), "therm_it": _F("105505585.262")},
}


def _canonical(unit: str) -> str:
    from ....core.units import Q_

    return str(Q_(1, unit).units)


def exact_factor(source: str, target: str, *, error: type[Exception] = InstrumentQuantityError) -> Fraction:
    """The factor from ``source`` to ``target`` as an exact fraction.

    Uses the legal-definition table when both units are in it and the unit
    registry agrees; otherwise the registry factor at 15 significant digits,
    all it holds. Incompatible units raise ``error``.
    """
    if source == target:
        return Fraction(1)
    from ....core.units import Q_

    try:
        registry = Q_(1, source).to(target).magnitude
    except Exception as exc:
        raise error(f"Cannot convert {source} to {target}") from exc
    a, b = _canonical(source), _canonical(target)
    for table in _EXACT.values():
        if a in table and b in table:
            exact = table[a] / table[b]
            if abs(Fraction(registry) - exact) <= exact * Fraction(1, 10**9):  # guard against a misnamed unit
                return exact
    return Fraction(Decimal(format(float(registry), ".15g")))


def exact_decimal_of(value: Fraction) -> Decimal:
    """Exact when the fraction terminates in base ten, else rounded to 28 significant digits."""
    denominator = value.denominator
    for prime in (2, 5):
        while denominator % prime == 0:
            denominator //= prime
    with localcontext() as ctx:
        ctx.prec = 200 if denominator == 1 else 28
        return Decimal(value.numerator) / Decimal(value.denominator)


def conversion_factor(source: str, target: str, **options) -> Decimal:
    """``exact_factor`` as a Decimal: exact when it terminates, otherwise 28 significant digits."""
    return exact_decimal_of(exact_factor(source, target, **options))


@dataclass(frozen=True, slots=True)
class QuantityTotal:
    commodity: str
    unit: str
    total: Decimal
    count: int
    missing: tuple[str, ...] = ()

    @property
    def complete(self) -> bool:
        return not self.missing


def aggregate_quantities(items: Iterable, measure, *, commodity_of: Callable[[object], str],
                         sign_of: Callable[[object], int] = lambda result: 1,
                         measures: Mapping[str, Measure] = MappingProxyType({}),
                         unit: str | Mapping[str, str] | None = None, signed: bool = False,
                         error: type[Exception] = InstrumentQuantityError) -> tuple[QuantityTotal, ...]:
    """Exact quantity totals per commodity, converted to one unit per commodity.

    ``unit`` is one unit for every commodity or a mapping by commodity; when
    omitted, each commodity totals in the unit of its first item. ``signed``
    applies ``sign_of`` (sales negative). Missing values are listed, not zeroed.
    """
    m = _lookup(measure, measures)
    if m.monetary:
        raise TypeError(f"{m.name} is not a quantity measure")
    groups: dict[str, list] = {}
    missing: dict[str, list[str]] = {}
    for item in items:
        if not item.ok or (m.applies is not None and not m.applies(item.result)):
            missing.setdefault("?", []).append(item.key)
            continue
        commodity = commodity_of(item.result)
        value, item_unit = m.value_of(item)
        if value is None:
            missing.setdefault(commodity, []).append(item.key)
            continue
        groups.setdefault(commodity, []).append((value * (sign_of(item.result) if signed else 1), item_unit))
    totals = []
    for commodity in sorted(set(groups) | set(missing)):
        entries = groups.get(commodity, [])
        target = unit.get(commodity) if isinstance(unit, Mapping) else unit
        target = target or (entries[0][1] if entries else "")
        total = exact_decimal_of(sum((Fraction(value) * exact_factor(u, target, error=error) for value, u in entries),
                                     Fraction(0)))
        totals.append(QuantityTotal(commodity, target, total, len(entries), tuple(missing.get(commodity, ()))))
    return tuple(totals)


# --- Scenarios --------------------------------------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class ScenarioGrid:
    """Results on explicit axes: ``cells[s][i]`` is scenario ``s``, instrument ``i``.

    Families subclass it to name their measures (:meth:`measures`) and the
    error raised when NumPy is unavailable (:meth:`missing_dependency`).
    """

    scenario_axis: tuple[str, ...]
    instrument_axis: tuple[str, ...]
    cells: tuple[tuple[BatchItem, ...], ...] = field(repr=False)

    def measures(self) -> Mapping[str, Measure]:
        return MappingProxyType({})

    def missing_dependency(self, message: str) -> Exception:
        return InstrumentResolutionError(message)

    def _measure(self, measure) -> Measure:
        return _lookup(measure, self.measures())

    @property
    def shape(self) -> tuple[int, int]:
        return len(self.scenario_axis), len(self.instrument_axis)

    def cell(self, scenario: str, instrument: str):
        return self.cells[self.scenario_axis.index(scenario)][self.instrument_axis.index(instrument)]

    def values(self, measure) -> tuple[tuple[Decimal | None, ...], ...]:
        m = self._measure(measure)
        return tuple(tuple(m.value_of(item)[0] for item in row) for row in self.cells)

    def units(self, measure) -> tuple[tuple[str | None, ...], ...]:
        m = self._measure(measure)
        return tuple(tuple(m.value_of(item)[1] for item in row) for row in self.cells)

    def mask(self, measure) -> tuple[tuple[bool, ...], ...]:
        """``True`` where the value is missing: the evaluation failed or the measure is undetermined."""
        return tuple(tuple(value is None for value in row) for row in self.values(measure))

    def totals(self, measure, **rounding) -> Mapping[str, tuple[Mapping[str, Decimal], tuple[str, ...]]]:
        """Per scenario: exact totals per currency and the instruments whose value is missing."""
        m = self._measure(measure)
        return MappingProxyType({name: money_totals(row, m, **rounding)
                                 for name, row in zip(self.scenario_axis, self.cells, strict=True)})

    def to_numpy(self, measure, *, as_float: bool = False):
        """``(values, mask)`` arrays of shape ``(scenarios, instruments)``. Needs NumPy.

        Values are an ``object`` array of Decimals (``None`` where missing);
        ``as_float=True`` is an explicit, lossy opt-in giving float64 with ``nan``.
        """
        try:
            import numpy as np
        except ImportError as exc:  # pragma: no cover - depends on the environment
            raise self.missing_dependency("ScenarioGrid.to_numpy needs NumPy: install commodex[numerical]") from exc
        grid = self.values(measure)
        mask = np.array(self.mask(measure), dtype=bool).reshape(self.shape)
        if as_float:
            values = np.array([[float("nan") if v is None else float(v) for v in row] for row in grid],
                              dtype=np.float64).reshape(self.shape)
        else:
            values = np.empty(self.shape, dtype=object)
            for s, row in enumerate(grid):
                for i, v in enumerate(row):
                    values[s, i] = v
        return values, mask

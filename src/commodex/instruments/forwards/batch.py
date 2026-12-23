"""Resolution of many forwards, and exact batch arithmetic (section 28).

Equivalence
    :func:`resolve_forwards` resolves each forward with the same engine call
    that :func:`~.resolution.resolve_forward` makes, so every item equals an
    independent resolution under the same context (the tests check this by
    result fingerprint). Batching changes speed, never answers.

Ordering
    Results come back in input order, also with worker threads, and every
    total is keyed and sorted deterministically.

Axes
    :func:`resolve_scenarios` returns a :class:`ScenarioGrid` with an explicit
    scenario axis (rows) and instrument axis (columns). A measure read from the
    grid gives a value grid and a *missing mask* of the same shape: a cell is
    missing when its forward failed or the measure is not yet determined (for
    example a balance awaiting a fixing). Missing cells are never zero.

Exactness
    Monetary and quantity values stay ``Decimal``. Totals are exact unless the
    caller asks for currency rounding, with an explicit rounding mode.
    :meth:`ScenarioGrid.to_numpy` needs NumPy (optional) and returns an
    ``object`` array of Decimals; floats are produced only with
    ``as_float=True``. Unit conversions use exact factors from the units'
    legal definitions (a barrel is exactly 0.158987294928 m³, a pound exactly
    0.45359237 kg, an international Btu exactly 1055.05585262 J) and add up
    as exact fractions. A pair outside that table falls back to the unit
    registry's factor at 15 significant digits, which is all it holds.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from fractions import Fraction
from itertools import islice
from types import MappingProxyType

from ...core.units import Q_
from ...core.units.currencies import resolve_currency
from .context import ForwardContext
from .exceptions import (
    ForwardResolutionError,
    InvalidForwardQuantityError,
    MissingForwardInputError,
)

__all__ = [
    "MEASURES",
    "ForwardBatchItem",
    "ForwardRequest",
    "Measure",
    "QuantityTotal",
    "Scenario",
    "ScenarioGrid",
    "aggregate_quantities",
    "conversion_factor",
    "exact_factor",
    "iter_resolve_forwards",
    "money_totals",
    "resolve_forwards",
    "resolve_scenarios",
]


# --- Requests and items ------------------------------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class ForwardRequest:
    """One forward with its own inputs and, optionally, its own context."""

    source: object
    inputs: object = None
    context: ForwardContext | None = None
    key: str | None = None
    leg_inputs: Mapping[str, object] | None = None

    def __post_init__(self):
        if self.leg_inputs is not None:
            object.__setattr__(self, "leg_inputs", MappingProxyType(dict(self.leg_inputs)))


@dataclass(frozen=True, slots=True)
class ForwardBatchItem:
    index: int
    key: str
    result: object = None
    error: ForwardResolutionError | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


def _inputs(value):
    from .resolution import ResolutionInputs

    if value is None or isinstance(value, ResolutionInputs):
        return value
    if isinstance(value, Mapping):
        return ResolutionInputs(**value)
    raise TypeError("Inputs must be ResolutionInputs or a mapping of its fields")


def _key(source, index) -> str:
    for path in ("instrument_id", "instrument.instrument_id", "contract.instrument.instrument_id", "structure_id"):
        value = source
        for part in path.split("."):
            value = getattr(value, part, None)
        if value is not None:
            return str(value)
    return f"#{index}"


def iter_resolve_forwards(sources: Iterable, context: ForwardContext, *, inputs=None, engine=None, workers: int = 1,
                          chunk_size: int = 256, fail_fast: bool = False):
    """Yield one :class:`ForwardBatchItem` per source, in input order.

    A source may be a forward, contract, structure or :class:`ForwardRequest`.
    ``inputs`` apply to every source without its own. Use ``workers > 1``
    only with thread-safe providers. With ``fail_fast`` the first failure
    raises; otherwise it is recorded on its item and the batch continues.
    """
    from .resolution.engine import _DEFAULT

    if any(type(n) is not int or n < 1 for n in (workers, chunk_size)):
        raise ValueError("Expected positive worker and chunk counts")
    resolver = engine or _DEFAULT
    shared = _inputs(inputs)

    def evaluate(pair):
        index, item = pair
        request = item if isinstance(item, ForwardRequest) else ForwardRequest(item)
        key = request.key or _key(request.source, index)
        try:
            own = _inputs(request.inputs)
            options = {"leg_inputs": {k: _inputs(v) for k, v in request.leg_inputs.items()}} if (
                request.leg_inputs) else {}
            result = resolver.resolve(request.source, request.context or context,
                                      own if own is not None else shared, **options)
            return ForwardBatchItem(index, key, result=result)
        except Exception as exc:
            if fail_fast:
                raise
            error = ForwardResolutionError(f"Resolution of {key} failed ({type(exc).__name__}: {exc})")
            error.__cause__ = exc
            return ForwardBatchItem(index, key, error=error)

    indexed = enumerate(sources)
    if workers == 1:
        yield from map(evaluate, indexed)
        return
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while chunk := tuple(islice(indexed, chunk_size)):
            yield from pool.map(evaluate, chunk)


def resolve_forwards(sources, context, **options) -> tuple[ForwardBatchItem, ...]:
    return tuple(iter_resolve_forwards(sources, context, **options))


# --- Measures ---------------------------------------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class Measure:
    """A named value read from a resolution, with its unit (a currency or a quantity unit)."""

    name: str
    read: Callable[[object], tuple[Decimal | None, str | None]]
    monetary: bool


def _money(path):
    def read(result):
        money = getattr(result.settlement, path)
        return (None, None) if money is None else (Decimal(money.amount), money.currency)
    return read


def _quantity(name):
    def read(result):
        q = result.quantities
        value = getattr(q, name)
        return (None, q.unit) if value is None else (Decimal(value), q.unit)
    return read


def _price(result):
    p = result.pricing
    return (None if p.unit_price is None else Decimal(p.unit_price)), p.quotation_unit


MEASURES: Mapping[str, Measure] = MappingProxyType({m.name: m for m in (
    Measure("balance", _money("balance"), True),
    Measure("consideration", _money("consideration"), True),
    Measure("unit_price", _price, False),
    Measure("contracted_quantity", _quantity("contracted"), False),
    Measure("payable_quantity", _quantity("payable"), False),
    Measure("delivered_quantity", _quantity("delivered"), False),
)})


def _measure(measure) -> Measure:
    if isinstance(measure, Measure):
        return measure
    try:
        return MEASURES[measure]
    except KeyError:
        raise KeyError(f"Unknown measure {measure!r}; known: {', '.join(MEASURES)}") from None


def _read(item: ForwardBatchItem, measure: Measure):
    if not item.ok or not hasattr(item.result, "settlement"):  # failed, or a structure (read its legs instead)
        return None, None
    return measure.read(item.result)


# --- Money ------------------------------------------------------------------------------------------------------------

def money_totals(items: Iterable[ForwardBatchItem], measure="balance", *, round_to_currency: bool = False,
                 rounding: str = ROUND_HALF_EVEN) -> tuple[Mapping[str, Decimal], tuple[str, ...]]:
    """Exact totals per currency, plus the keys of items whose value is missing.

    Currencies are never mixed. Rounding to each currency's minor unit happens
    only when asked for, once, on the total, with the given rounding mode.
    """
    m = _measure(measure)
    if not m.monetary:
        raise TypeError(f"{m.name} is not a monetary measure")
    totals: dict[str, Decimal] = {}
    missing = []
    for item in items:
        value, currency = _read(item, m)
        if value is None:
            missing.append(item.key)
            continue
        totals[currency] = totals.get(currency, Decimal(0)) + value
    if round_to_currency:
        totals = {c: v.quantize(Decimal(1).scaleb(-resolve_currency(c).minor_digits), rounding=rounding)
                  for c, v in totals.items()}
    return MappingProxyType(dict(sorted(totals.items()))), tuple(missing)


# --- Quantities -------------------------------------------------------------------------------------------------------

# Exact sizes by legal definition, in the SI unit of each dimension, keyed by the unit registry's canonical name.
_D = Fraction
_EXACT = {
    "volume": {"meter ** 3": _D(1), "m3": _D(1), "liter": _D(1, 1000), "bbl": _D("0.158987294928"), "oil_barrel": _D("0.158987294928"),
               "gallon_petroleum": _D("0.003785411784")},
    "mass": {"kilogram": _D(1), "gram": _D(1, 1000), "metric_ton": _D(1000), "mt": _D(1000),
             "pound": _D("0.45359237"), "commodity_short_ton": _D("907.18474"),
             "commodity_long_ton": _D("1016.0469088"), "toz": _D("0.0311034768"), "ounce": _D("0.028349523125")},
    "energy": {"joule": _D(1), "megajoule": _D(10**6), "gigajoule": _D(10**9), "kilowatt_hour": _D(3_600_000),
               "megawatt_hour": _D(3_600_000_000), "gigawatt_hour": _D(3_600_000_000_000),
               "btu_it": _D("1055.05585262"), "MMBtu_it": _D("1055055852.62"), "therm_it": _D("105505585.262")},
}


def _canonical(unit: str) -> str:
    return str(Q_(1, unit).units)


def exact_factor(source: str, target: str) -> Fraction:
    """The factor from ``source`` to ``target`` as an exact fraction.

    Uses the legal-definition table when both units are in it and the unit
    registry agrees with it; otherwise the registry factor at 15 significant
    digits. Incompatible units raise.
    """
    if source == target:
        return Fraction(1)
    try:
        registry = Q_(1, source).to(target).magnitude
    except Exception as exc:
        raise InvalidForwardQuantityError(f"Cannot convert {source} to {target}") from exc
    a, b = _canonical(source), _canonical(target)
    for table in _EXACT.values():
        if a in table and b in table:
            exact = table[a] / table[b]
            if abs(Fraction(registry) - exact) <= exact * Fraction(1, 10**9):  # guard against a misnamed unit
                return exact
    return Fraction(Decimal(format(float(registry), ".15g")))


def _decimal(value: Fraction) -> Decimal:
    """Exact when the fraction terminates in base ten, else rounded to 28 significant digits."""
    denominator = value.denominator
    for prime in (2, 5):
        while denominator % prime == 0:
            denominator //= prime
    with localcontext() as ctx:
        ctx.prec = 200 if denominator == 1 else 28
        return Decimal(value.numerator) / Decimal(value.denominator)


def conversion_factor(source: str, target: str) -> Decimal:
    """``exact_factor`` as a Decimal: exact when it terminates, otherwise 28 significant digits."""
    return _decimal(exact_factor(source, target))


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


def _commodity(result) -> str:
    instrument = getattr(result.contract, "instrument", None)
    return instrument.commodity.commodity_id if instrument is not None else "?"


def _direction(result) -> int:
    direction = str(getattr(getattr(result.contract, "direction", None), "value",
                            getattr(result.contract, "direction", "buy")))
    return -1 if direction == "sell" else 1


def aggregate_quantities(items: Iterable[ForwardBatchItem], *, measure="contracted_quantity",
                         unit: str | Mapping[str, str] | None = None, signed: bool = False) -> tuple[QuantityTotal, ...]:
    """Exact quantity totals per commodity, converted to one unit per commodity.

    ``unit`` is one unit for every commodity or a mapping by commodity; when
    omitted, each commodity totals in the unit of its first item (input
    order). Units of different dimensions raise rather than being added.
    ``signed`` makes sales negative. Missing values are listed, not zeroed.
    """
    m = _measure(measure)
    if m.monetary:
        raise TypeError(f"{m.name} is not a quantity measure")
    groups: dict[str, list] = {}
    missing: dict[str, list[str]] = {}
    for item in items:
        if not item.ok or not hasattr(item.result, "quantities"):
            missing.setdefault("?", []).append(item.key)
            continue
        commodity = _commodity(item.result)
        value, item_unit = _read(item, m)
        if value is None:
            missing.setdefault(commodity, []).append(item.key)
            continue
        groups.setdefault(commodity, []).append((value * (_direction(item.result) if signed else 1), item_unit))
    totals = []
    for commodity in sorted(set(groups) | set(missing)):
        entries = groups.get(commodity, [])
        target = unit.get(commodity) if isinstance(unit, Mapping) else unit
        target = target or (entries[0][1] if entries else "")
        total = _decimal(sum((Fraction(value) * exact_factor(u, target) for value, u in entries), Fraction(0)))
        totals.append(QuantityTotal(commodity, target, total, len(entries), tuple(missing.get(commodity, ()))))
    return tuple(totals)


# --- Scenarios --------------------------------------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class Scenario:
    """One row of a scenario grid: a context and, optionally, inputs for every forward."""

    name: str
    context: ForwardContext
    inputs: object = None


@dataclass(frozen=True, slots=True)
class ScenarioGrid:
    """Results on explicit axes: ``cells[s][i]`` is scenario ``s``, instrument ``i``."""

    scenario_axis: tuple[str, ...]
    instrument_axis: tuple[str, ...]
    cells: tuple[tuple[ForwardBatchItem, ...], ...] = field(repr=False)

    @property
    def shape(self) -> tuple[int, int]:
        return len(self.scenario_axis), len(self.instrument_axis)

    def cell(self, scenario: str, instrument: str) -> ForwardBatchItem:
        return self.cells[self.scenario_axis.index(scenario)][self.instrument_axis.index(instrument)]

    def values(self, measure) -> tuple[tuple[Decimal | None, ...], ...]:
        m = _measure(measure)
        return tuple(tuple(_read(item, m)[0] for item in row) for row in self.cells)

    def units(self, measure) -> tuple[tuple[str | None, ...], ...]:
        m = _measure(measure)
        return tuple(tuple(_read(item, m)[1] for item in row) for row in self.cells)

    def mask(self, measure) -> tuple[tuple[bool, ...], ...]:
        """``True`` where the value is missing: the forward failed or the measure is undetermined."""
        return tuple(tuple(value is None for value in row) for row in self.values(measure))

    def totals(self, measure="balance", **rounding) -> Mapping[str, tuple[Mapping[str, Decimal], tuple[str, ...]]]:
        """Per scenario: exact totals per currency and the instruments whose value is missing."""
        return MappingProxyType({name: money_totals(row, measure, **rounding)
                                 for name, row in zip(self.scenario_axis, self.cells, strict=True)})

    def to_numpy(self, measure, *, as_float: bool = False):
        """``(values, mask)`` arrays of shape ``(scenarios, instruments)``. Needs NumPy.

        Values are an ``object`` array of Decimals (``None`` where missing).
        ``as_float=True`` is an explicit, lossy opt-in: values become float64
        with ``nan`` where missing.
        """
        try:
            import numpy as np
        except ImportError as exc:  # pragma: no cover - depends on the environment
            raise MissingForwardInputError("ScenarioGrid.to_numpy needs NumPy: install commodex[numerical]") from exc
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


def resolve_scenarios(sources: Sequence, scenarios: Iterable[Scenario], *, inputs=None, engine=None,
                      workers: int = 1) -> ScenarioGrid:
    """Resolve every forward under every scenario. Each cell equals an independent resolution."""
    sources = tuple(sources)
    scenarios = tuple(scenarios)
    names = tuple(s.name for s in scenarios)
    if len(set(names)) != len(names):
        raise ValueError("Scenario names must be unique")
    rows = []
    for scenario in scenarios:
        shared = scenario.inputs if scenario.inputs is not None else inputs
        rows.append(resolve_forwards(sources, scenario.context, inputs=shared, engine=engine, workers=workers))
    keys = tuple(item.key for item in rows[0]) if rows else tuple(
        _key(getattr(s, "source", s), i) for i, s in enumerate(sources))
    if len(set(keys)) != len(keys):
        raise ValueError("Instrument keys must be unique; give ForwardRequest keys")
    return ScenarioGrid(names, keys, tuple(rows))

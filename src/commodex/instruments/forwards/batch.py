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

The ordering, measure, totals, unit and grid machinery is the shared
:mod:`commodex.instruments.base.support.batch`; Forwards supplies its
requests, its resolver call and its measures.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal
from fractions import Fraction
from types import MappingProxyType

from ..base.support import batch as _shared
from ..base.support.batch import Measure, QuantityTotal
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


ForwardBatchItem = _shared.BatchItem

_KEY_PATHS = ("instrument_id", "instrument.instrument_id", "contract.instrument.instrument_id", "structure_id")


def _inputs(value):
    from .resolution import ResolutionInputs

    if value is None or isinstance(value, ResolutionInputs):
        return value
    if isinstance(value, Mapping):
        return ResolutionInputs(**value)
    raise TypeError("Inputs must be ResolutionInputs or a mapping of its fields")


def _key(source, index) -> str:
    return _shared.source_key(source, index, _KEY_PATHS)


def iter_resolve_forwards(sources: Iterable, context: ForwardContext, *, inputs=None, engine=None, workers: int = 1,
                          chunk_size: int = 256, fail_fast: bool = False):
    """Yield one :class:`ForwardBatchItem` per source, in input order.

    A source may be a forward, contract, structure or :class:`ForwardRequest`.
    ``inputs`` apply to every source without its own. Use ``workers > 1``
    only with thread-safe providers. With ``fail_fast`` the first failure
    raises; otherwise it is recorded on its item and the batch continues.
    """
    from .resolution.engine import _DEFAULT

    resolver = engine or _DEFAULT
    shared = _inputs(inputs)

    def evaluate(index, item):
        request = item if isinstance(item, ForwardRequest) else ForwardRequest(item)
        key = request.key or _key(request.source, index)

        def run():
            own = _inputs(request.inputs)
            options = {"leg_inputs": {k: _inputs(v) for k, v in request.leg_inputs.items()}} if (
                request.leg_inputs) else {}
            return resolver.resolve(request.source, request.context or context,
                                    own if own is not None else shared, **options)

        result, error = _shared.capture(run, describe=f"Resolution of {key} failed", fail_fast=fail_fast,
                                        error=ForwardResolutionError)
        return ForwardBatchItem(index, key, result=result, error=error)

    yield from _shared.ordered_map(evaluate, sources, workers=workers, chunk_size=chunk_size)


def resolve_forwards(sources, context, **options) -> tuple[ForwardBatchItem, ...]:
    return tuple(iter_resolve_forwards(sources, context, **options))


# --- Measures ---------------------------------------------------------------------------------------------------------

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


def _is_forward(result) -> bool:  # a structure carries no measures of its own: read its legs instead
    return hasattr(result, "settlement")


MEASURES: Mapping[str, Measure] = MappingProxyType({m.name: m for m in (
    Measure("balance", _money("balance"), True, _is_forward),
    Measure("consideration", _money("consideration"), True, _is_forward),
    Measure("unit_price", _price, False, _is_forward),
    Measure("contracted_quantity", _quantity("contracted"), False, _is_forward),
    Measure("payable_quantity", _quantity("payable"), False, _is_forward),
    Measure("delivered_quantity", _quantity("delivered"), False, _is_forward),
)})


def _measure(measure) -> Measure:
    if isinstance(measure, Measure):
        return measure if measure.applies is not None else Measure(measure.name, measure.read, measure.monetary,
                                                                   _is_forward)
    try:
        return MEASURES[measure]
    except KeyError:
        raise KeyError(f"Unknown measure {measure!r}; known: {', '.join(MEASURES)}") from None


# --- Money ------------------------------------------------------------------------------------------------------------

def money_totals(items: Iterable[ForwardBatchItem], measure="balance", *, round_to_currency: bool = False,
                 rounding: str = ROUND_HALF_EVEN) -> tuple[Mapping[str, Decimal], tuple[str, ...]]:
    """Exact totals per currency, plus the keys of items whose value is missing.

    Currencies are never mixed. Rounding to each currency's minor unit happens
    only when asked for, once, on the total, with the given rounding mode.
    """
    return _shared.money_totals(items, _measure(measure), round_to_currency=round_to_currency, rounding=rounding)


# --- Quantities -------------------------------------------------------------------------------------------------------

def exact_factor(source: str, target: str) -> Fraction:
    """The factor from ``source`` to ``target`` as an exact fraction (see the shared batch module)."""
    return _shared.exact_factor(source, target, error=InvalidForwardQuantityError)


def conversion_factor(source: str, target: str) -> Decimal:
    """``exact_factor`` as a Decimal: exact when it terminates, otherwise 28 significant digits."""
    return _shared.conversion_factor(source, target, error=InvalidForwardQuantityError)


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
    quantity = Measure(m.name, m.read, m.monetary, lambda r: hasattr(r, "quantities") and (
        m.applies is None or m.applies(r)))
    return _shared.aggregate_quantities(items, quantity, commodity_of=_commodity, sign_of=_direction, unit=unit,
                                        signed=signed, error=InvalidForwardQuantityError)


# --- Scenarios --------------------------------------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class Scenario:
    """One row of a scenario grid: a context and, optionally, inputs for every forward."""

    name: str
    context: ForwardContext
    inputs: object = None


class ScenarioGrid(_shared.ScenarioGrid):
    """Results on explicit axes: ``cells[s][i]`` is scenario ``s``, instrument ``i``."""

    __slots__ = ()

    def measures(self) -> Mapping[str, Measure]:
        return MEASURES

    def _measure(self, measure) -> Measure:
        return _measure(measure)

    def missing_dependency(self, message: str) -> Exception:
        return MissingForwardInputError(message)

    def totals(self, measure="balance", **rounding):
        return super().totals(measure, **rounding)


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

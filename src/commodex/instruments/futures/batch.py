"""Settlement chains for many accounts, and exact totals across them.

The ordering, measure, totals and grid machinery is the shared
:mod:`commodex.instruments.base.support.batch`. Futures supplies its
requests, the call it makes for each one and its measures. Every item equals
building that chain on its own under the same inputs.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from types import MappingProxyType

from ..base.support import batch as _shared
from ..base.support.batch import BatchItem, Measure
from .exceptions import FuturesError
from .settlement.chain import SettlementChain, build_chain

__all__ = ["MEASURES", "ChainRequest", "build_chains", "iter_build_chains", "money_totals"]


@dataclass(frozen=True, slots=True)
class ChainRequest:
    """The keyword arguments of one :func:`~.settlement.chain.build_chain` call."""

    arguments: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "arguments", MappingProxyType(dict(self.arguments)))

    @property
    def key(self) -> str:
        return str(self.arguments.get("chain_id", "?"))


def iter_build_chains(requests: Iterable[ChainRequest | Mapping], *, shared: Mapping | None = None, workers: int = 1,
                      chunk_size: int = 256, fail_fast: bool = False):
    """One :class:`BatchItem` per request, in input order. ``shared`` arguments apply to every request."""
    common = dict(shared or {})

    def evaluate(index, request):
        request = request if isinstance(request, ChainRequest) else ChainRequest(request)
        result, error = _shared.capture(lambda: build_chain(**{**common, **request.arguments}),
                                        describe=f"Chain {request.key} failed", fail_fast=fail_fast,
                                        error=FuturesError)
        return BatchItem(index, request.key, result=result, error=error)

    yield from _shared.ordered_map(evaluate, requests, workers=workers, chunk_size=chunk_size)


def build_chains(requests, **options) -> tuple[BatchItem, ...]:
    return tuple(iter_build_chains(requests, **options))


def _is_chain(result) -> bool:
    return isinstance(result, SettlementChain)


def _paid(chain: SettlementChain):
    return chain.total_paid, chain.instrument.economics.currency


def _expected(chain: SettlementChain):
    total = chain.expected_total()
    return (None, None) if total is None else (Decimal(total), chain.instrument.economics.currency)


def _closing(chain: SettlementChain):
    settled = chain.last_settled()
    return (None, "contracts") if settled is None else (Decimal(settled.closing_holding), "contracts")


MEASURES: Mapping[str, Measure] = MappingProxyType({m.name: m for m in (
    Measure("variation_paid", _paid, True, _is_chain),
    Measure("expected_variation", _expected, True, _is_chain),
    Measure("closing_contracts", _closing, False, _is_chain),
)})


def money_totals(items, measure="variation_paid", **rounding):
    """Exact totals per currency, plus the keys of chains whose value is missing."""
    return _shared.money_totals(items, measure, measures=MEASURES, **rounding)

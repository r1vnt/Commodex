"""Resolution of many swaps, and exact totals across them.

The ordering, measure, totals and grid machinery is the shared
:mod:`commodex.instruments.base.support.batch`. Swaps supplies its requests,
the call it makes for each one and its measures. Every item equals resolving
that swap on its own under the same context and inputs.

Swaps in one portfolio usually repeat the same fixing schedules (every
January swap on one benchmark fixes on the same days). Those schedules are
built once and shared through :mod:`.schedules.fixing_cache`, keyed by
benchmark, period and calendar version; :func:`fixing_cache_stats` shows how
often they were reused.

Totals never net across parties: :func:`payable_totals` signs each payable
obligation from one stated party's side.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from decimal import Decimal
from types import MappingProxyType

from ..base.support import batch as _shared
from ..base.support.batch import BatchItem, Measure
from .exceptions import SwapError, SwapValidationError
from .resolution.engine import SwapResolutionInputs, resolve_swap
from .results.resolved_swap import ResolvedSwap
from .schedules.fixing_cache import (
    CacheStats,
    FixingScheduleCache,
    fixing_schedule_cache,
    use_fixing_cache,
)

__all__ = ["MEASURES", "SwapRequest", "clear_fixing_cache", "fixing_cache_stats", "iter_resolve_swaps",
           "money_totals", "payable_totals", "resolve_swaps"]


@dataclass(frozen=True, slots=True)
class SwapRequest:
    """One swap or trade to resolve, with its own inputs (``None`` uses the batch's shared inputs)."""

    item: object
    inputs: SwapResolutionInputs | None = None

    def key(self, index: int) -> str:
        return _shared.source_key(self.item, index, ("trade_id", "instrument_id", "instrument.instrument_id"))


def _with_perspective(inputs: SwapResolutionInputs | None, perspective) -> SwapResolutionInputs | None:
    if perspective is None:
        return inputs
    if inputs is None:
        return SwapResolutionInputs(perspective=perspective)
    if inputs.perspective is not None and inputs.perspective != perspective:
        raise SwapValidationError(f"The inputs already report for {inputs.perspective}, not {perspective}")
    return replace(inputs, perspective=perspective)


def iter_resolve_swaps(requests: Iterable, context, *, inputs: SwapResolutionInputs | None = None,
                       perspective=None, cache: FixingScheduleCache | None = None, workers: int = 1,
                       chunk_size: int = 256, fail_fast: bool = False):
    """One :class:`BatchItem` per request, in input order.

    A request is a swap, a trade or a :class:`SwapRequest`; ``inputs`` apply to
    every request that does not carry its own. ``perspective`` (a role, or a
    party for trades) is the side every result reports from, so
    :data:`MEASURES` ``payable_net`` has one sign. ``cache`` keeps this run's
    fixing schedules apart from the process-wide cache.
    """
    def evaluate(index, request):
        request = request if isinstance(request, SwapRequest) else SwapRequest(request)
        chosen = _with_perspective(request.inputs if request.inputs is not None else inputs, perspective)
        key = request.key(index)

        def run():
            if cache is None:
                return resolve_swap(request.item, context, chosen)
            with use_fixing_cache(cache):  # set inside the call so worker threads use it too
                return resolve_swap(request.item, context, chosen)

        result, error = _shared.capture(run, describe=f"Swap {key} failed", fail_fast=fail_fast, error=SwapError)
        return BatchItem(index, key, result=result, error=error)

    yield from _shared.ordered_map(evaluate, requests, workers=workers, chunk_size=chunk_size)


def resolve_swaps(requests, context, **options) -> tuple[BatchItem, ...]:
    return tuple(iter_resolve_swaps(requests, context, **options))


def _is_resolved(result) -> bool:
    return isinstance(result, ResolvedSwap)


def _signed(result: ResolvedSwap, party: str):
    """Payable obligations of ``result`` signed from ``party``'s side: received positive, paid negative."""
    for group in result.payable_groups:
        for obligation in group.output_obligations:
            amount = getattr(obligation, "amount", None)
            if amount is None:
                continue
            if obligation.receiver_id == party:
                yield obligation.currency, Decimal(amount)
            elif obligation.payer_id == party:
                yield obligation.currency, -Decimal(amount)


def _payable_net(result: ResolvedSwap):
    """Net payable from the resolved perspective; missing without one, or when it spans several currencies."""
    if result.perspective is None:
        return None, None
    totals: dict[str, Decimal] = {}
    for currency, amount in _signed(result, result.perspective_party or str(result.perspective)):
        totals[currency] = totals.get(currency, Decimal(0)) + amount
    if not totals:  # nothing payable yet: zero, in the swap's one payment currency if it has only one
        currencies = {p.currency for p in result.periods if p.currency}
        return (Decimal(0), currencies.pop()) if len(currencies) == 1 else (None, None)
    if len(totals) > 1:
        return None, None  # several currencies have no single total; use payable_totals
    ((currency, amount),) = totals.items()
    return amount, currency


def _unresolved_periods(result: ResolvedSwap):
    return Decimal(sum(1 for p in result.periods if p.gross_amount is None)), "periods"


def _open_requirements(result: ResolvedSwap):
    return Decimal(len(result.unresolved_requirements)), "requirements"


MEASURES: Mapping[str, Measure] = MappingProxyType({m.name: m for m in (
    Measure("payable_net", _payable_net, True, _is_resolved),
    Measure("unresolved_periods", _unresolved_periods, False, _is_resolved),
    Measure("open_requirements", _open_requirements, False, _is_resolved),
)})


def money_totals(items, measure="payable_net", **rounding):
    """Exact totals per currency, plus the keys of swaps whose value is missing."""
    return _shared.money_totals(items, measure, measures=MEASURES, **rounding)


def payable_totals(items: Iterable[BatchItem], party) -> tuple[Mapping[str, Decimal], tuple[str, ...]]:
    """Exact payable totals per currency from ``party``'s side, plus the keys of failed items.

    ``party`` is a party id, a party reference or (for swaps resolved without a
    trade record) a role. Only payable netting groups count: an unresolved
    group's gross amounts are information, never payments.
    """
    party = getattr(party, "party_id", party)
    party = str(getattr(party, "value", party))
    if not party:
        raise SwapValidationError("Payable totals are taken from one named party's side")
    totals: dict[str, Decimal] = {}
    failed = []
    for item in items:
        if not item.ok or not _is_resolved(item.result):
            failed.append(item.key)
            continue
        for currency, amount in _signed(item.result, party):
            totals[currency] = totals.get(currency, Decimal(0)) + amount
    return MappingProxyType(dict(sorted(totals.items()))), tuple(failed)


def fixing_cache_stats(cache: FixingScheduleCache | None = None) -> CacheStats:
    """Hits, misses and size of ``cache``, or of the cache in use here."""
    return (cache or fixing_schedule_cache()).stats()


def clear_fixing_cache(cache: FixingScheduleCache | None = None) -> None:
    (cache or fixing_schedule_cache()).clear()

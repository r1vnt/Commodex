"""Compression: several swaps replaced by fewer, with a link from each replacement to every original.

The replacement swaps are supplied (compression proposals come from the
parties or a compression service). This module checks them and records the
outcome:

* For every party, the remaining floating volume per benchmark and period
  must be the same before and after. A mismatch is refused unless
  ``require_equivalent=False``, in which case it is reported.
* Remaining fixed amounts may differ; compression usually settles the
  difference with a cash payment. The differences are reported per party,
  currency and period, never netted away.
* Each original swap ends with a compression version that links the
  replacements. Settled periods stay with the original.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType

from ..base import SwapTrade
from ..enums import AmendmentKind, LegKind, PeriodChange
from ..exceptions import InvalidSwapLifecycleError
from ..legs.fixed import base_fixed_price
from ..settlement.determination import PeriodStatus
from .amendments import SwapVersionHistory
from .termination import _ending_version

__all__ = [
    "CompressionResult",
    "ExposureDifference",
    "compress",
    "remaining_exposure",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class ExposureDifference:
    party_id: str
    measure: str  # "volume" or "fixed_amount"
    reference: str  # the benchmark key, or the currency for fixed amounts
    unit: str | None
    period_start: date
    period_end: date
    before: Decimal
    after: Decimal

    @property
    def difference(self) -> Decimal:
        return self.after - self.before


@dataclass(frozen=True, slots=True, kw_only=True)
class CompressionResult:
    compression_id: str
    effective_date: date
    histories: tuple[SwapVersionHistory, ...]  # each original, ended by its compression version
    replacements: tuple[SwapTrade, ...]
    links: Mapping[str, tuple[str, ...]]  # replacement trade id -> original trade ids
    volume_differences: tuple[ExposureDifference, ...]
    fixed_amount_differences: tuple[ExposureDifference, ...]

    @property
    def equivalent(self) -> bool:
        return not self.volume_differences


def _reference(leg) -> str:
    rule = leg.price_rule
    parts = [b.benchmark_id for b in rule.benchmarks] or ["formula" if rule.formula is not None else leg.kind.value]
    weights = ",".join(format(w, "f") for w in rule.weights)
    return f"{'+'.join(parts)}[{weights}]x{format(rule.multiplier, 'f')}" \
           f"/{getattr(rule.averaging, 'value', rule.averaging)}/lag{rule.lag_months}"


def remaining_exposure(trades: Sequence[SwapTrade], *, effective_date: date):
    """Signed remaining volume and fixed amount per party, from periods starting on or after the date.

    A party receiving a leg is long its volume (+), the payer short (-).
    Returns ``(volumes, fixed_amounts)``, each keyed by
    ``(party_id, reference, unit, period_start, period_end)``.
    """
    volumes: dict[tuple, Decimal] = {}
    fixed: dict[tuple, Decimal] = {}
    for trade in trades:
        inst = trade.instrument
        for leg in inst.legs:
            payer, receiver = trade.party(leg.payer).party_id, trade.party(leg.receiver).party_id
            for p in inst.periods(leg.leg_id):
                if p.accrual_start < effective_date:
                    continue
                if p.quantity is None:
                    raise InvalidSwapLifecycleError(
                        f"Period {p.period_id} of {inst.instrument_id} has no known volume to compress")
                if leg.kind is LegKind.FIXED:
                    rule = leg.price_rule
                    price = base_fixed_price(rule, p.accrual_start) * rule.multiplier + rule.differential
                    key = (str(leg.payment_currency), None, p.accrual_start, p.accrual_end)
                    amount = price * p.quantity
                    fixed[(receiver, *key)] = fixed.get((receiver, *key), Decimal(0)) + amount
                    fixed[(payer, *key)] = fixed.get((payer, *key), Decimal(0)) - amount
                    continue
                key = (_reference(leg), p.quantity_unit, p.accrual_start, p.accrual_end)
                volumes[(receiver, *key)] = volumes.get((receiver, *key), Decimal(0)) + p.quantity
                volumes[(payer, *key)] = volumes.get((payer, *key), Decimal(0)) - p.quantity
                if leg.price_rule.differential:
                    cash_key = (str(leg.payment_currency), None, p.accrual_start, p.accrual_end)
                    amount = leg.price_rule.differential * p.quantity
                    fixed[(receiver, *cash_key)] = fixed.get((receiver, *cash_key), Decimal(0)) + amount
                    fixed[(payer, *cash_key)] = fixed.get((payer, *cash_key), Decimal(0)) - amount
    return volumes, fixed


def _differences(before: Mapping, after: Mapping, measure: str) -> tuple[ExposureDifference, ...]:
    out = []
    for key in sorted(set(before) | set(after), key=lambda k: tuple(str(x) for x in k)):
        b, a = before.get(key, Decimal(0)), after.get(key, Decimal(0))
        if a != b:
            party, reference, unit, start, end = key
            out.append(ExposureDifference(party_id=party, measure=measure, reference=reference, unit=unit,
                                          period_start=start, period_end=end, before=b, after=a))
    return tuple(out)


def compress(originals: Sequence[tuple[SwapVersionHistory, Sequence[PeriodStatus]]],
             replacements: Sequence[SwapTrade], *, compression_id: str, effective_date: date,
             recorded_at: datetime, require_equivalent: bool = True) -> CompressionResult:
    """End ``originals`` and record ``replacements`` in their place.

    Each original is a version history with its trade, and its period
    statuses at the compression date. Fewer replacements than originals are
    expected; the same number or more is refused, since that is not a
    compression.
    """
    originals = tuple(originals)
    replacements = tuple(replacements)
    if len(originals) < 2:
        raise InvalidSwapLifecycleError("A compression replaces at least two swaps")
    if len(replacements) >= len(originals):
        raise InvalidSwapLifecycleError("A compression replaces swaps with fewer swaps")
    trades = []
    for history, _ in originals:
        if history.trade is None:
            raise InvalidSwapLifecycleError(f"Swap {history.instrument.instrument_id} has no trade record")
        trades.append(history.trade)
    original_ids = {t.instrument.instrument_id for t in trades}
    if len(original_ids) != len(trades):
        raise InvalidSwapLifecycleError("A swap appears twice among the originals")
    if original_ids & {t.instrument.instrument_id for t in replacements}:
        raise InvalidSwapLifecycleError("A replacement is a new swap, not one of the originals")

    vol_before, fixed_before = remaining_exposure(trades, effective_date=effective_date)
    vol_after, fixed_after = remaining_exposure(replacements, effective_date=effective_date)
    volume_diffs = _differences(vol_before, vol_after, "volume")
    if volume_diffs and require_equivalent:
        first = volume_diffs[0]
        raise InvalidSwapLifecycleError(
            f"The replacements change remaining floating volume ({len(volume_diffs)} differences; first: "
            f"{first.party_id} {first.reference} {first.period_start}: {first.before} -> {first.after})")
    replacement_ids = tuple(str(t.instrument.instrument_id) for t in replacements)
    histories = tuple(
        history.append(_ending_version(history, statuses, kind=AmendmentKind.COMPRESSION, effective_date=effective_date,
                                       recorded_at=recorded_at, amendment_id=compression_id,
                                       change=PeriodChange.TRANSFERRED, replaced_by=replacement_ids,
                                       details={"compression_id": compression_id}))
        for history, statuses in originals)
    original_trade_ids = tuple(str(t.trade_id) for t in trades)
    return CompressionResult(
        compression_id=compression_id, effective_date=effective_date, histories=histories,
        replacements=replacements,
        links=MappingProxyType({str(t.trade_id): original_trade_ids for t in replacements}),
        volume_differences=volume_diffs, fixed_amount_differences=_differences(fixed_before, fixed_after,
                                                                               "fixed_amount"))

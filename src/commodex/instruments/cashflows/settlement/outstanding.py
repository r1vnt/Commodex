"""What is still owed after allocation: balances per counterparty pair and an ageing ladder.

Both helpers read the positions of an :class:`~.allocation.AllocationResult`.
Positions do not carry parties, so :func:`outstanding_by_counterparty` also
takes the obligations the result was built from.

Amounts owed and amounts overpaid are kept apart, never netted: an overpaid
obligation is a credit to return or apply, not a reduction of what another
obligation still owes.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from types import MappingProxyType

from ..identifiers import CurrencyCode
from .allocation import AllocationResult, ObligationSettlementPosition, SettlementObligation

__all__ = (
    "AgeingBucket",
    "OutstandingBalance",
    "ageing_ladder",
    "outstanding_by_counterparty",
    "outstanding_positions",
    "overpaid_positions",
)

_ZERO = Decimal("0")


def outstanding_positions(result: AllocationResult) -> tuple[ObligationSettlementPosition, ...]:
    """Positions with something still owed, in position order."""
    return tuple(p for p in result.positions.values() if p.outstanding_amount > _ZERO)


def overpaid_positions(result: AllocationResult) -> tuple[ObligationSettlementPosition, ...]:
    """Positions paid beyond their effective due amount, in position order."""
    return tuple(p for p in result.positions.values() if p.is_overpaid)


@dataclass(frozen=True, slots=True, kw_only=True)
class OutstandingBalance:
    """Owed and overpaid totals between one payer and one receiver in one currency."""

    payer_id: str
    receiver_id: str
    currency: CurrencyCode
    outstanding: Decimal
    overpaid: Decimal
    obligation_keys: tuple[str, ...]


def outstanding_by_counterparty(
    obligations: Iterable[SettlementObligation],
    result: AllocationResult,
) -> tuple[OutstandingBalance, ...]:
    """One balance per (payer, receiver, currency) with anything owed or overpaid, sorted by those keys."""
    by_key = {ob.obligation_key: ob for ob in obligations}
    missing = sorted(set(result.positions) - set(by_key))
    if missing:
        raise KeyError(f"No obligation supplied for positions: {', '.join(missing)}")
    acc: dict[tuple[str, str, CurrencyCode], list] = {}
    for key, pos in result.positions.items():
        if pos.outstanding_amount == _ZERO:
            continue
        ob = by_key[key]
        row = acc.setdefault((ob.payer.party_id, ob.receiver.party_id, pos.currency), [_ZERO, _ZERO, []])
        if pos.outstanding_amount > _ZERO:
            row[0] += pos.outstanding_amount
        else:
            row[1] += pos.excess_credit_amount
        row[2].append(key)
    return tuple(
        OutstandingBalance(payer_id=p, receiver_id=r, currency=c, outstanding=v[0], overpaid=v[1],
                           obligation_keys=tuple(v[2]))
        for (p, r, c), v in sorted(acc.items(), key=lambda kv: (kv[0][0], kv[0][1], str(kv[0][2])))
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class AgeingBucket:
    """Outstanding amount in one currency whose due date is ``label`` days past."""

    label: str
    currency: CurrencyCode
    amount: Decimal
    obligation_keys: tuple[str, ...]


def _labels(bounds: Sequence[int]) -> list[tuple[str, int, int | None]]:
    if not bounds or any(b <= 0 for b in bounds) or list(bounds) != sorted(set(bounds)):
        raise ValueError("bounds must be strictly increasing positive day counts, e.g. (30, 60, 90)")
    out, lo = [], 1
    for b in bounds:
        out.append((f"{lo}-{b}", lo, b))
        lo = b + 1
    out.append((f"{bounds[-1]}+", bounds[-1] + 1, None))
    return out


def ageing_ladder(
    result: AllocationResult,
    *,
    as_of: date | None = None,
    bounds: Sequence[int] = (30, 60, 90),
) -> Mapping[CurrencyCode, tuple[AgeingBucket, ...]]:
    """Outstanding amounts per currency by days past due.

    Buckets are ``current`` (not yet past due), one per range in ``bounds``
    (``1-30``, ``31-60``, ...), the open-ended last bucket and ``undated``.
    Every bucket is listed, even when empty, so ladders line up across
    currencies. ``as_of`` defaults to the result's own date.
    """
    ref = result.as_of_date if as_of is None else as_of
    if type(ref) is not date:
        raise TypeError("as_of must be a datetime.date")
    ranges = _labels(bounds)
    labels = ["current", *(r[0] for r in ranges), "undated"]
    acc: dict[CurrencyCode, dict[str, list]] = {}
    for key, pos in result.positions.items():
        if pos.outstanding_amount <= _ZERO:
            continue
        if pos.due_date is None:
            label = "undated"
        else:
            days = (ref - pos.due_date).days
            label = "current" if days <= 0 else next(
                name for name, lo, hi in ranges if days >= lo and (hi is None or days <= hi)
            )
        cell = acc.setdefault(pos.currency, {n: [_ZERO, []] for n in labels})[label]
        cell[0] += pos.outstanding_amount
        cell[1].append(key)
    return MappingProxyType({
        c: tuple(AgeingBucket(label=n, currency=c, amount=acc[c][n][0], obligation_keys=tuple(acc[c][n][1]))
                 for n in labels)
        for c in sorted(acc, key=str)
    })

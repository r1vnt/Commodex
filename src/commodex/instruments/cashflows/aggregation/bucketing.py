"""Place cashflows into time buckets and build cumulative liquidity profiles.

Two kinds of bucket are supported:

* **Calendar buckets** (day, week, month, quarter, season, year, custom) come
  from :func:`~.buckets.assign_time_bucket` and depend only on the payment date.
* **Tenor buckets** are measured from an as-of date: "overdue", "0–7 days",
  "1–3 months" and so on. A ladder of :class:`TenorBucket` values covers this,
  for liquidity and maturity reporting.

:func:`bucket_cashflows` assigns cashflows, and :func:`bucket_profile` turns
the assignment into per-currency rows with a running cumulative net.
Cashflows without a payment date go into the ``"unscheduled"`` bucket rather
than being dropped.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from types import MappingProxyType

from ...specifications.identifiers import _text
from ..base import CashFlow
from ..identifiers import CashFlowId, CurrencyCode
from ..references import PartyReference
from .aggregator import _INACTIVE_STATUSES
from .buckets import CustomDateBucket, assign_time_bucket
from .enums import TimeBucketGranularity

__all__ = [
    "STANDARD_LIQUIDITY_LADDER",
    "UNSCHEDULED_BUCKET",
    "BucketAssignment",
    "BucketProfileRow",
    "TenorBucket",
    "assign_tenor_bucket",
    "bucket_cashflows",
    "bucket_profile",
    "validate_ladder",
]

UNSCHEDULED_BUCKET = "unscheduled"
_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True)
class TenorBucket:
    """Days from the as-of date, half-open ``[start_days, end_days)``.

    ``start_days=None`` is open to the past (overdue) and ``end_days=None`` is
    open to the future.
    """

    bucket_id: str
    start_days: int | None
    end_days: int | None
    label: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "bucket_id", _text(self.bucket_id, "bucket_id"))
        for name in ("start_days", "end_days"):
            v = getattr(self, name)
            if v is not None and (type(v) is not int):
                raise TypeError(f"TenorBucket.{name} must be int or None")
        if self.start_days is not None and self.end_days is not None and self.end_days <= self.start_days:
            raise ValueError(f"TenorBucket {self.bucket_id!r}: end_days must exceed start_days")

    def contains(self, days: int) -> bool:
        return (self.start_days is None or days >= self.start_days) and (
            self.end_days is None or days < self.end_days
        )


STANDARD_LIQUIDITY_LADDER: tuple[TenorBucket, ...] = (
    TenorBucket("overdue", None, 0, "Overdue"),
    TenorBucket("0-7D", 0, 8, "Up to 7 days"),
    TenorBucket("8D-1M", 8, 31, "8 days to 1 month"),
    TenorBucket("1M-3M", 31, 92, "1 to 3 months"),
    TenorBucket("3M-6M", 92, 183, "3 to 6 months"),
    TenorBucket("6M-1Y", 183, 366, "6 months to 1 year"),
    TenorBucket("1Y+", 366, None, "Over 1 year"),
)
"""Overdue, then 7 days, 1, 3, 6 and 12 months, then beyond. Day 0 is the as-of date."""


def validate_ladder(ladder: Sequence[TenorBucket]) -> tuple[TenorBucket, ...]:
    """Check buckets are ordered, contiguous, non-overlapping and uniquely named.

    Gaps are rejected, because a cashflow falling in one would vanish from the
    report. Returns the ladder as a tuple.
    """
    buckets = tuple(ladder)
    if not buckets:
        raise ValueError("Tenor ladder is empty")
    ids = [b.bucket_id for b in buckets]
    if len(set(ids)) != len(ids):
        raise ValueError("Tenor ladder bucket ids must be unique")
    for i, b in enumerate(buckets):
        if not isinstance(b, TenorBucket):
            raise TypeError(f"Expected TenorBucket, got {type(b).__name__}")
        if i and b.start_days is None:
            raise ValueError(f"Only the first bucket may be open to the past ({b.bucket_id!r})")
        if i < len(buckets) - 1:
            nxt = buckets[i + 1]
            if b.end_days is None:
                raise ValueError(f"Only the last bucket may be open to the future ({b.bucket_id!r})")
            if nxt.start_days != b.end_days:
                raise ValueError(
                    f"Tenor ladder is not contiguous between {b.bucket_id!r} and {nxt.bucket_id!r}"
                )
    return buckets


def assign_tenor_bucket(payment_date: date, as_of: date, ladder: Sequence[TenorBucket]) -> TenorBucket | None:
    """The bucket containing ``payment_date - as_of`` in days, or None if the ladder misses it."""
    if type(payment_date) is not date or type(as_of) is not date:
        raise TypeError("payment_date and as_of must be datetime.date")
    days = (payment_date - as_of).days
    for b in ladder:
        if b.contains(days):
            return b
    return None


@dataclass(frozen=True, slots=True)
class BucketAssignment:
    """The cashflows in one bucket, with bounds when the bucket has them."""

    bucket_id: str
    cashflows: tuple[CashFlow, ...]
    start_date: date | None = None
    end_date: date | None = None
    label: str | None = None

    @property
    def cashflow_ids(self) -> tuple[CashFlowId, ...]:
        return tuple(cf.cashflow_id for cf in self.cashflows)


def bucket_cashflows(
    cashflows: Iterable[CashFlow],
    *,
    granularity: TimeBucketGranularity | str | None = None,
    ladder: Sequence[TenorBucket] | None = None,
    as_of: date | None = None,
    custom_buckets: Sequence[CustomDateBucket] = (),
    summer_start_month: int = 4,
    winter_start_month: int = 10,
    exclude_inactive: bool = True,
) -> tuple[BucketAssignment, ...]:
    """Assign cashflows by calendar ``granularity`` or by tenor ``ladder`` from ``as_of``.

    Give exactly one of ``granularity`` or ``ladder``; a ladder needs ``as_of``.
    Buckets come back in time order, with ``"unscheduled"`` last. Calendar
    mode returns only non-empty buckets; ladder mode returns every rung, empty or
    not, so the report shape is stable. Uses the effective (adjusted) payment date.
    """
    if (granularity is None) == (ladder is None):
        raise ValueError("Give exactly one of granularity or ladder")
    flows = []
    for cf in cashflows:
        if not isinstance(cf, CashFlow):
            raise TypeError(f"Expected CashFlow, got {type(cf).__name__}")
        if not (exclude_inactive and cf.status in _INACTIVE_STATUSES):
            flows.append(cf)

    unscheduled: list[CashFlow] = []
    if ladder is not None:
        if as_of is None:
            raise ValueError("A tenor ladder needs as_of")
        rungs = validate_ladder(ladder)
        members: dict[str, list[CashFlow]] = {b.bucket_id: [] for b in rungs}
        for cf in flows:
            pay = cf.effective_payment_date
            if pay is None:
                unscheduled.append(cf)
                continue
            rung = assign_tenor_bucket(pay, as_of, rungs)
            (members[rung.bucket_id] if rung is not None else unscheduled).append(cf)
        out = [
            BucketAssignment(
                b.bucket_id, tuple(members[b.bucket_id]),
                as_of + timedelta(days=b.start_days) if b.start_days is not None else None,
                as_of + timedelta(days=b.end_days - 1) if b.end_days is not None else None,
                b.label,
            )
            for b in rungs
        ]
    else:
        gran = granularity if isinstance(granularity, TimeBucketGranularity) else TimeBucketGranularity(str(granularity))
        found: dict[str, tuple[date, date, list[CashFlow]]] = {}
        for cf in flows:
            tb = assign_time_bucket(
                cf.effective_payment_date, gran, custom_buckets=custom_buckets,
                summer_start_month=summer_start_month, winter_start_month=winter_start_month,
            )
            if tb is None:
                unscheduled.append(cf)
                continue
            found.setdefault(tb.bucket_id, (tb.start_date, tb.end_date, []))[2].append(cf)
        out = [
            BucketAssignment(bid, tuple(cfs), start, end)
            for bid, (start, end, cfs) in sorted(found.items(), key=lambda kv: (kv[1][0], kv[0]))
        ]
    if unscheduled:
        out.append(BucketAssignment(UNSCHEDULED_BUCKET, tuple(unscheduled)))
    return tuple(out)


@dataclass(frozen=True, slots=True)
class BucketProfileRow:
    """One bucket in one currency of a liquidity profile."""

    bucket_id: str
    currency: CurrencyCode
    inflows: Decimal
    outflows: Decimal
    net: Decimal
    cumulative_net: Decimal
    cashflow_count: int
    unresolved_count: int
    start_date: date | None = None
    end_date: date | None = None


def bucket_profile(
    buckets: Sequence[BucketAssignment],
    *,
    perspective_party: PartyReference | str | None = None,
) -> Mapping[CurrencyCode, tuple[BucketProfileRow, ...]]:
    """Per-currency rows in bucket order, with a running cumulative net.

    Every currency gets a row for every bucket, so cumulative lines align
    across currencies. Unresolved amounts are counted but add no value.
    """
    currencies = sorted({cf.currency for b in buckets for cf in b.cashflows}, key=str)
    out: dict[CurrencyCode, tuple[BucketProfileRow, ...]] = {}
    for ccy in currencies:
        rows = []
        running = _ZERO
        for b in buckets:
            inflow = outflow = _ZERO
            count = unresolved = 0
            for cf in b.cashflows:
                if cf.currency != ccy:
                    continue
                count += 1
                if perspective_party is not None and cf.payer is not None and cf.receiver is not None:
                    signed = cf.signed_amount_for_party(perspective_party)
                else:
                    signed = cf.signed_amount
                if signed is None:
                    unresolved += 1
                elif signed > 0:
                    inflow += signed
                else:
                    outflow -= signed
            running += inflow - outflow
            rows.append(BucketProfileRow(
                b.bucket_id, ccy, inflow, outflow, inflow - outflow, running, count, unresolved,
                b.start_date, b.end_date,
            ))
        out[ccy] = tuple(rows)
    return MappingProxyType(out)

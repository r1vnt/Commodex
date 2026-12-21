"""Deterministic payment-priority waterfall allocation with exact pari-passu pro-rata conservation."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from ...specifications.identifiers import _text
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference

__all__ = (
    "WaterfallTranche",
    "WaterfallAllocationEntry",
    "WaterfallResult",
    "allocate_payment_waterfall",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class WaterfallTranche:
    """Single obligation in a priority-of-payments waterfall (lower ``priority_rank`` paid first)."""

    tranche_id: str
    priority_rank: int
    obligation_amount: Decimal
    recipient: PartyReference
    cashflow_type: CashFlowType
    economic_purpose: EconomicPurpose | None = None
    label: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "tranche_id", _text(self.tranche_id, "tranche_id"))
        if isinstance(self.priority_rank, bool) or not isinstance(self.priority_rank, int) or self.priority_rank < 0:
            raise ValueError(f"priority_rank must be an int >= 0 (got {self.priority_rank!r})")
        amt = _exact_decimal(self.obligation_amount, "obligation_amount")
        if amt < Decimal("0"):
            raise ValueError(f"obligation_amount must be >= 0 (got {amt})")
        object.__setattr__(self, "obligation_amount", amt)
        cft = self.cashflow_type if isinstance(self.cashflow_type, CashFlowType) else CashFlowType(str(self.cashflow_type))
        object.__setattr__(self, "cashflow_type", cft)
        if self.label is not None:
            object.__setattr__(self, "label", _text(self.label, "label"))


@dataclass(frozen=True, slots=True, kw_only=True)
class WaterfallAllocationEntry:
    """Deterministic allocation outcome for a single waterfall tranche."""

    tranche_id: str
    priority_rank: int
    obligation_amount: Decimal
    allocated_amount: Decimal
    shortfall_amount: Decimal
    cashflow: CashFlow


@dataclass(frozen=True, slots=True, kw_only=True)
class WaterfallResult:
    """Complete auditable waterfall distribution conserving ``available_funds == total_allocated + residual_excess``."""

    available_funds: Decimal
    total_obligations: Decimal
    total_allocated: Decimal
    residual_excess_funds: Decimal
    total_shortfall: Decimal
    allocations: tuple[WaterfallAllocationEntry, ...]
    cashflows: tuple[CashFlow, ...]


def allocate_payment_waterfall(
    *,
    cashflow_id_prefix: str,
    instrument_id: InstrumentId | str,
    currency: CurrencyCode | str,
    payer: PartyReference,
    payment_date: date | None,
    available_funds: Decimal,
    tranches: Sequence[WaterfallTranche],
    decimal_places: int = 2,
    precision_policy: AmountPrecisionPolicy | None = None,
    provenance: AmountProvenance | None = None,
    perspective_party: PartyReference | str | None = None,
) -> WaterfallResult:
    """Allocate ``available_funds`` deterministically across ``tranches`` by ascending ``priority_rank``.

    Equal-priority tranches share insufficient rank funds pari-passu (pro-rata) with exact Decimal
    conservation (any rounding cent goes deterministically to the last tranche sorted by ``tranche_id``).
    """
    avail = _exact_decimal(available_funds, "available_funds")
    if avail < Decimal("0"):
        raise ValueError(f"available_funds must be >= 0 (got {avail})")
    ccy = CurrencyCode(str(currency))
    if not tranches:
        raise ValueError("tranches must be non-empty")

    seen: set[str] = set()
    by_rank: dict[int, list[WaterfallTranche]] = {}
    for t in tranches:
        if not isinstance(t, WaterfallTranche):
            raise TypeError("tranches must contain WaterfallTranche instances")
        if t.tranche_id in seen:
            raise ValueError(f"Duplicate tranche_id {t.tranche_id!r}")
        seen.add(t.tranche_id)
        by_rank.setdefault(t.priority_rank, []).append(t)

    quantum = Decimal(10) ** (-decimal_places)
    remaining = avail
    alloc_entries: list[WaterfallAllocationEntry] = []
    cashflows: list[CashFlow] = []

    for rank in sorted(by_rank.keys()):
        group = sorted(by_rank[rank], key=lambda item: item.tranche_id)
        rank_total_due = sum((t.obligation_amount for t in group), Decimal("0"))

        if remaining >= rank_total_due:
            rank_allocs = [t.obligation_amount for t in group]
            remaining -= rank_total_due
        elif remaining == Decimal("0") or rank_total_due == Decimal("0"):
            rank_allocs = [Decimal("0") for _ in group]
        else:
            # Pari-passu pro-rata allocation across equal-priority tranches with exact conservation
            pool = remaining
            running = Decimal("0")
            rank_allocs = []
            for idx, t in enumerate(group):
                if idx == len(group) - 1:
                    share = pool - running
                else:
                    share = (pool * t.obligation_amount / rank_total_due).quantize(quantum, rounding=ROUND_HALF_UP)
                    if share > pool - running:
                        share = pool - running
                    running += share
                rank_allocs.append(share)
            remaining = Decimal("0")

        for t, alloc_amt in zip(group, rank_allocs):
            shortfall = t.obligation_amount - alloc_amt
            meta = CashFlowMetadata(
                attributes={
                    "waterfall_tranche_id": t.tranche_id,
                    "waterfall_priority_rank": t.priority_rank,
                    "obligation_amount": str(t.obligation_amount),
                    "shortfall_amount": str(shortfall),
                }
            )
            cf = build_fixed_cashflow(
                FixedCashFlowSpec(
                    cashflow_id=CashFlowId(f"{cashflow_id_prefix}-{t.tranche_id}"),
                    instrument_id=instrument_id,
                    currency=ccy,
                    payer=payer,
                    receiver=t.recipient,
                    payment_date=payment_date,
                    fixed_amount=alloc_amt,
                    cashflow_type=t.cashflow_type,
                    economic_purpose=t.economic_purpose,
                    precision_policy=precision_policy,
                    provenance=provenance,
                    metadata=meta,
                ),
                perspective_party=perspective_party if perspective_party is not None else payer,
            )
            alloc_entries.append(
                WaterfallAllocationEntry(
                    tranche_id=t.tranche_id,
                    priority_rank=t.priority_rank,
                    obligation_amount=t.obligation_amount,
                    allocated_amount=alloc_amt,
                    shortfall_amount=shortfall,
                    cashflow=cf,
                )
            )
            cashflows.append(cf)

    total_obls = sum((e.obligation_amount for e in alloc_entries), Decimal("0"))
    total_alloc = sum((e.allocated_amount for e in alloc_entries), Decimal("0"))
    total_short = sum((e.shortfall_amount for e in alloc_entries), Decimal("0"))
    return WaterfallResult(
        available_funds=avail,
        total_obligations=total_obls,
        total_allocated=total_alloc,
        residual_excess_funds=remaining,
        total_shortfall=total_short,
        allocations=tuple(alloc_entries),
        cashflows=tuple(cashflows),
    )

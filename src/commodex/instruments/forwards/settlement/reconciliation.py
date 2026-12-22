"""Corrections to settled amounts and reconciliation against payments actually made.

A correction never edits the original settlement. It records the corrected
amount, pays the difference as its own cashflow linked back to the original,
and keeps both. :class:`SettlementHistory` gives the amount currently in
force for each settlement, and :func:`reconcile_forward_settlements` checks
the cashflows against supplied payment events using the shared Cashflows
reconciliation.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from ...cashflows.enums import EconomicPurpose
from ...cashflows.metadata import CashFlowMetadata, RevisionLink
from ...cashflows.money import Money
from ...cashflows.settlement import SettlementObligation, reconcile_settlements
from ..exceptions import ForwardValidationError
from .cash import cash_transfer
from .records import ForwardSettlement, SettlementKind, SettlementStatus

__all__ = ["SettlementHistory", "correct_settlement", "reconcile_forward_settlements"]


def correct_settlement(original: ForwardSettlement, corrected: Money, *, correction_id: str, payment_date,
                       reason: str) -> ForwardSettlement:
    """Pay ``corrected - original`` as a linked correction; the original record is unchanged."""
    if not original.is_resolved:
        raise ForwardValidationError("Only a determined settlement can be corrected")
    if not isinstance(corrected, Money) or corrected.currency != original.amount.currency:
        raise ForwardValidationError("The corrected amount must be in the settlement currency")
    if not reason or not reason.strip():
        raise ForwardValidationError("State why the settlement is corrected")
    if correction_id == original.settlement_id:
        raise ForwardValidationError("Use a distinct correction id")
    difference = corrected - original.amount
    flows, obligations = (), ()
    if difference.amount != 0:
        prior = original.cashflows[-1].cashflow_id if original.cashflows else None
        meta = CashFlowMetadata(revision=RevisionLink(prior_cashflow_id=prior, revision_reason=reason))
        obligation, flow = cash_transfer(
            cashflow_id=f"{correction_id}:cashflow", obligation_id=f"{correction_id}:payment",
            instrument_id=original.instrument_id, amount=difference, perspective=original.perspective,
            counterparty=original.counterparty, payment_date=payment_date,
            cashflow_type=original.cashflows[-1].cashflow_type if original.cashflows else "forward_settlement",
            purpose=EconomicPurpose.REFUND_OR_CORRECTION, metadata=meta,
            attributes={"corrects": original.settlement_id, "corrected_amount": corrected.amount},
        )
        flows, obligations = (flow,), (obligation,)
    return ForwardSettlement(
        settlement_id=correction_id, kind=SettlementKind.CORRECTION, status=SettlementStatus.FINAL,
        instrument_id=original.instrument_id, perspective=original.perspective, counterparty=original.counterparty,
        amount=difference, payment_date=payment_date, period_id=original.period_id,
        supersedes=original.settlement_id, cashflows=flows, obligations=obligations,
    )


@dataclass(frozen=True, slots=True)
class SettlementHistory:
    """Every settlement record, kept in the order supplied."""

    records: tuple[ForwardSettlement, ...] = ()

    def __post_init__(self):
        records = tuple(self.records)
        if not all(isinstance(r, ForwardSettlement) for r in records):
            raise ForwardValidationError("Expected forward settlements")
        ids = [r.settlement_id for r in records]
        if len(ids) != len(set(ids)):
            raise ForwardValidationError("Duplicate settlement id")
        known = set()
        for record in records:
            if record.supersedes is not None and record.supersedes not in known:
                raise ForwardValidationError(f"{record.settlement_id} adjusts an unknown settlement")
            known.add(record.settlement_id)
        object.__setattr__(self, "records", records)

    def add(self, record: ForwardSettlement) -> SettlementHistory:
        return replace(self, records=(*self.records, record))

    def root(self, settlement_id: str) -> str:
        by_id = {r.settlement_id: r for r in self.records}
        while by_id[settlement_id].supersedes is not None:
            settlement_id = by_id[settlement_id].supersedes
        return settlement_id

    def chain(self, settlement_id: str) -> tuple[ForwardSettlement, ...]:
        """The original settlement and every adjustment or correction to it."""
        root = self.root(settlement_id)
        return tuple(r for r in self.records if self.root(r.settlement_id) == root)

    def amount_in_force(self, settlement_id: str) -> Money | None:
        """Original plus all adjustments; ``None`` while any part is unresolved."""
        chain = self.chain(settlement_id)
        if any(not r.is_resolved for r in chain):
            return None
        total = chain[0].amount
        for record in chain[1:]:
            total = total + record.amount
        return total

    def is_final(self, settlement_id: str) -> bool:
        chain = self.chain(settlement_id)
        return all(r.is_resolved for r in chain) and chain[-1].status is SettlementStatus.FINAL

    @property
    def unresolved(self) -> tuple[ForwardSettlement, ...]:
        return tuple(r for r in self.records if not r.is_resolved)

    @property
    def cashflows(self):
        return tuple(flow for r in self.records for flow in r.cashflows)


def reconcile_forward_settlements(history: SettlementHistory, events=(), *, as_of_date, **options):
    """Match payment events to the settlement cashflows; amounts owed are never netted away."""
    if not isinstance(history, SettlementHistory):
        raise ForwardValidationError("Supply a settlement history")
    obligations = tuple(SettlementObligation.from_cashflow(flow) for flow in history.cashflows)
    return reconcile_settlements(obligations, tuple(events), as_of_date=as_of_date, **options)

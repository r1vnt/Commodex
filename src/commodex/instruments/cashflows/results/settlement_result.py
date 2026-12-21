"""Result objects for confirmed, allocated, outstanding, and excess-credit settlement positions."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ..enums import DueStatus
from ..identifiers import CurrencyCode
from ..settlement.allocation import (
    AllocationResult,
    ObligationSettlementPosition,
    PaymentExcessCredit,
    SettlementAllocationEntry,
)
from .diagnostics import CashFlowDiagnostics, DiagnosticMessage, DiagnosticSeverity

__all__ = (
    "AllocationResult",
    "ObligationSettlementPosition",
    "PaymentExcessCredit",
    "SettlementAllocationEntry",
    "SettlementResult",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class SettlementResult:
    """High-level immutable settlement result summarizing confirmed allocations, outstanding balances, and overpayments."""

    as_of_date: date
    allocation_result: AllocationResult
    diagnostics: CashFlowDiagnostics = field(default_factory=CashFlowDiagnostics)

    @classmethod
    def from_allocation_result(
        cls,
        result: AllocationResult,
        *,
        diagnostics: CashFlowDiagnostics | None = None,
    ) -> SettlementResult:
        if not isinstance(result, AllocationResult):
            raise TypeError(f"Expected AllocationResult, got {type(result).__name__}")
        msgs: list[DiagnosticMessage] = []
        for pos in result.positions.values():
            if pos.is_overpaid:
                msgs.append(
                    DiagnosticMessage(
                        code="OBLIGATION_OVERPAID",
                        severity=DiagnosticSeverity.WARNING,
                        message=(
                            f"Obligation {pos.obligation_key} overpaid by {pos.excess_credit_amount} {pos.currency}"
                        ),
                        cashflow_id=pos.cashflow_id,
                        obligation_id=pos.obligation_id,
                    )
                )
            elif pos.due_status is DueStatus.OVERDUE and pos.outstanding_amount > _ZERO:
                msgs.append(
                    DiagnosticMessage(
                        code="OBLIGATION_OVERDUE",
                        severity=DiagnosticSeverity.WARNING,
                        message=(
                            f"Obligation {pos.obligation_key} is overdue with {pos.outstanding_amount} {pos.currency} unpaid"
                        ),
                        cashflow_id=pos.cashflow_id,
                        obligation_id=pos.obligation_id,
                    )
                )
        for cred in result.excess_credits:
            msgs.append(
                DiagnosticMessage(
                    code="UNALLOCATED_EXCESS_CREDIT",
                    severity=DiagnosticSeverity.WARNING,
                    message=(
                        f"Payment {cred.payment_id} retains unallocated credit of "
                        f"{cred.unallocated_amount} {cred.currency}"
                    ),
                )
            )
        auto_diag = CashFlowDiagnostics(messages=tuple(msgs))
        merged = CashFlowDiagnostics.merge((auto_diag, diagnostics)) if diagnostics is not None else auto_diag
        return cls(as_of_date=result.as_of_date, allocation_result=result, diagnostics=merged)

    @property
    def confirmed_allocations(self) -> tuple[SettlementAllocationEntry, ...]:
        return tuple(a for a in self.allocation_result.allocations if a.signed_amount > _ZERO)

    @property
    def reversal_allocations(self) -> tuple[SettlementAllocationEntry, ...]:
        return tuple(a for a in self.allocation_result.allocations if a.signed_amount < _ZERO)

    @property
    def outstanding_positions(self) -> tuple[ObligationSettlementPosition, ...]:
        return tuple(p for p in self.allocation_result.positions.values() if p.outstanding_amount > _ZERO)

    @property
    def overpaid_positions(self) -> tuple[ObligationSettlementPosition, ...]:
        return tuple(p for p in self.allocation_result.positions.values() if p.is_overpaid)

    @property
    def overdue_positions(self) -> tuple[ObligationSettlementPosition, ...]:
        return tuple(
            p
            for p in self.allocation_result.positions.values()
            if p.due_status is DueStatus.OVERDUE and p.outstanding_amount > _ZERO
        )

    @property
    def total_outstanding_by_currency(self) -> dict[CurrencyCode, Decimal]:
        totals: dict[CurrencyCode, Decimal] = {}
        for pos in self.allocation_result.positions.values():
            if pos.outstanding_amount > _ZERO:
                totals[pos.currency] = totals.get(pos.currency, _ZERO) + pos.outstanding_amount
        return totals

    @property
    def total_excess_credit_by_currency(self) -> dict[CurrencyCode, Decimal]:
        totals: dict[CurrencyCode, Decimal] = {}
        for pos in self.allocation_result.positions.values():
            if pos.excess_credit_amount > _ZERO:
                totals[pos.currency] = totals.get(pos.currency, _ZERO) + pos.excess_credit_amount
        for cred in self.allocation_result.excess_credits:
            totals[cred.currency] = totals.get(cred.currency, _ZERO) + cred.unallocated_amount
        return totals

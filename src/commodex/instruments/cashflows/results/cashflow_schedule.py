"""Ordered immutable contractual cashflow schedule container."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ..base import CashFlow
from ..identifiers import CurrencyCode, InstrumentId
from ..projection.models import is_determined_obligation
from .diagnostics import CashFlowDiagnostics

__all__ = ("CashFlowSchedule",)

_ZERO = Decimal("0")


def _schedule_sort_key(cf: CashFlow) -> tuple[int, date, str]:
    eff = cf.effective_payment_date
    return (0 if eff is not None else 1, eff or date.max, str(cf.cashflow_id))


@dataclass(frozen=True, kw_only=True)
class CashFlowSchedule:
    """Chronologically ordered immutable sequence of contractual :class:`CashFlow` records."""

    cashflows: tuple[CashFlow, ...]
    instrument_id: InstrumentId | None = None
    schedule_name: str | None = None
    diagnostics: CashFlowDiagnostics = field(default_factory=CashFlowDiagnostics)

    def __post_init__(self) -> None:
        for cf in self.cashflows:
            if not isinstance(cf, CashFlow):
                raise TypeError(f"Expected CashFlow, got {type(cf).__name__}")
        ordered = tuple(sorted(self.cashflows, key=_schedule_sort_key))
        object.__setattr__(self, "cashflows", ordered)
        if self.instrument_id is not None and not isinstance(self.instrument_id, InstrumentId):
            object.__setattr__(self, "instrument_id", InstrumentId(str(self.instrument_id)))
        if not isinstance(self.diagnostics, CashFlowDiagnostics):
            raise TypeError(f"Expected CashFlowDiagnostics, got {type(self.diagnostics).__name__}")

    @classmethod
    def from_cashflows(
        cls,
        cashflows: Sequence[CashFlow],
        *,
        instrument_id: InstrumentId | str | None = None,
        schedule_name: str | None = None,
        diagnostics: CashFlowDiagnostics | None = None,
    ) -> CashFlowSchedule:
        return cls(
            cashflows=tuple(cashflows),
            instrument_id=InstrumentId(str(instrument_id)) if instrument_id is not None else None,
            schedule_name=schedule_name,
            diagnostics=diagnostics or CashFlowDiagnostics(),
        )

    def __len__(self) -> int:
        return len(self.cashflows)

    def __iter__(self) -> Iterator[CashFlow]:
        return iter(self.cashflows)

    def __getitem__(self, index: int) -> CashFlow:
        return self.cashflows[index]

    @property
    def first_payment_date(self) -> date | None:
        dates = [cf.effective_payment_date for cf in self.cashflows if cf.effective_payment_date is not None]
        return min(dates) if dates else None

    @property
    def last_payment_date(self) -> date | None:
        dates = [cf.effective_payment_date for cf in self.cashflows if cf.effective_payment_date is not None]
        return max(dates) if dates else None

    @property
    def currencies(self) -> tuple[CurrencyCode, ...]:
        return tuple(sorted({cf.currency for cf in self.cashflows}, key=str))

    def between(self, start_date: date, end_date: date, *, inclusive: bool = True) -> CashFlowSchedule:
        """Return a new :class:`CashFlowSchedule` filtered to payment dates within `[start_date, end_date]`."""
        if end_date < start_date:
            raise ValueError("end_date cannot precede start_date")
        filtered = tuple(
            cf
            for cf in self.cashflows
            if cf.effective_payment_date is not None
            and (
                (start_date <= cf.effective_payment_date <= end_date)
                if inclusive
                else (start_date < cf.effective_payment_date < end_date)
            )
        )
        return CashFlowSchedule(
            cashflows=filtered,
            instrument_id=self.instrument_id,
            schedule_name=self.schedule_name,
            diagnostics=self.diagnostics,
        )

    def determined(self) -> CashFlowSchedule:
        return CashFlowSchedule(
            cashflows=tuple(cf for cf in self.cashflows if is_determined_obligation(cf)),
            instrument_id=self.instrument_id,
            schedule_name=self.schedule_name,
        )

    def unresolved(self) -> CashFlowSchedule:
        return CashFlowSchedule(
            cashflows=tuple(cf for cf in self.cashflows if not cf.amount.is_resolved),
            instrument_id=self.instrument_id,
            schedule_name=self.schedule_name,
        )

    @property
    def totals_by_currency(self) -> dict[CurrencyCode, Decimal]:
        totals: dict[CurrencyCode, Decimal] = {}
        for cf in self.cashflows:
            signed = cf.signed_amount
            if signed is not None:
                totals[cf.currency] = totals.get(cf.currency, _ZERO) + signed
        return totals

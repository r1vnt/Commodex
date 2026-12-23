"""Resolved settlement determination of one forward (or one leg)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ...cashflows.money import Money
from .diagnostics import ComponentStatus, Requirement


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardSettlementResult:
    """The signed contractual amount from the selected side; positive is receivable.

    ``consideration`` is the whole determined amount and ``balance`` what is
    left after amounts already recognised. A known zero is resolved; an
    unknown amount is never reported as zero.
    """

    status: ComponentStatus
    method: str | None
    settlement_currency: str | None
    consideration: Money | None = None
    balance: Money | None = None
    payment_date: date | None = None
    requirements: tuple[Requirement, ...] = ()


__all__ = ["ForwardSettlementResult"]

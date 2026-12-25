"""Settlement and margin results of a resolution."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...cashflows.base import CashFlow
from ..margin.account import MarginBalance
from ..margin.calls import CallEvaluation
from ..settlement.chain import SettlementChain
from ..settlement.prices import SettlementPrice
from .diagnostics import ComponentStatus

__all__ = ["MarginResult", "SettlementChainResult"]


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementChainResult:
    """The latest known settlement price, and the holding's settlement chain if there is a holding.

    Without a holding there is no chain, but the contract still has a
    settlement price history.
    """

    status: ComponentStatus
    latest_price: SettlementPrice | None = None
    chain: SettlementChain | None = None

    @property
    def cashflows(self) -> tuple[CashFlow, ...]:
        return self.chain.cashflows if self.chain is not None else ()

    @property
    def variation_paid(self) -> Decimal | None:
        return self.chain.total_paid if self.chain is not None else None


@dataclass(frozen=True, slots=True, kw_only=True)
class MarginResult:
    """Supplied requirement, recorded balance and the call evaluation at the cutoff."""

    status: ComponentStatus
    balance: MarginBalance | None = None
    evaluation: CallEvaluation | None = None

    @property
    def call_amount(self) -> Decimal | None:
        return self.evaluation.call_amount if self.evaluation is not None else None

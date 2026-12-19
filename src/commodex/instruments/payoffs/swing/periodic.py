"""Multi-settlement-period swing payoff aggregating period payoffs by settlement group (Section 20.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .base import BaseSwingPayoff

__all__ = (
    "SettlementGroupSummary",
    "PeriodicSwingPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementGroupSummary:
    """Aggregated volume and net payoff for one contractual settlement period (e.g. billing month)."""

    settlement_group: str
    total_quantity: Decimal
    gross_payoff: Decimal
    penalties: Decimal
    net_payoff: Decimal
    period_count: int


@dataclass(frozen=True, kw_only=True)
class PeriodicSwingPayoff(BaseSwingPayoff):
    """Swing contract spanning multiple contractual settlement periods (e.g. monthly invoices within an annual ACQ)."""

    def evaluate_by_settlement_group(self, context: Any) -> tuple[SettlementGroupSummary, ...] | None:
        """Aggregate evaluated swing period outcomes by ``period.settlement_group``."""
        se = self.evaluate_schedule(context)
        if not se.is_complete:
            return None
        groups: dict[str, list[Any]] = {}
        for po in se.period_outcomes:
            key = po.settlement_group or po.period_id
            groups.setdefault(key, []).append(po)
        return tuple(
            SettlementGroupSummary(
                settlement_group=grp,
                total_quantity=sum((p.quantity for p in items), Decimal("0")),
                gross_payoff=sum((p.period_payoff for p in items), Decimal("0")),
                penalties=sum((p.penalty for p in items), Decimal("0")),
                net_payoff=sum((p.period_payoff - p.penalty for p in items), Decimal("0")),
                period_count=len(items),
            )
            for grp, items in groups.items()
        )

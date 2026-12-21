"""Settlement outputs from the same determination as the physical obligation."""

from dataclasses import dataclass

from ...cashflows.collections import CashFlowCollection
from ..settlement import SpotPayment, SpotReconciliation, SpotSettlement


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotSettlementResult:
    plan: SpotSettlement | None
    payments: tuple[SpotPayment, ...]
    reconciliation: SpotReconciliation | None

    def __post_init__(self):
        object.__setattr__(self, "payments", tuple(self.payments))

    @property
    def cashflows(self):
        return CashFlowCollection.of(payment.cashflow for payment in self.payments)

    @property
    def recorded_events(self):
        return self.plan.events if self.plan else ()

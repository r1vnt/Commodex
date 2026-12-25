"""Step 6: delivery.

The delivery cases of the contract (for the account, when one is
resolved) that were assigned by the evaluated time, their stage at that
time, and what they hand to Lifecycle and Cashflows. Assignment results
are supplied; nothing here assigns.
"""

from __future__ import annotations

from types import MappingProxyType

from ..delivery.handoff import delivery_handoff
from ..enums import DeliveryStage, HoldingStatus
from ..results.delivery_result import FuturesDeliveryResult
from ..results.diagnostics import ComponentStatus, Severity

__all__ = ["resolve_delivery"]


def resolve_delivery(state) -> FuturesDeliveryResult | None:
    instrument, inputs = state.instrument, state.inputs
    if not instrument.settlement_terms.deliverable:
        return None
    account = None if inputs.account_id is None else str(inputs.account_id)
    cases = tuple(sorted((
        c for c in inputs.delivery_cases
        if c.instrument.instrument_id == instrument.instrument_id and c.assignment.assigned_at <= state.as_of
        and (account is None or account in (str(c.tender.account_id), str(c.assignment.long_account)))),
        key=lambda c: c.obligation_id))
    stages = {c.obligation_id: c.stage_at(state.as_of) for c in cases}
    if not cases:
        if state.holding is not None and state.holding.status is HoldingStatus.IN_DELIVERY:
            state.diagnose("delivery", "no_cases", "the holding is in delivery but no delivery case is known",
                           Severity.UNRESOLVED)
            return FuturesDeliveryResult(status=ComponentStatus.UNRESOLVED)
        return FuturesDeliveryResult(status=ComponentStatus.NOT_APPLICABLE)
    failed = [oid for oid, stage in stages.items() if stage is DeliveryStage.FAILED]
    for oid in failed:
        state.diagnose("delivery", "failed", f"delivery {oid} failed without compensation", Severity.UNRESOLVED)
    open_cases = [oid for oid, stage in stages.items() if stage is not DeliveryStage.COMPLETED]
    status = ComponentStatus.RESOLVED if not open_cases else ComponentStatus.PARTIAL
    return FuturesDeliveryResult(status=status, cases=cases, stages=MappingProxyType(stages),
                                 handoff=delivery_handoff(cases, as_of=state.as_of))

"""Associate one or more actual obligations with their contractual origin."""

from dataclasses import replace

from ..settlement.types import SettlementActionResult
from .types import LinkedObligation, ObligationState, SettlementObligation


def link_obligation(state: ObligationState, obligation, *, event, obligation_id=None,
                    due_date=None, condition_id=None, mechanism=None) -> ObligationState:
    if isinstance(obligation, SettlementObligation):
        if obligation_id is None:
            obligation_id = obligation.obligation_id
        if due_date is None:
            due_date = obligation.due_date
    link = LinkedObligation(obligation=obligation, origin=event, obligation_id=obligation_id,
                            due_date=due_date, condition_id=condition_id, mechanism=mechanism)
    return replace(state, obligations=(*state.obligations, link))


def link_settlement_obligations(state: ObligationState, result: SettlementActionResult):
    if not isinstance(result, SettlementActionResult) or result.record is None:
        raise TypeError("Expected a settlement result with an obligation record")
    if result.record.instrument_id != state.instrument_id:
        raise ValueError("Settlement belongs to another instrument")
    for obligation in result.record.obligations:
        state = link_obligation(state, obligation, event=result.event)
    return state

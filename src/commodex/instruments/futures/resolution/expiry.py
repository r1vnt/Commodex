"""Step 5: the holding's expiry outcome.

Applies once the contract has stopped trading (or its expiry was
completed). The outcome comes from the ledger's expiry report, with the
final variation read from the holding's settlement chain.
"""

from __future__ import annotations

from ..enums import ListingStatus
from ..exceptions import FuturesValidationError
from ..expiry.outcomes import AccountExpiry, expiry_report
from ..results.diagnostics import Severity

__all__ = ["known_final_price", "resolve_expiry"]


def known_final_price(state):
    final = state.inputs.final_price
    if final is None or final.instrument_id != str(state.instrument.instrument_id):
        return None
    return final if final.received_at <= state.known_at else None


def resolve_expiry(state) -> AccountExpiry | None:
    holding, inputs = state.holding, state.inputs
    if holding is None or inputs.ledger is None:
        return None
    completed = inputs.ledger.expiry_completed(state.instrument.instrument_id, state.as_of) is not None
    if state.contract.listing_status is not ListingStatus.EXPIRED and not completed:
        return None
    chain = state.settlement.chain
    report = expiry_report(inputs.ledger, state.instrument, as_of=state.as_of, final=known_final_price(state),
                           chains={str(inputs.account_id): chain} if chain is not None else None,
                           known_at=state.known_at)
    try:
        outcome = report.account(inputs.account_id)
    except FuturesValidationError:  # an account with no events in the contract has no outcome
        return None
    if not outcome.is_flat:
        state.diagnose("expiry", "not_flat", f"{outcome.remaining_long} long and {outcome.remaining_short} short "
                       "contracts remain after the last trading day", Severity.UNRESOLVED)
    for note in outcome.diagnostics:
        state.diagnose("expiry", "expiry_note", note)
    return outcome

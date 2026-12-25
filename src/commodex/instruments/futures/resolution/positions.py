"""Step 2: the holding.

The holding is recalculated from the ledger (trades, busts and corrections,
transfers, assignments, expiry) at the evaluated time, with what was known
at the knowledge cutoff. Without an account or a ledger there is no
holding, and the remaining holding-dependent steps are not applicable.
"""

from __future__ import annotations

from ..base import FuturesHolding
from ..results.diagnostics import Severity

__all__ = ["resolve_holding"]


def resolve_holding(state) -> FuturesHolding | None:
    inputs = state.inputs
    if inputs.account_id is None:
        return None
    if inputs.ledger is None:
        state.diagnose("positions", "no_ledger", f"no position ledger supplied for account {inputs.account_id}",
                       Severity.UNRESOLVED)
        return None
    known = {str(a) for a in inputs.ledger.accounts_in(state.instrument.instrument_id)}
    if str(inputs.account_id) not in known:
        state.diagnose("positions", "no_events", f"account {inputs.account_id} has no events in this contract")
    return inputs.ledger.holding(inputs.account_id, state.instrument, state.as_of, known_at=state.known_at)

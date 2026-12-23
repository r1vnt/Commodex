"""Turn resolved settlement and delivery into Base obligations and Cashflows."""

from __future__ import annotations

from ..generation.cashflows import cashflow_collection
from ..generation.obligations import generate_transfers


def resolve_obligations(state):
    """``(obligations, CashFlowCollection)``; diagnostics go to the resolution state."""
    obligations, flows, diagnostics = generate_transfers(state)
    state.diagnostics.extend(diagnostics)
    return obligations, cashflow_collection(flows)


__all__ = ["resolve_obligations"]

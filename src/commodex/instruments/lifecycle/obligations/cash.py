"""Monetary balances remain in the Core obligation currency."""

from .types import CashObligation


def get_residual_amount(state, obligation_id, *, as_of=None):
    link = state.get(obligation_id).at(as_of)
    if link is None:
        raise LookupError("Obligation unavailable at cutoff")
    if not isinstance(link.obligation, CashObligation):
        raise TypeError("Expected a cash obligation")
    return link.residual

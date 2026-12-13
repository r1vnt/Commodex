"""Physical and entitlement balances use the contracted quantity unit."""

from .types import PhysicalObligation


def get_residual_quantity(state, obligation_id, *, as_of=None):
    link = state.get(obligation_id).at(as_of)
    if link is None:
        raise LookupError("Obligation unavailable at cutoff")
    if not isinstance(link.obligation, PhysicalObligation):
        raise TypeError("Expected a physical obligation")
    return link.residual

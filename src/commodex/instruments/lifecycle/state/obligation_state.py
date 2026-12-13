"""Retain each residual obligation until explicitly resolved."""

from ..obligations.types import ObligationState as Obligations, ObligationStatus
from .enums import ObligationState


def obligation_state(obligations: Obligations):
    residual = {link.obligation_id: link.status for link in obligations if not link.status.resolved}
    if not residual:
        return ObligationState.DISCHARGED, frozenset()
    if all(s == ObligationStatus.CONTINGENT for s in residual.values()):
        return ObligationState.CONTINGENT, frozenset(residual)
    return ObligationState.OUTSTANDING, frozenset(residual)

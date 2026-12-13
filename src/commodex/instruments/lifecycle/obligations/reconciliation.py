"""Reconcile each requirement independently without netting unlike amounts."""

from dataclasses import dataclass

from .outstanding import get_obligations
from .types import LinkedObligation


@dataclass(frozen=True, slots=True)
class ObligationReconciliation:
    obligations: tuple[LinkedObligation, ...]

    @property
    def outstanding(self):
        return tuple(link for link in self.obligations if not link.status.resolved)

    @property
    def resolved(self):
        return tuple(link for link in self.obligations if link.status.resolved)

    @property
    def all_discharged(self):
        return not self.outstanding


def reconcile_obligations(state, *, as_of=None):
    return ObligationReconciliation(get_obligations(state, as_of=as_of))


def are_all_obligations_discharged(state, *, as_of=None):
    """Waivers and cancellations resolve outstanding work without asserting payment."""
    return reconcile_obligations(state, as_of=as_of).all_discharged

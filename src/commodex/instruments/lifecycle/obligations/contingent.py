"""Conditions require an observed trigger or explicit contractual release."""

from .base import transition
from .types import ObligationStatus


def activate_obligation(state, obligation_id, *, event, condition_id):
    return transition(state, obligation_id, event, ObligationStatus.PENDING,
                      rule_reference=condition_id)

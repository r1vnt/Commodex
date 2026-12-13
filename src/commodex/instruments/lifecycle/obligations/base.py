"""Immutable state transitions and point-in-time visibility."""

from dataclasses import replace

from ..base import _compare_temporal_for_query
from .types import ObligationAction, ObligationState


def visible(event, cutoff):
    return event.is_known_at(cutoff) and all(
        point is None or _compare_temporal_for_query(point, cutoff) <= 0
        for point in (event.occurred_at, event.effective_at)
    )


def transition(state: ObligationState, obligation_id, event, status, *, value=None, rule_reference=None):
    link = state.get(obligation_id)
    action = ObligationAction(event, status, value, rule_reference)
    updated = replace(link, actions=(*link.actions, action))
    return replace(state, obligations=tuple(updated if item is link else item for item in state))


def fingerprint_terms(link):
    """Use the owning codecs for Core terms and lifecycle evidence."""
    from ....core.conventions.serialisation import fingerprint
    from ..events.serialisation import event_fingerprint

    return (
        link.obligation_id, fingerprint(link.obligation), link.due_date, link.condition_id,
        link.mechanism, event_fingerprint(link.origin),
        tuple((event_fingerprint(a.event), a.status, a.value, a.rule_reference) for a in link.actions),
    )


def fingerprint_terms(link):
    """Use the owning codecs for Core terms and lifecycle evidence."""
    from ....core.conventions.serialisation import fingerprint
    from ..events.serialisation import event_fingerprint

    return (
        link.obligation_id, fingerprint(link.obligation), link.due_date, link.condition_id,
        link.mechanism, event_fingerprint(link.origin),
        tuple((event_fingerprint(a.event), a.status, a.value, a.rule_reference) for a in link.actions),
    )

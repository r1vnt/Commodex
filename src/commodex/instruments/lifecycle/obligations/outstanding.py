"""Deterministic queries, using explicit business dates rather than the host clock."""

from datetime import date

from .types import ObligationStatus as Status


def get_obligations(state, *, as_of=None, event_id=None):
    result = []
    for item in state.obligations:
        link = item.at(as_of)
        if link is None:
            continue
        if event_id is None or link.origin.event_id == event_id or any(
            action.event.event_id == event_id for action in link.actions
        ):
            result.append(link)
    return tuple(result)


def get_outstanding_obligations(state, *, as_of=None):
    return tuple(link for link in get_obligations(state, as_of=as_of) if not link.status.resolved)


def _due(state, as_of, *, overdue):
    if as_of is None:
        raise ValueError("An explicit cutoff is required")
    for link in get_outstanding_obligations(state, as_of=as_of):
        day = link.as_of if type(link.as_of) is date else link.as_of.value.date()
        if link.status != Status.CONTINGENT and (link.due_date < day if overdue else link.due_date <= day):
            yield link


def get_due_obligations(state, *, as_of):
    """Include all unresolved, unconditional items due on or before the cutoff."""
    return tuple(_due(state, as_of, overdue=False))


def get_overdue_obligations(state, *, as_of):
    return tuple(_due(state, as_of, overdue=True))

"""Document requirements retain the Core document classification."""

from .creation import link_obligation
from .types import DocumentaryRequirement


def link_documentary_obligation(state, requirement: DocumentaryRequirement, *, event,
                                obligation_id, due_date, condition_id=None):
    if not isinstance(requirement, DocumentaryRequirement):
        raise TypeError("Expected a Core DocumentaryRequirement")
    return link_obligation(state, requirement, event=event, obligation_id=obligation_id,
                           due_date=due_date, condition_id=condition_id)

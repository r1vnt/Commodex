"""A requirement to create a position remains open until creation is confirmed."""

from .creation import link_obligation
from .types import FinalObligationKind, RequiredObligationSpec


def link_position_creation(state, *, event, obligation_id, due_date, role, condition_id=None):
    requirement = RequiredObligationSpec(FinalObligationKind.FUTURES_POSITION_CREATION, role,
                                          conditional=condition_id is not None)
    return link_obligation(state, requirement, event=event, obligation_id=obligation_id,
                           due_date=due_date, condition_id=condition_id)

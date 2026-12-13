"""Outstanding physical quantities use the obligation's existing unit."""

from .types import Amendment, AmendmentKind


def quantity_amendment(event_ids, quantities, **details):
    """Map obligation IDs to amended outstanding quantities."""
    return Amendment(kind=AmendmentKind.QUANTITY_CHANGE, event_ids=event_ids,
                     changes={"quantities": quantities}, **details)


def partial_termination(event_ids, reductions, **details):
    """Map obligation IDs to quantities or monetary amounts to terminate."""
    return Amendment(kind=AmendmentKind.PARTIAL_TERMINATION, event_ids=event_ids,
                     changes={"reductions": reductions}, **details)

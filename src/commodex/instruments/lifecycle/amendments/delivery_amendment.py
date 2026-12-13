"""Change one or more physical delivery milestones together."""

from .types import Amendment, AmendmentKind


def delivery_amendment(new_dates, **details):
    return Amendment(kind=AmendmentKind.DELIVERY_CHANGE, event_ids=tuple(new_dates),
                     new_dates=new_dates, **details)

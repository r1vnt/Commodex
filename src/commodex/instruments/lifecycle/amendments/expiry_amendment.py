"""Select a contractual expiry and its replacement date."""

from .types import Amendment, AmendmentKind


def expiry_amendment(event_id, new_date, **details):
    return Amendment(kind=AmendmentKind.EXPIRY_CHANGE, event_ids=(event_id,),
                     new_dates={event_id: new_date}, **details)

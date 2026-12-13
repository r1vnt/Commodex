"""Extensions must move their anchor forward."""

from .types import Amendment, AmendmentKind


def extend_contract(event_id, new_date, **details):
    return Amendment(kind=AmendmentKind.CONTRACT_EXTENSION, event_ids=(event_id,),
                     new_dates={event_id: new_date}, **details)


def extend_payment(event_id, new_date, **details):
    return Amendment(kind=AmendmentKind.PAYMENT_EXTENSION, event_ids=(event_id,),
                     new_dates={event_id: new_date}, **details)

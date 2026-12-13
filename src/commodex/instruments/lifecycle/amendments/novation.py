"""Transfer a named party's remaining contractual role."""

from .types import Amendment, AmendmentKind


def novate_contract(event_ids, old_party_id, new_party_id, **details):
    return Amendment(kind=AmendmentKind.NOVATION, event_ids=event_ids,
                     changes={"old_party_id": old_party_id, "new_party_id": new_party_id}, **details)

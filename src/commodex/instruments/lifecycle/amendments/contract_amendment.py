"""Revise only explicitly linked outstanding obligations. No repricing or netting."""

from dataclasses import replace
from datetime import date

from .types import AmendmentKind as Kind, PhysicalObligation


def replace_party(value, changes):
    return changes["new_party_id"] if value == changes["old_party_id"] else value


def amend_obligations(version, amendment, impact, replacements):
    changes = amendment.changes
    result = []
    for link in version.obligations:
        item = link.obligation
        oid = item.obligation_id
        if not set(link.event_ids).intersection(replacements):
            result.append(link)
            continue
        if amendment.kind == Kind.NOVATION:
            item = replace(item, payer_id=replace_party(item.payer_id, changes),
                           receiver_id=replace_party(item.receiver_id, changes))
            if item.payer_id == item.receiver_id:
                raise ValueError("Novation cannot merge payer and receiver")
        if amendment.kind == Kind.QUANTITY_CHANGE and oid in changes["quantities"]:
            item = replace(item, quantity=changes["quantities"][oid])
        if amendment.kind == Kind.PARTIAL_TERMINATION and oid in changes["reductions"]:
            field = "quantity" if isinstance(item, PhysicalObligation) else "amount"
            item = replace(item, **{field: getattr(item, field) - changes["reductions"][oid]})
        if link.due_event_id in replacements:
            event = replacements[link.due_event_id]
            due = event.scheduled_at
            if type(due) is date:
                item = replace(item, due_date=due)
            elif link.due_event_id in amendment.new_dates or link.due_event_id in impact.requires_dates:
                raise ValueError("A date-only obligation requires an explicit civil due date")
        result.append(replace(
            link, obligation=item,
            event_ids=tuple(replacements[k].event_id if k in replacements else k for k in link.event_ids),
            due_event_id=(replacements[link.due_event_id].event_id
                          if link.due_event_id in replacements else link.due_event_id),
        ))
    return tuple(result)

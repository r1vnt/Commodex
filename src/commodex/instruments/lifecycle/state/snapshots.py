"""Project authoritative domain records into a single immutable current view."""

from dataclasses import replace

from .fixing_state import fixing_state
from .obligation_state import obligation_state
from .payment_state import payment_state
from .types import InstrumentState


def snapshot(initial: InstrumentState, *, trading=None, listing=None, exercise=None,
             fixings=None, delivery=None, settlement=None, payments=None, obligations=None):
    """Use records for the same instrument and cutoff. Historical queries use event replay."""
    for record in (trading, listing, exercise, fixings, delivery, settlement, payments, obligations):
        if record is not None and record.instrument_id != initial.instrument_id:
            raise ValueError("Snapshot contains a different instrument")
    changes = {}
    if trading is not None:
        changes["trading"] = trading.status
    if listing is not None:
        changes["listing"] = {
            "listed_confirmed": "listed", "active": "listed", "relisted": "listed",
            "suspended": "suspended", "delisted": "delisted", "discontinued": "delisted",
            "replaced": "delisted", "withdrawn": "delisted",
        }.get(listing.status, "unlisted")
    if exercise is not None:
        changes["exercise"] = {
            "exercise_eligible": "eligible", "partially_exercised": "eligible",
            "exercised": "exercised", "assigned": "exercised", "lapsed": "lapsed",
            "abandoned": "lapsed", "completed": "exercised",
        }.get(exercise.status, "pending")
    if fixings is not None:
        changes["pricing"], changes["mandatory_fixings"] = fixing_state(fixings)
    if delivery is not None:
        changes["delivery"] = {
            "completed": "complete", "partial": "partial", "partially_accepted": "partial",
            "scheduled": "pending", "cancelled": "not_applicable",
        }.get(delivery.status, "in_progress")
    if settlement is not None:
        changes["settlement"] = {
            "completed": "complete", "partially_settled": "partial",
            "due": "due", "provisional": "provisional",
        }.get(settlement.status, "pending")
    if payments is not None:
        changes.update(payment_state(payments))
    if obligations is not None:
        changes["obligation"], changes["outstanding_obligation_ids"] = obligation_state(obligations)
    if settlement is not None:
        linked = {link.obligation_id for link in obligations} if obligations is not None else set()
        unlinked = {item.obligation_id for item in settlement.outstanding_obligations()} - linked
        if unlinked:
            changes["obligation"] = "outstanding"
            existing = changes.get("outstanding_obligation_ids", initial.outstanding_obligation_ids)
            changes["outstanding_obligation_ids"] = existing.union(unlinked)
    return replace(initial, **changes)

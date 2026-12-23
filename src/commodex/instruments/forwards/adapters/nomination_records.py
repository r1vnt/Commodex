"""Nomination records, grouped per instrument into the shared nomination state."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal

from ...lifecycle.nominations.types import NominationRecord, NominationState

__all__ = ["nomination_record", "nomination_states"]


def nomination_record(data, source_id: str) -> NominationRecord:
    optional = {name: Decimal(data[name]) for name in ("confirmed_quantity", "scheduled_quantity") if name in data}
    for name in ("counterparty_id", "delivery_point", "supersedes_nomination_id", "reason"):
        if name in data:
            optional[name] = data[name]
    return NominationRecord(
        nomination_id=data["nomination_id"], instrument_id=data["instrument_id"], kind=data.get("kind", "initial"),
        status=data["status"], nominating_party_id=data["nominating_party_id"],
        nominated_quantity=Decimal(data["nominated_quantity"]), quantity_unit=data["unit"],
        submitted_at=datetime.fromisoformat(data["submitted_at"]), revision_number=data.get("revision_number", 1),
        source_id=source_id, **optional)


def nomination_states(records: Iterable[NominationRecord]) -> tuple[NominationState, ...]:
    """One state per instrument and unit, holding its nominations in submission order."""
    groups: dict[tuple[str, str], list[NominationRecord]] = {}
    for record in records:
        groups.setdefault((str(record.instrument_id), record.quantity_unit), []).append(record)
    return tuple(NominationState(instrument_id=key[0], quantity_unit=key[1],
                                 nominations=tuple(sorted(items, key=lambda r: (str(r.submitted_at), r.revision_number))))
                 for key, items in sorted(groups.items()))

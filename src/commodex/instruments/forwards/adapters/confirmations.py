"""OTC trade confirmations: the confirmed contract, with the confirmation kept as provenance."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from ..metadata import ConfirmationReference, forward_metadata
from . import trade_records

__all__ = ["confirmation", "otc_confirmation"]


def confirmation(data) -> ConfirmationReference:
    return ConfirmationReference(
        confirmation_id=data["confirmation_id"], confirmed_at=datetime.fromisoformat(data["confirmed_at"]),
        method=data.get("method", "electronic"), confirmed_by=data.get("confirmed_by"),
        document_reference=data.get("document_reference"))


def otc_confirmation(data, *, verification=None):
    """The confirmed contract. Compare it with the booked one using ``validate_forward(confirmed_terms=...)``."""
    contract = trade_records.contract(data["contract"])
    extra = {"verification_status": verification} if verification is not None else {}
    metadata = forward_metadata(confirmation=confirmation(data), base=contract.instrument.metadata, **extra)
    return replace(contract, instrument=replace(contract.instrument, metadata=metadata))

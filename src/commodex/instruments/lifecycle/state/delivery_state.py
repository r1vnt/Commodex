"""Delivery can remain open after trading stops or a contract terminates."""

from .types import InstrumentState


def is_deliverable(state: InstrumentState) -> bool:
    return state.record == "active" and state.delivery in ("pending", "in_progress", "partial")

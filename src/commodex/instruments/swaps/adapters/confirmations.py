"""Confirmations from supplied records, matched against the booked trade.

A confirmation platform sends the trade as the counterparty confirmed it, as
a ``swap_trade`` record. :func:`confirm_from_record` matches it against the
trade as booked, through :func:`..lifecycle.confirmation.confirm`, keeping
the record's source id as the confirmation reference and its latest
timestamp as the time received. A mismatch is reported, never corrected.
"""

from __future__ import annotations

from collections.abc import Iterable

from ..base import SwapTrade
from ..lifecycle.confirmation import ConfirmationResult, confirm
from .records import SwapRecord, adapt_record
from .trade_records import trade_from_record

__all__ = ["confirm_from_record"]


def confirm_from_record(booked: SwapTrade, record, *, ignore: Iterable[str] = ()) -> ConfirmationResult:
    found = record if isinstance(record, SwapRecord) else adapt_record(record)
    confirmed = trade_from_record(found)
    ignore = (*ignore, "metadata", "instrument.metadata")  # provenance differs by design
    return confirm(booked, confirmed, confirmation_reference=found.source_id, received_at=found.available_at,
                   ignore=ignore)

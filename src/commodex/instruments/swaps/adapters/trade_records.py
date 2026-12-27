"""Swaps and trades from supplied trade records (trade capture, ETRM or CTRM exports)."""

from __future__ import annotations

from ..base import SwapInstrument, SwapTrade
from ..exceptions import SwapValidationError
from ..sectors.common import SectorSwap
from .records import SwapRecord, adapt_record

__all__ = ["swap_from_record", "trade_from_record"]


def _record(record) -> SwapRecord:
    return record if isinstance(record, SwapRecord) else adapt_record(record)


def swap_from_record(record) -> SwapInstrument | SectorSwap:
    """The swap (or sector swap) a ``swap`` record defines."""
    found = _record(record)
    if found.record_type != "swap":
        raise SwapValidationError(f"Expected a swap record, not {found.record_type}")
    return found.value


def trade_from_record(record) -> SwapTrade:
    """The trade a ``swap_trade`` record defines, with its parties mapped to roles."""
    found = _record(record)
    if found.record_type != "swap_trade":
        raise SwapValidationError(f"Expected a swap_trade record, not {found.record_type}")
    return found.value

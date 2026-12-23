"""Broker trade records: the executed trade, keeping the broker and its reference."""

from __future__ import annotations

from dataclasses import replace

from ..metadata import InstrumentMetadata, forward_metadata
from . import trade_records

__all__ = ["broker_trade"]


def broker_trade(data):
    """A ``ForwardTrade`` executed through a broker; the broker reference is kept on the definition's metadata."""
    executed = trade_records.trade({**data["trade"], "execution_method": "brokered"})
    base = executed.instrument.metadata or InstrumentMetadata()
    references = {**base.external_references, "broker": data["broker_id"],
                  "broker_reference": data["broker_reference"]}
    metadata = forward_metadata(base=replace(base, external_references=references))
    return replace(executed, instrument=replace(executed.instrument, metadata=metadata))

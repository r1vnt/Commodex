"""Bind venue and rulebook references to a supplied execution."""

from dataclasses import replace

from ..contracts import ExchangeTerms
from ..metadata import SpotMetadata


def exchange_trade(contract, record):
    terms = ExchangeTerms(venue_id=record["venue_id"], rulebook_reference=record["rulebook_reference"])
    trade = replace(contract, exchange=terms).record_trade(trade_id=record["trade_id"], direction=record["direction"])
    return replace(trade, metadata=SpotMetadata(external_references={
        "venue": terms.venue_id, "rulebook": terms.rulebook_reference,
    }))

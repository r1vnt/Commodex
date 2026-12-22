"""Preserve the supplied broker identifier on a confirmed trade."""

from dataclasses import replace

from ..metadata import SpotMetadata


def broker_trade(contract, record):
    trade = contract.record_trade(trade_id=record["trade_id"], direction=record["direction"])
    return replace(trade, execution_method="voice_broker",
                   metadata=SpotMetadata(external_references={"broker": record["broker_reference"]}))

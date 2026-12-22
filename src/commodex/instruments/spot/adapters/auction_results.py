"""A single externally awarded allocation in a uniform-price lot."""

from dataclasses import replace
from datetime import datetime

from ..markets import AuctionAwards, AuctionResult, AwardAllocation, AwardLot
from ..references import InstrumentReference, PartyReference
from .trade_records import contract


def auction_result(data):
    source = contract(data["contract"], datetime.fromisoformat(data["awarded_at"]))
    instrument = source.instrument
    price = instrument.pricing_terms
    award = AuctionResult(
        auction_id=data["auction_id"], award_id=data["award_id"],
        instrument=InstrumentReference(instrument_id=instrument.instrument_id),
        winner=source.parties.buyer if data["direction"] == "sell" else source.parties.seller,
        quantity=source.quantity, unit=instrument.quantity_terms.unit, price=price.fixed_price,
        currency=price.currency, quotation_unit=price.quotation_unit,
    )
    allocation = AwardAllocation(trade_id=data["trade_id"], contract=replace(source, award=award))
    lot = AwardLot(lot_id=data["lot_id"], quantity=data["lot_quantity"], unit=award.unit,
                   clearing_price=award.price, allocations=(allocation,))
    return AuctionAwards(auction_id=award.auction_id, organiser=PartyReference(party_id=data["organiser"]),
                         direction=data["direction"], auction_format=data["auction_format"],
                         pricing="uniform_price", lots=(lot,))

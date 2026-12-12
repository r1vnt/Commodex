"""Shared discrete-event auction engine for physical, power and environmental markets."""

from .classifications import AuctionEventType
from .registry import (
    MissingMarketCalendarError,
    require_reference,
    snapshot,
    visible_operational_records,
)
from .types import SessionEvent, stamp


def get_auction_events(
    venue_id, start, end, *, registry, product_id=None, as_of=None, strict=True
):
    first, last, cutoff = stamp(start), stamp(end), stamp(as_of)
    if first is None or last is None or first > last:
        raise ValueError("Auction query requires ordered absolute bounds.")
    candidates = [
        item
        for item in visible_operational_records(
            snapshot(registry).events, cutoff, identity="event_id"
        )
        if item.venue_id == venue_id
        and (product_id is None or item.product_id == product_id)
        and item.event_type in {value.value for value in AuctionEventType}
        and first <= item.timestamp < last
    ]
    result = []
    for item in candidates:
        if (
            cutoff is not None
            and item.provenance.published_at is not None
            and item.provenance.published_at > cutoff
        ):
            continue
        if strict:
            if item.metadata is None:
                raise MissingMarketCalendarError(
                    "Auction events require versioned reference metadata in strict mode."
                )
            require_reference(item.metadata, item.timestamp.value.date(), cutoff, True)
        result.append(item)
    return tuple(sorted(result, key=lambda item: (item.timestamp, item.event_id)))


def validate_auction_sequence(events):
    ordered = tuple(sorted(events, key=lambda item: item.timestamp))
    openings = [
        item.timestamp
        for item in ordered
        if item.event_type == AuctionEventType.BIDDING_OPEN
    ]
    closings = [
        item.timestamp
        for item in ordered
        if item.event_type == AuctionEventType.BIDDING_CLOSE
    ]
    if len(openings) != len(closings) or any(
        a >= b for a, b in zip(openings, closings)
    ):
        raise ValueError("Auction bidding windows are missing or reversed.")
    if any(a < b for a, b in zip(openings[1:], closings)):
        raise ValueError("Auction bidding rounds overlap.")
    return True


__all__ = (
    "AuctionEventType",
    "SessionEvent",
    "get_auction_events",
    "validate_auction_sequence",
)

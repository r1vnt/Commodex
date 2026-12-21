"""Shared discrete-event auction engine for physical, power and environmental markets."""

from __future__ import annotations

from itertools import islice

from .classifications import AuctionEventType
from .registry import (
    MissingMarketCalendarError,
    require_reference,
    snapshot,
    visible_operational_records,
)
from .types import SessionEvent, stamp

# Precomputed once at import time instead of rebuilding a set on every event.
_AUCTION_EVENT_VALUES = frozenset(value.value for value in AuctionEventType)
_BIDDING_OPEN = AuctionEventType.BIDDING_OPEN
_BIDDING_CLOSE = AuctionEventType.BIDDING_CLOSE


def _event_sort_key(item):
    return (item.timestamp, item.event_id)


def get_auction_events(venue_id, start, end, *, registry, product_id=None, as_of=None, strict=True):
    first, last, cutoff = stamp(start), stamp(end), stamp(as_of)
    if first is None or last is None or first > last:
        raise ValueError("Auction query requires ordered absolute bounds.")
    # Half-open interval [first, last) is empty when first == last.
    if first == last:
        return ()

    auction_types = _AUCTION_EVENT_VALUES
    result = []
    append = result.append

    # Single pass: filter, validate strict metadata, and collect matching events.
    for item in visible_operational_records(snapshot(registry).events, cutoff, identity="event_id"):
        if item.venue_id != venue_id:
            continue
        if product_id is not None and item.product_id != product_id:
            continue
        if item.event_type not in auction_types:
            continue
        ts = item.timestamp
        if not (first <= ts < last):
            continue
        if (cutoff is not None and item.provenance.published_at is not None and item.provenance.published_at > cutoff):
            continue
        if strict:
            if item.metadata is None:
                raise MissingMarketCalendarError("Auction events require versioned reference metadata in strict mode.")
            require_reference(item.metadata, ts.value.date(), cutoff, True)
        append(item)

    result.sort(key=_event_sort_key)
    return tuple(result)


def validate_auction_sequence(events):
    openings = []
    closings = []
    open_append = openings.append
    close_append = closings.append
    bidding_open = _BIDDING_OPEN
    bidding_close = _BIDDING_CLOSE

    # Extract only bidding open/close timestamps in a single pass before sorting.
    for item in events:
        etype = item.event_type
        if etype == bidding_open:
            open_append(item.timestamp)
        elif etype == bidding_close:
            close_append(item.timestamp)

    # Fail fast before sorting if counts do not match.
    if len(openings) != len(closings):
        raise ValueError("Auction bidding windows are missing or reversed.")
    if not openings:
        return True

    # Sort raw timestamps directly in C (no key= lambda overhead).
    openings.sort()
    closings.sort()

    for a, b in zip(openings, closings):
        if a >= b:
            raise ValueError("Auction bidding windows are missing or reversed.")
    # islice avoids allocating a sliced copy of openings[1:].
    for a, b in zip(islice(openings, 1, None), closings):
        if a < b:
            raise ValueError("Auction bidding rounds overlap.")
    return True


__all__ = (
    "AuctionEventType",
    "SessionEvent",
    "get_auction_events",
    "validate_auction_sequence",
)
"""Delivery spans of legs as half-open UTC intervals, whether booked by date or by interval."""

from __future__ import annotations

import itertools
from datetime import UTC, datetime, time, timedelta

from ..exceptions import ForwardValidationError


def span(leg) -> tuple[datetime, datetime]:
    periods, terms = leg.instrument.periods, leg.instrument.delivery_terms
    if periods.delivery is not None:
        start, end = periods.delivery.start, periods.delivery.end
        return getattr(start, "value", start), getattr(end, "value", end)
    if terms.delivery_start and terms.delivery_end:
        return (datetime.combine(terms.delivery_start, time(), UTC),
                datetime.combine(terms.delivery_end + timedelta(days=1), time(), UTC))
    raise ForwardValidationError(f"Leg {leg.leg_id} needs a delivery period")


def ordered(legs):
    return tuple(sorted(legs, key=span))


def overlapping(legs) -> list[tuple[str, str]]:
    items = ordered(legs)
    return [(a.leg_id, b.leg_id) for a, b in itertools.pairwise(items) if span(b)[0] < span(a)[1]]


def gaps(legs) -> list[tuple[str, str]]:
    items = ordered(legs)
    return [(a.leg_id, b.leg_id) for a, b in itertools.pairwise(items) if span(b)[0] > span(a)[1]]

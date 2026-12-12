"""Exact delivery-relative gates selected by product, area, resolution and mechanism."""

from dataclasses import dataclass

from ..types import UTCTimestamp
from .registry import require_reference, select_record, snapshot
from .types import GateClosureRule, stamp


@dataclass(frozen=True, slots=True)
class GateClosureSchedule:
    rule_id: str
    calendar_version: str
    delivery_start: UTCTimestamp
    gate_opening: UTCTimestamp | None
    gate_closure: UTCTimestamp
    as_of: UTCTimestamp | None
    metadata: object


def get_gate_closure_schedule(
    market_id,
    product_id,
    delivery_start,
    *,
    market_area,
    resolution,
    mechanism,
    registry,
    as_of=None,
    strict=True,
):
    point = stamp(delivery_start)
    if point is None:
        raise TypeError("Delivery start must be an unambiguous absolute timestamp.")
    state = snapshot(registry)
    rows = tuple(
        item
        for item in state.gate_rules
        if (
            item.market_id,
            item.product_id,
            item.market_area,
            item.resolution,
            item.mechanism,
        )
        == (market_id, product_id, market_area, resolution, mechanism)
    )
    rule = select_record(rows, point.value.date(), as_of, strict=strict)
    require_reference(rule.metadata, point.value.date(), as_of, strict)
    # Timedelta arithmetic acts on the canonical absolute UTC instant. It never
    # subtracts local clock readings across a DST transition.
    closure = point - rule.lead_time
    opening = None if rule.gate_opening_lead is None else point - rule.gate_opening_lead
    return GateClosureSchedule(
        rule.rule_id,
        rule.metadata.calendar_version,
        point,
        opening,
        closure,
        stamp(as_of),
        rule.metadata,
    )


__all__ = ("GateClosureRule", "GateClosureSchedule", "get_gate_closure_schedule")

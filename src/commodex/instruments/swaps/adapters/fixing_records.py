"""Published fixings from supplied records, as known at a cutoff.

Each ``fixing`` record is one publication of one benchmark for one day,
with its version and both timestamps. :func:`fixings_known_at` keeps, for
each benchmark and day, the latest version received by the cutoff, which is
what resolution may use. A record received after the cutoff is ignored, so
adding later information changes nothing.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType

from ..exceptions import SwapValidationError
from ..pricing.disruption import PublishedFixing
from .records import SwapRecord, adapt_record

__all__ = ["fixings_known_at", "published_fixings"]


def published_fixings(records: Iterable) -> tuple[PublishedFixing, ...]:
    """The fixings in ``records`` (records or payloads), in input order."""
    found = []
    for record in records:
        record = record if isinstance(record, SwapRecord) else adapt_record(record)
        if record.record_type != "fixing":
            raise SwapValidationError(f"Expected a fixing record, not {record.record_type}")
        found.append(record.value)
    return tuple(found)


def fixings_known_at(fixings: Iterable[PublishedFixing], *, known_at: datetime
                     ) -> Mapping[str, Mapping[date, Decimal]]:
    """Benchmark → day → value, from the latest version of each fixing received by ``known_at``."""
    latest: dict[tuple[str, date], PublishedFixing] = {}
    for fixing in fixings:
        if fixing.received_at > known_at:
            continue
        key = (str(fixing.benchmark_id), fixing.day)
        held = latest.get(key)
        if held is None or (fixing.version, fixing.received_at) > (held.version, held.received_at):
            latest[key] = fixing
    series: dict[str, dict[date, Decimal]] = {}
    for (benchmark, day), fixing in sorted(latest.items()):
        series.setdefault(benchmark, {})[day] = fixing.value
    return MappingProxyType({b: MappingProxyType(v) for b, v in series.items()})

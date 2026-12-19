"""Vintage discovery and vintage snapshot views (Section 41.1)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ..enums import RevisionPolicy
from .point_in_time import get_series_as_of
from .types import HistoricalObservation, VintageSnapshot, _req_utc

__all__ = (
    "get_available_vintages",
    "build_vintage_snapshot",
)


def get_available_vintages(
    observations: Iterable[HistoricalObservation],
    *,
    observable_reference: str | None = None,
) -> tuple[datetime, ...]:
    """Return sorted distinct UTC knowledge-time vintages present in ``observations`` (Section 41.1)."""
    vintages: set[datetime] = set()
    for o in observations:
        if not isinstance(o, HistoricalObservation):
            raise TypeError("All observations must be HistoricalObservation instances")
        if observable_reference is not None and o.observable_reference != observable_reference:
            continue
        vintages.add(o.knowledge_time)
    return tuple(sorted(vintages))


def build_vintage_snapshot(
    observations: Iterable[HistoricalObservation],
    *,
    observable_reference: str,
    vintage_as_of: datetime | UTCTimestamp,
    revision_policy: RevisionPolicy | str = RevisionPolicy.LATEST_AVAILABLE,
) -> VintageSnapshot:
    """Materialise an immutable :class:`VintageSnapshot` at ``vintage_as_of``."""
    vts = _req_utc(vintage_as_of, "vintage_as_of")
    resolved = get_series_as_of(
        observations,
        as_of=vts,
        observable_reference=observable_reference,
        revision_policy=revision_policy,
    )
    return VintageSnapshot(
        observable_reference=observable_reference,
        vintage_as_of=vts,
        observations=resolved,
    )

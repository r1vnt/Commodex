"""Version-scoped historical series inspection (Section 41.1)."""

from __future__ import annotations

from collections.abc import Iterable

from ...specifications.identifiers import _text
from .types import HistoricalObservation

__all__ = (
    "list_available_versions",
    "get_series_by_version",
)


def list_available_versions(
    observations: Iterable[HistoricalObservation],
    *,
    observable_reference: str | None = None,
) -> tuple[str, ...]:
    """Return all distinct non-null version labels present in ``observations``."""
    versions: set[str] = set()
    for o in observations:
        if not isinstance(o, HistoricalObservation):
            raise TypeError("All observations must be HistoricalObservation instances")
        if observable_reference is not None and o.observable_reference != observable_reference:
            continue
        if o.version is not None:
            versions.add(o.version)
    return tuple(sorted(versions))


def get_series_by_version(
    observations: Iterable[HistoricalObservation],
    *,
    version: str,
    observable_reference: str | None = None,
) -> tuple[HistoricalObservation, ...]:
    """Filter ``observations`` to those carrying an exact ``version`` label."""
    target = _text(version, "version")
    out = [
        o
        for o in observations
        if o.version == target
        and (observable_reference is None or o.observable_reference == observable_reference)
    ]
    return tuple(sorted(out, key=lambda o: (o.series_key, o.revision_number, o.observation_id)))

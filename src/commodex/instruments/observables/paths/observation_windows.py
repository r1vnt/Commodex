"""Observation window slicing and filtering for observation paths (Section 34)."""

from __future__ import annotations

from dataclasses import replace

from ..types import ObservationWindow
from .types import ObservationPath

__all__ = (
    "slice_path_to_window",
)


def slice_path_to_window(
    path: ObservationPath,
    window: ObservationWindow,
    *,
    path_id: str | None = None,
    inclusive_end: bool = True,
) -> ObservationPath:
    """Return a new :class:`ObservationPath` restricted to points within ``window``."""
    if not isinstance(path, ObservationPath):
        raise TypeError("path must be an ObservationPath")
    if not isinstance(window, ObservationWindow):
        raise TypeError("window must be an ObservationWindow")

    pts = tuple(
        p
        for p in path.points
        if (window.start <= p.timestamp <= window.end if inclusive_end else window.start <= p.timestamp < window.end)
    )
    return replace(
        path,
        path_id=path_id or f"{path.path_id}__window",
        points=pts,
        required_window=window,
    )

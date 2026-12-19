"""Aligned multi-underlying observation paths (baskets, spreads, rainbow options) (Section 34.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType

from ...specifications.identifiers import _text
from .types import ObservationPath, PathCategory, PathPoint

__all__ = (
    "MultiUnderlyingSlice",
    "MultiUnderlyingPath",
    "align_multi_underlying_paths",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class MultiUnderlyingSlice:
    """Single timestamp slice holding aligned observations across multiple underlyings."""

    timestamp: datetime
    points: Mapping[str, PathPoint]

    def __post_init__(self) -> None:
        object.__setattr__(self, "points", MappingProxyType(dict(sorted(self.points.items()))))


@dataclass(frozen=True, slots=True, kw_only=True)
class MultiUnderlyingPath:
    """Aligned collection of observation paths across multiple underlyings."""

    path_id: str
    paths: Mapping[str, ObservationPath]
    aligned_slices: tuple[MultiUnderlyingSlice, ...]
    unaligned_timestamps: tuple[datetime, ...] = ()
    category: PathCategory = PathCategory.MULTI_UNDERLYING

    def __post_init__(self) -> None:
        object.__setattr__(self, "path_id", _text(self.path_id, "path_id"))
        object.__setattr__(self, "paths", MappingProxyType(dict(sorted(self.paths.items()))))
        object.__setattr__(self, "aligned_slices", tuple(self.aligned_slices))
        object.__setattr__(self, "unaligned_timestamps", tuple(self.unaligned_timestamps))


def align_multi_underlying_paths(
    path_id: str,
    paths: Mapping[str, ObservationPath],
    *,
    require_exact_alignment: bool = False,
) -> MultiUnderlyingPath:
    """Align multiple :class:`ObservationPath` instances on common exact UTC timestamps."""
    if len(paths) < 2:
        raise ValueError("Multi-underlying alignment requires at least two paths")

    indexed: dict[str, dict[datetime, PathPoint]] = {}
    all_ts: set[datetime] = set()
    for name, path in paths.items():
        if not isinstance(path, ObservationPath):
            raise TypeError(f"Path {name!r} must be an ObservationPath")
        by_ts = {p.timestamp: p for p in path.points}
        indexed[name] = by_ts
        all_ts.update(by_ts.keys())

    aligned: list[MultiUnderlyingSlice] = []
    unaligned: list[datetime] = []
    for ts in sorted(all_ts):
        if all(ts in indexed[name] for name in paths):
            aligned.append(
                MultiUnderlyingSlice(
                    timestamp=ts,
                    points={name: indexed[name][ts] for name in paths},
                )
            )
        else:
            unaligned.append(ts)

    if require_exact_alignment and unaligned:
        raise ValueError(f"Paths have {len(unaligned)} unaligned timestamp(s) under require_exact_alignment=True")

    return MultiUnderlyingPath(
        path_id=path_id,
        paths=paths,
        aligned_slices=tuple(aligned),
        unaligned_timestamps=tuple(unaligned),
    )

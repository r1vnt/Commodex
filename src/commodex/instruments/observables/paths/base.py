"""Abstract base interface and registry for observation paths (Section 34)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from threading import RLock

from ...specifications.identifiers import _text
from .types import ObservationPath, PathCategory

__all__ = (
    "BaseObservationPath",
    "ObservationPathRegistry",
)


class BaseObservationPath(ABC):
    """Abstract base interface shared by single- and multi-underlying observation paths."""

    @property
    @abstractmethod
    def path_id(self) -> str:
        """Canonical path identifier."""

    @property
    @abstractmethod
    def category(self) -> PathCategory:
        """Path category (realised, partial_realised, forecast, scenario, simulated, etc.)."""


class ObservationPathRegistry:
    """Thread-safe registry for named :class:`ObservationPath` snapshots."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._paths: dict[str, ObservationPath] = {}

    def register(self, path: ObservationPath, *, overwrite: bool = False) -> None:
        if not isinstance(path, ObservationPath):
            raise TypeError("path must be an ObservationPath")
        with self._lock:
            if not overwrite and path.path_id in self._paths:
                raise ValueError(f"ObservationPath {path.path_id!r} is already registered")
            self._paths[path.path_id] = path

    def get(self, path_id: str) -> ObservationPath:
        key = _text(path_id, "path_id")
        with self._lock:
            if key not in self._paths:
                raise KeyError(f"Unknown ObservationPath {key!r}")
            return self._paths[key]

    def list_paths(self, *, category: PathCategory | str | None = None) -> tuple[ObservationPath, ...]:
        cat = PathCategory(str(category)) if category is not None else None
        with self._lock:
            return tuple(
                self._paths[k]
                for k in sorted(self._paths)
                if cat is None or self._paths[k].category is cat
            )

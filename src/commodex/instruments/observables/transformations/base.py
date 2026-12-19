"""Abstract transformation interface and thread-safe transformation registry (Section 32)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from threading import RLock

from ...specifications.identifiers import _text
from .types import TransformableObservation, TransformationKind

__all__ = (
    "BaseTransformation",
    "TransformationRegistry",
)


class BaseTransformation(ABC):
    """Abstract base interface for unary composable observable transformations."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Canonical transformation name."""

    @property
    @abstractmethod
    def kind(self) -> TransformationKind:
        """Transformation archetype."""

    @abstractmethod
    def apply(self, obs: TransformableObservation, *, output_id: str | None = None) -> TransformableObservation:
        """Apply this transformation, returning a new derived :class:`TransformableObservation` with provenance."""


class TransformationRegistry:
    """Thread-safe registry for named reusable :class:`BaseTransformation` instances."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._items: dict[str, BaseTransformation] = {}

    def register(self, transformation: BaseTransformation, *, overwrite: bool = False) -> None:
        if not isinstance(transformation, BaseTransformation):
            raise TypeError("transformation must be a BaseTransformation")
        with self._lock:
            if not overwrite and transformation.name in self._items:
                raise ValueError(f"Transformation {transformation.name!r} is already registered")
            self._items[transformation.name] = transformation

    def get(self, name: str) -> BaseTransformation:
        key = _text(name, "name")
        with self._lock:
            if key not in self._items:
                raise KeyError(f"Unknown transformation {key!r}")
            return self._items[key]

    def list_names(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._items))

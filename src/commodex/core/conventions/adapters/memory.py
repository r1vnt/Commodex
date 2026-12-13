"""Programmatic in-memory convention provider adapter."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from threading import RLock
from typing import Any

from ..enums import ConventionFamily, SourceType
from ..types import ConventionId, ConventionSpec, ConventionVersion
from .base import BaseConventionProvider, parse_convention_spec

__all__ = [
    "MemoryConventionProvider",
]


class MemoryConventionProvider(BaseConventionProvider):
    """Thread-safe programmatic convention provider backed by in-memory definitions."""

    def __init__(
        self,
        conventions: Iterable[ConventionSpec | Mapping[str, Any]] = (),
        *,
        provider_id: str = "memory",
    ) -> None:
        super().__init__(provider_id)
        self._lock = RLock()
        self._store: dict[tuple[str, str], ConventionSpec] = {}
        self.add_many(conventions)

    def add(
        self,
        convention: ConventionSpec | Mapping[str, Any],
        *,
        overwrite: bool = False,
    ) -> None:
        spec = parse_convention_spec(
            convention,
            default_source_type=SourceType.USER_DEFINED,
            default_source_name=self.provider_id,
        )
        key = (str(spec.convention_id), str(spec.version))
        with self._lock:
            if not overwrite and key in self._store:
                raise ValueError(
                    f"Duplicate convention {spec.reference} in provider {self.provider_id!r}"
                )
            self._store[key] = spec

    def add_many(
        self,
        conventions: Iterable[ConventionSpec | Mapping[str, Any]],
        *,
        overwrite: bool = False,
    ) -> None:
        for item in conventions:
            self.add(item, overwrite=overwrite)

    def remove(self, convention_id: str, *, version: str | None = None) -> int:
        target_id = str(ConventionId(convention_id))
        target_ver = str(ConventionVersion(version)) if version is not None else None
        removed = 0
        with self._lock:
            keys = [
                k
                for k in self._store
                if k[0] == target_id and (target_ver is None or k[1] == target_ver)
            ]
            for k in keys:
                del self._store[k]
                removed += 1
        return removed

    def clear(self) -> None:
        with self._lock:
            self._store.clear()

    def list_conventions(
        self,
        *,
        family: ConventionFamily | None = None,
    ) -> tuple[ConventionSpec, ...]:
        target_family = ConventionFamily(family) if family is not None else None
        with self._lock:
            specs = list(self._store.values())
        ordered = sorted(specs, key=lambda s: (str(s.convention_id), str(s.version)))
        if target_family is not None:
            ordered = [s for s in ordered if s.family == target_family]
        return tuple(ordered)

    def __len__(self) -> int:
        with self._lock:
            return len(self._store)

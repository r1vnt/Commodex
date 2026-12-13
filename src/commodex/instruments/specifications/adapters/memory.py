"""In-memory programmatic specification provider adapter."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from threading import RLock
from typing import Any

from ..base import ProductSpecification
from .base import BaseSpecificationAdapter, ProviderCategory, parse_specification_record

__all__ = ["MemorySpecificationAdapter"]


class MemorySpecificationAdapter(BaseSpecificationAdapter):
    """Thread-safe programmatic in-memory specification provider."""

    def __init__(
        self,
        specifications: Iterable[ProductSpecification | Mapping[str, Any]] = (),
        *,
        provider_id: str = "memory",
        category: ProviderCategory | str = ProviderCategory.USER_CONFIGURATION,
    ) -> None:
        super().__init__(provider_id, category=category)
        self._lock = RLock()
        self._specs: dict[tuple[str, str], ProductSpecification] = {}
        for item in specifications:
            self.add(item)

    def add(self, spec: ProductSpecification | Mapping[str, Any], *, overwrite: bool = False) -> None:
        parsed = parse_specification_record(spec, provider_id=self.provider_id)
        key = (str(parsed.specification_id), str(parsed.version))
        with self._lock:
            if not overwrite and key in self._specs:
                raise ValueError(f"Duplicate specification {key!r} in provider {self.provider_id!r}")
            self._specs[key] = parsed

    def remove(self, specification_id: str, version: str | None = None) -> int:
        with self._lock:
            keys = [
                k
                for k in self._specs
                if k[0] == specification_id and (version is None or k[1] == version)
            ]
            for k in keys:
                del self._specs[k]
            return len(keys)

    def list_specifications(self) -> tuple[ProductSpecification, ...]:
        with self._lock:
            return tuple(self._specs[k] for k in sorted(self._specs))

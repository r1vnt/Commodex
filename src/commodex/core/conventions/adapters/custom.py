"""Extensible custom convention provider for proprietary databases and external APIs.

Users can either supply callables to :class:`CustomConventionProvider` or subclass it
(e.g. ``class MyInternalConventionProvider(CustomConventionProvider): ...``) and register
directly via ``registry.register_provider(MyInternalConventionProvider(...))``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from threading import RLock
from typing import Any

from ..enums import ConventionFamily, SourceType
from ..types import ConventionContext, ConventionSpec
from .base import (
    AdapterError,
    BaseConventionProvider,
    ConventionNotFoundError,
    parse_convention_spec,
)

__all__ = [
    "CustomConventionProvider",
]

ListCallback = Callable[[ConventionFamily | None], Iterable[ConventionSpec | Mapping[str, Any]]]
GetCallback = Callable[
    [str, ConventionContext | None], ConventionSpec | Mapping[str, Any] | None
]


class CustomConventionProvider(BaseConventionProvider):
    """Adapter socket for proprietary databases, internal services, and external market-data APIs."""

    def __init__(
        self,
        provider_id: str,
        *,
        list_fn: ListCallback | None = None,
        get_fn: GetCallback | None = None,
        cache_catalogue: bool = False,
        default_source_type: SourceType = SourceType.EXTERNAL_PROVIDER,
    ) -> None:
        super().__init__(provider_id)
        if list_fn is not None and not callable(list_fn):
            raise TypeError("list_fn must be callable")
        if get_fn is not None and not callable(get_fn):
            raise TypeError("get_fn must be callable")
        if type(cache_catalogue) is not bool:
            raise TypeError("cache_catalogue must be bool")

        self._list_fn = list_fn
        self._get_fn = get_fn
        self._cache_catalogue = cache_catalogue
        self._default_source_type = SourceType(default_source_type)
        self._lock = RLock()
        self._cached_specs: tuple[ConventionSpec, ...] | None = None

    def fetch_all_conventions(
        self,
        *,
        family: ConventionFamily | None = None,
    ) -> Iterable[ConventionSpec | Mapping[str, Any]]:
        """Override in subclasses or pass ``list_fn`` to supply conventions from an external system."""
        if self._list_fn is None:
            raise NotImplementedError(
                f"{type(self).__name__} must pass list_fn or override fetch_all_conventions()"
            )
        return self._list_fn(family)

    def fetch_convention(
        self,
        convention_id: str,
        *,
        context: ConventionContext | None = None,
    ) -> ConventionSpec | Mapping[str, Any] | None:
        """Optionally override in subclasses or pass ``get_fn`` for direct single-item lookup."""
        if self._get_fn is not None:
            return self._get_fn(convention_id, context)
        return None

    def invalidate_cache(self) -> None:
        """Clear any cached catalogue so the next lookup queries the backing system."""
        with self._lock:
            self._cached_specs = None

    def _normalize(
        self, items: Iterable[ConventionSpec | Mapping[str, Any]]
    ) -> tuple[ConventionSpec, ...]:
        parsed: dict[tuple[str, str], ConventionSpec] = {}
        for item in items:
            spec = parse_convention_spec(
                item,
                default_source_type=self._default_source_type,
                default_source_name=self.provider_id,
            )
            key = (str(spec.convention_id), str(spec.version))
            if key in parsed:
                raise AdapterError(
                    f"Duplicate convention {spec.reference} returned by provider {self.provider_id!r}"
                )
            parsed[key] = spec
        return tuple(parsed[k] for k in sorted(parsed))

    def list_conventions(
        self,
        *,
        family: ConventionFamily | None = None,
    ) -> tuple[ConventionSpec, ...]:
        target_family = ConventionFamily(family) if family is not None else None
        if self._cache_catalogue:
            with self._lock:
                if self._cached_specs is None:
                    self._cached_specs = self._normalize(self.fetch_all_conventions(family=None))
                specs = self._cached_specs
            if target_family is not None:
                return tuple(s for s in specs if s.family == target_family)
            return specs

        specs = self._normalize(self.fetch_all_conventions(family=target_family))
        if target_family is not None:
            return tuple(s for s in specs if s.family == target_family)
        return specs

    def get_convention(
        self,
        convention_id: str,
        *,
        context: ConventionContext | None = None,
    ) -> ConventionSpec:
        direct = self.fetch_convention(convention_id, context=context)
        if direct is not None:
            spec = parse_convention_spec(
                direct,
                default_source_type=self._default_source_type,
                default_source_name=self.provider_id,
            )
            if context is not None:
                spec.validate_context(context)
            return spec
        try:
            return super().get_convention(convention_id, context=context)
        except ConventionNotFoundError:
            raise

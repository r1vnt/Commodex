"""Observation provider identity descriptors (Section 40)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from .types import ProviderCategory, _freeze_meta, _opt_text

__all__ = ("ProviderIdentity",)


@dataclass(frozen=True, slots=True, kw_only=True)
class ProviderIdentity:
    """Declarative metadata for an external or internal observation provider (no hardcoded vendors)."""

    provider_id: str
    name: str
    category: ProviderCategory | str = ProviderCategory.CUSTOM
    administrator_reference: str | None = None
    is_official_benchmark_administrator: bool = False
    external_identifiers: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "provider_id", _text(self.provider_id, "provider_id"))
        object.__setattr__(self, "name", _text(self.name, "name"))
        cat = self.category if isinstance(self.category, ProviderCategory) else ProviderCategory(str(self.category))
        object.__setattr__(self, "category", cat)
        object.__setattr__(self, "administrator_reference", _opt_text(self.administrator_reference, "administrator_reference"))
        if not isinstance(self.is_official_benchmark_administrator, bool):
            raise TypeError("is_official_benchmark_administrator must be a bool")
        ext = {
            _text(k, "external_identifier_key"): _text(v, "external_identifier_value")
            for k, v in (self.external_identifiers or {}).items()
        }
        object.__setattr__(self, "external_identifiers", MappingProxyType(dict(sorted(ext.items()))))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

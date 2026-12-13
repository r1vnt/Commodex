"""Composite multi-source specification provider adapter."""

from __future__ import annotations

from collections.abc import Iterable

from ..base import ProductSpecification
from ..registry import SpecificationProviderProtocol
from .base import AdapterError, BaseSpecificationAdapter, ProviderCategory

__all__ = ["CompositeSpecificationAdapter"]


class CompositeSpecificationAdapter(BaseSpecificationAdapter):
    """Combines multiple heterogeneous specification providers in deterministic priority order."""

    def __init__(
        self,
        providers: Iterable[SpecificationProviderProtocol],
        *,
        provider_id: str = "composite",
        category: ProviderCategory | str = ProviderCategory.INTERNAL_TRADING_SYSTEM,
    ) -> None:
        super().__init__(provider_id, category=category)
        provs = tuple(providers)
        if not provs:
            raise AdapterError("CompositeSpecificationAdapter requires at least one child provider")
        if any(not isinstance(p, SpecificationProviderProtocol) for p in provs):
            raise TypeError("All child providers must implement list_specifications()")
        self._providers = provs

    @property
    def providers(self) -> tuple[SpecificationProviderProtocol, ...]:
        return self._providers

    def list_specifications(self) -> tuple[ProductSpecification, ...]:
        merged: list[ProductSpecification] = []
        seen_refs: set[object] = set()
        for prov in self._providers:
            for spec in prov.list_specifications():
                if spec.reference not in seen_refs:
                    merged.append(spec)
                    seen_refs.add(spec.reference)
        return tuple(sorted(merged, key=lambda s: (str(s.specification_id), str(s.version))))

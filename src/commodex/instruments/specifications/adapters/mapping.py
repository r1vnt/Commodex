"""Python mapping specification provider adapter."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..base import ProductSpecification
from .base import AdapterError, BaseSpecificationAdapter, ProviderCategory, parse_specification_record

__all__ = ["MappingSpecificationAdapter"]


class MappingSpecificationAdapter(BaseSpecificationAdapter):
    """Adapts a user-supplied Python mapping of specification records into a provider."""

    def __init__(
        self,
        mapping: Mapping[str, ProductSpecification | Mapping[str, Any]],
        *,
        provider_id: str = "mapping",
        category: ProviderCategory | str = ProviderCategory.USER_CONFIGURATION,
    ) -> None:
        if not isinstance(mapping, Mapping):
            raise AdapterError("Expected a Mapping of specification records")
        super().__init__(provider_id, category=category)
        specs: list[ProductSpecification] = []
        for key, item in mapping.items():
            if isinstance(item, Mapping) and "specification_id" not in item:
                item = {**item, "specification_id": str(key)}
            specs.append(parse_specification_record(item, provider_id=self.provider_id))
        self._specs = tuple(sorted(specs, key=lambda s: (str(s.specification_id), str(s.version))))

    def list_specifications(self) -> tuple[ProductSpecification, ...]:
        return self._specs

"""Public specification types, resolution records and immutable snapshots."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from ...core.conventions.types import EffectivePeriod
from ._common import (
    ContractSeries, ProductFamily, SpecificationContext, SpecificationMetadata,
    SpecificationOverride, SpecificationReference,
)
from .base import ProductSpecification
from .identifiers import (
    SpecificationId,
    ProductId,
    InstrumentId,
    CommodityId,
    ContractId,
    GradeId,
    LocationId,
    VenueId,
    SpecificationVersion,
)

__all__ = [
    "SpecificationId",
    "ProductId",
    "InstrumentId",
    "CommodityId",
    "ContractId",
    "GradeId",
    "LocationId",
    "VenueId",
    "SpecificationVersion",
    "SpecificationReference",
    "SpecificationContext",
    "SpecificationMetadata",
    "SpecificationOverride",
    "SpecificationResolution",
    "SpecificationSnapshot",
    "EffectivePeriod",
    "ContractSeries",
    "ProductFamily",
    "ProductSpecification",
]


@dataclass(frozen=True, slots=True)
class SpecificationResolution:
    specification: ProductSpecification
    context: SpecificationContext
    override: SpecificationOverride | None = None
    effective_specification: ProductSpecification = field(init=False)

    def __post_init__(self):
        spec = self.specification
        if not isinstance(spec, ProductSpecification):
            raise TypeError("Expected a ProductSpecification")
        if not spec.applies_to(self.context):
            raise ValueError("Specification does not apply to the requested context")
        change = self.override
        if change is None:
            object.__setattr__(self, "effective_specification", spec)
            return
        if not isinstance(change, SpecificationOverride):
            raise TypeError("Expected a SpecificationOverride")
        if change.contract_id != self.context.contract_id:
            raise ValueError("Override requires the matching contract")
        object.__setattr__(self, "effective_specification", spec.with_override(change))

    @property
    def parameters(self) -> Mapping[str, object]:
        return self.effective_specification.parameters


@dataclass(frozen=True, slots=True)
class SpecificationSnapshot:
    """Immutable collection keyed by specification identity and opaque version."""

    specifications: tuple[ProductSpecification, ...] = ()

    def __post_init__(self):
        items = tuple(self.specifications)
        if not all(isinstance(item, ProductSpecification) for item in items):
            raise TypeError("Expected ProductSpecification records")
        if len({item.reference for item in items}) != len(items):
            raise ValueError("Duplicate specification version")
        object.__setattr__(self, "specifications", items)

    def resolve(
        self, reference: SpecificationReference | str, *,
        context: SpecificationContext = SpecificationContext(),
        override: SpecificationOverride | None = None,
    ) -> SpecificationResolution:
        """Require a unique applicable definition, without sorting version labels."""
        if isinstance(reference, str):
            reference = SpecificationReference(SpecificationId(reference))
        if not isinstance(reference, SpecificationReference):
            raise TypeError("Expected a specification ID or reference")
        matches = [
            item for item in self.specifications
            if item.specification_id == reference.specification_id
            and reference.version in (None, item.version)
            and item.applies_to(context)
        ]
        if not matches:
            raise LookupError(f"No applicable specification for {reference}")
        if len(matches) > 1:
            raise ValueError(f"Ambiguous specification {reference}")
        return SpecificationResolution(matches[0], context, override)

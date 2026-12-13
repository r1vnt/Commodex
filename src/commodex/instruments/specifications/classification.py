"""Commodity taxonomy and independent descriptors for physical and financial products.

A group is qualified by its sector. A commodity has one permanent ID and can
participate in many groups. Subtypes narrow that commodity without prescribing
its grade, origin, delivery point or measured chemical characteristics.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import TYPE_CHECKING, Self

from ._common import SpecificationReference, _parameters
from .enums import CommoditySector
from .identifiers import CommodityId, GradeId, LocationId, _text

if TYPE_CHECKING:
    from .base import ProductSpecification

__all__ = [
    "CommodityGroup",
    "CommodityDefinition",
    "CommodityClassification",
    "CommodityTaxonomy",
    "DEFAULT_COMMODITY_TAXONOMY",
    "classify_commodity",
]

_METAL_SECTORS = frozenset({
    CommoditySector.INDUSTRIAL_METALS, CommoditySector.PRECIOUS_METALS,
    CommoditySector.FERROUS_METALS,
})


@dataclass(frozen=True, slots=True, order=True)
class CommodityGroup:
    sector: CommoditySector
    group_id: str

    def __post_init__(self):
        object.__setattr__(self, "sector", CommoditySector(self.sector))
        object.__setattr__(self, "group_id", _text(self.group_id, "group_id"))

    def matches(self, sector: CommoditySector | str) -> bool:
        """METALS includes the three dedicated metal sectors."""
        sector = CommoditySector(sector)
        return self.sector == sector or (
            sector == CommoditySector.METALS and self.sector in _METAL_SECTORS
        )


@dataclass(frozen=True, slots=True)
class CommodityDefinition:
    commodity_id: CommodityId
    memberships: tuple[CommodityGroup, ...]
    subtypes: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "commodity_id", CommodityId(self.commodity_id))
        groups = tuple(self.memberships)
        if not all(isinstance(group, CommodityGroup) for group in groups):
            raise TypeError("Expected CommodityGroup memberships")
        if not groups or len(set(groups)) != len(groups):
            raise ValueError("Supply one or more distinct commodity groups")
        if isinstance(self.subtypes, str):
            raise TypeError("Expected a collection of subtypes")
        subtypes = tuple(_text(item, "subtype") for item in self.subtypes)
        if len(set(subtypes)) != len(subtypes):
            raise ValueError("Duplicate commodity subtype")
        object.__setattr__(self, "memberships", tuple(sorted(groups)))
        object.__setattr__(self, "subtypes", subtypes)

    def belongs_to(self, sector: CommoditySector | str, group_id: str | None = None) -> bool:
        return any(
            group.matches(sector) and (group_id is None or group.group_id == group_id)
            for group in self.memberships
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class CommodityClassification:
    """A classified instance. Descriptors never change its taxonomy memberships."""

    definition: CommodityDefinition
    subtype: str | None = None
    grade_id: GradeId | None = None
    origin: str | None = None
    location_id: LocationId | None = None
    chemical_characteristics: Mapping[str, object] = field(default_factory=dict)
    specification: SpecificationReference | None = None

    def __post_init__(self):
        if not isinstance(self.definition, CommodityDefinition):
            raise TypeError("Expected a CommodityDefinition")
        if self.subtype is not None:
            subtype = _text(self.subtype, "subtype")
            if subtype not in self.definition.subtypes:
                raise ValueError(f"Unknown subtype {subtype!r} for {self.commodity_id}")
            object.__setattr__(self, "subtype", subtype)
        if self.grade_id is not None:
            object.__setattr__(self, "grade_id", GradeId(self.grade_id))
        if self.location_id is not None:
            object.__setattr__(self, "location_id", LocationId(self.location_id))
        if self.origin is not None:
            object.__setattr__(self, "origin", _text(self.origin, "origin"))
        if self.specification is not None and not isinstance(self.specification, SpecificationReference):
            raise TypeError("Expected a SpecificationReference")
        object.__setattr__(self, "chemical_characteristics", _parameters(self.chemical_characteristics))

    @property
    def commodity_id(self) -> CommodityId:
        return self.definition.commodity_id

    @property
    def memberships(self) -> tuple[CommodityGroup, ...]:
        return self.definition.memberships

    @property
    def paths(self) -> tuple[tuple[str, ...], ...]:
        suffix = () if self.subtype is None else (self.subtype,)
        return tuple(
            (group.sector.value, group.group_id, self.commodity_id, *suffix)
            for group in self.memberships
        )


@dataclass(frozen=True, slots=True)
class CommodityTaxonomy:
    """Immutable catalogue. Extensions return a new catalogue for the caller."""

    definitions: tuple[CommodityDefinition, ...] = ()
    _index: Mapping[CommodityId, CommodityDefinition] = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        index = {}
        for item in self.definitions:
            if not isinstance(item, CommodityDefinition):
                raise TypeError("Expected CommodityDefinition records")
            if item.commodity_id in index:
                raise ValueError(f"Duplicate commodity ID {item.commodity_id}")
            index[item.commodity_id] = item
        object.__setattr__(self, "definitions", tuple(index[key] for key in sorted(index)))
        object.__setattr__(self, "_index", MappingProxyType(index))

    def get(self, commodity_id: str) -> CommodityDefinition:
        return self._index[CommodityId(commodity_id)]

    def list_sectors(self) -> tuple[CommoditySector, ...]:
        return tuple(sorted({group.sector for group in self.list_groups()}))

    def list_groups(self, sector: CommoditySector | str | None = None) -> tuple[CommodityGroup, ...]:
        return tuple(sorted({
            group for item in self.definitions for group in item.memberships
            if sector is None or group.matches(sector)
        }))

    def list_commodities(
        self, sector: CommoditySector | str | None = None, group_id: str | None = None,
    ) -> tuple[CommodityId, ...]:
        return tuple(
            item.commodity_id for item in self.definitions
            if any((sector is None or group.matches(sector))
                   and (group_id is None or group.group_id == group_id)
                   for group in item.memberships)
        )

    def list_subtypes(self, commodity_id: str) -> tuple[str, ...]:
        return self.get(commodity_id).subtypes

    def classify(self, commodity_id: str, **descriptors) -> CommodityClassification:
        return CommodityClassification(definition=self.get(commodity_id), **descriptors)

    def classify_product(self, product: ProductSpecification, **descriptors) -> CommodityClassification:
        """Check the declared sector and retain every membership of the underlying."""
        definition = self.get(product.commodity_id)
        if product.commodity_sector is not None and not definition.belongs_to(product.commodity_sector):
            raise ValueError(f"{product.commodity_id} does not belong to {product.commodity_sector}")
        return CommodityClassification(
            definition=definition, specification=product.reference, **descriptors
        )

    def with_commodity(self, definition: CommodityDefinition) -> Self:
        return type(self)((*self.definitions, definition))

    def extend(
        self, commodity_id: str, *, memberships: Iterable[CommodityGroup] = (),
        subtypes: Iterable[str] = (),
    ) -> Self:
        """Add memberships or subtypes to an existing commodity without changing its ID."""
        current = self.get(commodity_id)
        if isinstance(subtypes, str):
            raise TypeError("Expected a collection of subtypes")
        updated = replace(
            current, memberships=(*current.memberships, *memberships),
            subtypes=(*current.subtypes, *subtypes),
        )
        return type(self)(tuple(updated if item is current else item for item in self.definitions))


def _build_taxonomy() -> CommodityTaxonomy:
    from .reference_data.commodity_groups import GROUPS, SUBTYPES

    memberships: dict[str, list[CommodityGroup]] = {}
    for sector, groups in GROUPS.items():
        for group_id, commodities in groups.items():
            group = CommodityGroup(CommoditySector(sector), group_id)
            for commodity in commodities:
                memberships.setdefault(commodity, []).append(group)
    return CommodityTaxonomy(tuple(
        CommodityDefinition(CommodityId(key), tuple(groups), SUBTYPES.get(key, ()))
        for key, groups in memberships.items()
    ))


DEFAULT_COMMODITY_TAXONOMY = _build_taxonomy()


def classify_commodity(
    commodity_id: str, *, taxonomy: CommodityTaxonomy = DEFAULT_COMMODITY_TAXONOMY,
    **descriptors,
) -> CommodityClassification:
    """Classify a commodity by its case-sensitive ID without inferring physical attributes."""
    return taxonomy.classify(commodity_id, **descriptors)

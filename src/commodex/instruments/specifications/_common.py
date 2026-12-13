"""Immutable instrument definitions, resolution inputs and audit records.

A product can have many listed instruments. A contract identifies a particular
agreement involving an instrument. Trades and positions are outside this model.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from types import MappingProxyType

from ...core.calendar.provenance import freeze_audit_value
from ...core.calendar.types import UTCTimestamp
from ...core.conventions.types import ConventionReference, ConventionSource
from .enums import MarketType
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
    _text,
)


def _members(values, kind):
    if isinstance(values, (str, bytes)):
        raise TypeError("Expected a collection of identifiers")
    members = tuple(kind(value) for value in values)
    if len(set(members)) != len(members):
        raise ValueError(f"Duplicate {kind.__name__}")
    return members


@dataclass(frozen=True, slots=True)
class ProductFamily:
    """Products grouped by a common classification."""

    family_id: str
    product_ids: tuple[ProductId, ...]

    def __post_init__(self):
        object.__setattr__(self, "family_id", _text(self.family_id, "family_id"))
        object.__setattr__(self, "product_ids", _members(self.product_ids, ProductId))


@dataclass(frozen=True, slots=True)
class ContractSeries:
    """Ordered tradable maturities of one product, independent of executed trades."""

    product_id: ProductId
    instrument_ids: tuple[InstrumentId, ...]

    def __post_init__(self):
        object.__setattr__(self, "product_id", ProductId(self.product_id))
        object.__setattr__(self, "instrument_ids", _members(self.instrument_ids, InstrumentId))


@dataclass(frozen=True, slots=True)
class SpecificationReference:
    specification_id: SpecificationId
    version: SpecificationVersion | None = None

    def __post_init__(self):
        object.__setattr__(self, "specification_id", SpecificationId(self.specification_id))
        if self.version is not None:
            object.__setattr__(self, "version", SpecificationVersion(self.version))


@dataclass(frozen=True, slots=True, kw_only=True)
class SpecificationContext:
    """Optional identity filters, business date and independent information cutoff."""

    commodity_id: CommodityId | None = None
    product_id: ProductId | None = None
    instrument_id: InstrumentId | None = None
    contract_id: ContractId | None = None
    grade_id: GradeId | None = None
    location_id: LocationId | None = None
    venue_id: VenueId | None = None
    instrument_type: str | None = None
    market_type: MarketType | None = None
    currency: str | None = None
    jurisdiction: str | None = None
    effective_date: date | None = None
    as_of: datetime | None = None

    def __post_init__(self):
        for name, kind in (
            ("commodity_id", CommodityId), ("product_id", ProductId),
            ("instrument_id", InstrumentId), ("contract_id", ContractId),
            ("grade_id", GradeId), ("location_id", LocationId), ("venue_id", VenueId),
        ):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, kind(value))
        for name in ("instrument_type", "currency", "jurisdiction"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _text(value, name))
        if self.market_type is not None:
            object.__setattr__(self, "market_type", MarketType(self.market_type))
        if self.effective_date is not None and type(self.effective_date) is not date:
            raise TypeError("effective_date must be a civil date")
        if self.as_of is not None:
            object.__setattr__(self, "as_of", UTCTimestamp(self.as_of).value)


@dataclass(frozen=True, slots=True)
class SpecificationMetadata:
    description: str = ""
    sources: tuple[ConventionSource, ...] = ()

    def __post_init__(self):
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        sources = tuple(self.sources)
        if not all(isinstance(source, ConventionSource) for source in sources):
            raise TypeError("Expected Core ConventionSource records")
        object.__setattr__(self, "sources", sources)


def _parameters(values: Mapping[str, object]) -> Mapping[str, object]:
    """Detach term trees while retaining typed specification and Core references."""
    if not isinstance(values, Mapping):
        raise TypeError("Expected a parameter mapping")
    active = set()
    nodes = 0

    def freeze(value):
        nonlocal nodes
        nodes += 1
        if nodes > 100_000:
            raise ValueError("Specification parameter tree is too large")
        if isinstance(value, (SpecificationReference, ConventionReference)):
            return value
        if not isinstance(value, (Mapping, tuple, list, set, frozenset)):
            return freeze_audit_value(value)
        if id(value) in active or len(active) >= 64:
            raise ValueError("Recursive or excessively nested specification parameters")
        active.add(id(value))
        try:
            if isinstance(value, Mapping):
                result = {}
                for key, child in value.items():
                    name = _text(key, "parameter").lower().replace(" ", "_").replace("-", "_")
                    if name in {"position_size", "execution_price", "current_market_value", "market_value"}:
                        raise ValueError(f"{key} belongs to trade or position data")
                    result[str(key)] = freeze(child)
                return MappingProxyType(result)
            container = frozenset if isinstance(value, (set, frozenset)) else tuple
            return container(freeze(child) for child in value)
        finally:
            active.remove(id(value))

    return freeze(values)


@dataclass(frozen=True, slots=True)
class SpecificationOverride:
    """Top-level replacements limited to one agreement."""

    target: SpecificationReference
    contract_id: ContractId
    changes: Mapping[str, object]
    reason: str

    def __post_init__(self):
        if not isinstance(self.target, SpecificationReference):
            raise TypeError("Expected a SpecificationReference")
        object.__setattr__(self, "contract_id", ContractId(self.contract_id))
        from .delivery import DeliverySpecification
        from .quality import QualitySpecification
        from .lifecycle import LifecycleSpecification
        from .trading import TradingSpecification
        from .underlying import UnderlyingSpecification, UnderlyingSchedule
        from .settlement import SettlementSpecification
        from .quantity import QuantitySpecification
        from .quotation import QuotationSpecification

        if not isinstance(self.changes, Mapping):
            raise TypeError("Expected a changes mapping")
        changes = dict(self.changes)
        sections = {}
        for name, kind in (("quotation", QuotationSpecification), ("quantity", QuantitySpecification),
                           ("underlying", (UnderlyingSpecification, UnderlyingSchedule)),
                           ("trading", TradingSpecification),
                           ("lifecycle", LifecycleSpecification),
                           ("settlement", SettlementSpecification),
                           ("delivery", DeliverySpecification), ("quality", QualitySpecification)):
            if isinstance(changes.get(name), kind):
                sections[name] = changes.pop(name)
        frozen = MappingProxyType({**_parameters(changes), **sections})
        object.__setattr__(self, "changes", frozen)
        if not self.changes:
            raise ValueError("An override requires changes")
        object.__setattr__(self, "reason", _text(self.reason, "reason"))

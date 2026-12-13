"""Reusable product terms. Calculation and schedule engines remain in Core."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from datetime import date, datetime
from types import MappingProxyType
from typing import Self

from ...core.calendar.types import UTCTimestamp
from ...core.conventions.types import ConventionReference, EffectivePeriod
from ._common import (
    SpecificationContext, SpecificationMetadata, SpecificationOverride,
    SpecificationReference, _parameters,
)
from .enums import CommoditySector, InstrumentType, MarketType, SettlementType, SpecificationStatus
from .contractual import ContractualSpecification
from .currency import CurrencySpecification
from .delivery import DeliverySpecification
from .quality import QualitySpecification
from .lifecycle import LifecycleSpecification
from .pricing import PricingSpecification
from .regulatory import RegulatorySpecification
from .trading import TradingSpecification
from .underlying import UnderlyingSchedule, UnderlyingSpecification, validate_dependencies, validate_underlying
from .settlement import PhysicalDeliveryMechanism, SettlementSpecification
from .quantity import QuantitySpecification
from .quotation import QuotationSpecification
from .identifiers import (
    CommodityId, ProductId, SpecificationId, SpecificationVersion, VenueId, _text,
)

__all__ = ["ProductSpecification"]

_Section = Mapping[str, object] | SpecificationReference | ConventionReference
_SECTIONS = (
    "quotation", "quantity", "settlement", "lifecycle", "underlying", "delivery",
    "quality", "trading", "pricing", "currency", "contractual", "regulatory",
)


def _references(value, kind):
    if isinstance(value, kind):
        yield value
    elif isinstance(value, Mapping):
        for key in sorted(value):
            yield from _references(value[key], kind)
    elif isinstance(value, (tuple, frozenset)):
        items = sorted(value, key=repr) if isinstance(value, frozenset) else value
        for item in items:
            yield from _references(item, kind)


@dataclass(frozen=True, slots=True, kw_only=True)
class ProductSpecification:
    """A versioned definition, independent of trades and positions.

    Supply section mappings or explicit references. Legacy parameter-only
    records remain resolvable but cannot establish tradeability.
    """

    specification_id: SpecificationId
    version: SpecificationVersion
    product_id: ProductId
    commodity_id: CommodityId
    instrument_type: InstrumentType
    name: str | None = None
    market_type: MarketType | None = None
    commodity_sector: CommoditySector | None = None
    status: SpecificationStatus = SpecificationStatus.ACTIVE
    quotation: _Section | QuotationSpecification | None = None
    quantity: _Section | QuantitySpecification | None = None
    settlement: _Section | SettlementSpecification | None = None
    lifecycle: _Section | LifecycleSpecification | None = None
    underlying: _Section | UnderlyingSpecification | UnderlyingSchedule | None = None
    delivery: _Section | DeliverySpecification | None = None
    quality: _Section | QualitySpecification | None = None
    trading: _Section | TradingSpecification | None = None
    pricing: _Section | PricingSpecification | None = None
    currency: _Section | CurrencySpecification | None = None
    contractual: _Section | ContractualSpecification | None = None
    regulatory: _Section | RegulatorySpecification | None = None
    venue_id: VenueId | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)
    conventions: Mapping[str, ConventionReference] = field(default_factory=dict)
    references: tuple[SpecificationReference, ...] = ()
    effective_period: EffectivePeriod = EffectivePeriod()
    published_at: datetime | None = None
    metadata: SpecificationMetadata | None = SpecificationMetadata()

    def __post_init__(self):
        object.__setattr__(self, "specification_id", SpecificationId(self.specification_id))
        object.__setattr__(self, "version", SpecificationVersion(self.version))
        object.__setattr__(self, "product_id", ProductId(self.product_id))
        object.__setattr__(self, "commodity_id", CommodityId(self.commodity_id))
        object.__setattr__(self, "instrument_type", InstrumentType(self.instrument_type))
        object.__setattr__(self, "status", SpecificationStatus(self.status))
        if self.name is not None:
            object.__setattr__(self, "name", _text(self.name, "name"))
        if self.market_type is not None:
            object.__setattr__(self, "market_type", MarketType(self.market_type))
        if self.commodity_sector is not None:
            object.__setattr__(self, "commodity_sector", CommoditySector(self.commodity_sector))
        for name in _SECTIONS:
            section = getattr(self, name)
            if name == "quotation" and isinstance(section, QuotationSpecification):
                continue
            if name == "quantity" and isinstance(section, QuantitySpecification):
                continue
            if name == "underlying" and isinstance(section, (UnderlyingSpecification, UnderlyingSchedule)):
                continue
            if name == "trading" and isinstance(section, TradingSpecification):
                if section.venue.market_type != self.market_type:
                    raise ValueError("Trading market conflicts with product")
                venue_id = section.venue.venue_id
                if self.venue_id is None:
                    object.__setattr__(self, "venue_id", venue_id)
                elif venue_id is not None and VenueId(self.venue_id) != venue_id:
                    raise ValueError("Trading venue conflicts with product")
                continue
            if name == "lifecycle" and isinstance(section, LifecycleSpecification):
                if section.product_id != self.product_id:
                    raise ValueError("Lifecycle belongs to another product")
                continue
            if name == "settlement" and isinstance(section, SettlementSpecification):
                continue
            if name == "delivery" and isinstance(section, DeliverySpecification):
                continue
            if name == "quality" and isinstance(section, QualitySpecification):
                if section.grade.commodity_id != self.commodity_id:
                    raise ValueError("Grade commodity conflicts with product")
                continue
            if name == "pricing" and isinstance(section, PricingSpecification):
                continue
            if name == "currency" and isinstance(section, CurrencySpecification):
                continue
            if name == "contractual" and isinstance(section, ContractualSpecification):
                continue
            if name == "regulatory" and isinstance(section, RegulatorySpecification):
                continue
            if section is not None and not isinstance(section, (SpecificationReference, ConventionReference)):
                object.__setattr__(self, name, _parameters(section))
        if self.venue_id is not None:
            object.__setattr__(self, "venue_id", VenueId(self.venue_id))
        object.__setattr__(self, "parameters", _parameters(self.parameters))
        if not isinstance(self.conventions, Mapping):
            raise TypeError("Expected a mapping of convention roles")
        roles = {}
        for role, ref in self.conventions.items():
            key = _text(role, "role")
            if key in roles:
                raise ValueError(f"Duplicate convention role {key}")
            if not isinstance(ref, ConventionReference):
                raise TypeError("Expected a Core ConventionReference")
            roles[key] = ref
        object.__setattr__(self, "conventions", MappingProxyType(roles))
        refs = tuple(self.references)
        if not all(isinstance(ref, SpecificationReference) for ref in refs):
            raise TypeError("Expected specification references")
        object.__setattr__(self, "references", refs)
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("Expected an EffectivePeriod")
        if self.metadata is not None and not isinstance(self.metadata, SpecificationMetadata):
            raise TypeError("Expected SpecificationMetadata")
        if self.published_at is not None:
            object.__setattr__(self, "published_at", UTCTimestamp(self.published_at).value)

        self.validate()

    @property
    def reference(self) -> SpecificationReference:
        return SpecificationReference(self.specification_id, self.version)

    def _legacy(self) -> bool:
        return (
            bool(self.parameters) and self.name is None and self.market_type is None
            and self.commodity_sector is None
            and all(getattr(self, name) is None for name in _SECTIONS)
        )

    def get_required_fields(self) -> tuple[str, ...]:
        """Return required paths, including terms supplied by referenced sections."""
        required = ["specification_id", "version", "product_id", "commodity_id", "instrument_type"]
        if self._legacy():
            return (*required, "parameters")
        required.extend(("name", "market_type", "quotation", "quantity", "settlement", "lifecycle"))
        if self.instrument_type in (InstrumentType.OPTION, InstrumentType.SPREAD):
            required.append("underlying")
        if isinstance(self.settlement, SettlementSpecification) and self.settlement.requires_delivery:
            required.append("delivery")
        if isinstance(self.settlement, Mapping):
            kind = self.settlement.get("settlement_type", self.settlement.get("type"))
            if kind is not None and SettlementType(kind) == SettlementType.PHYSICAL:
                required.append("delivery")
        if self.commodity_sector == CommoditySector.WEATHER:
            required.extend(("underlying.observation_index", "lifecycle.observation_period"))
        return tuple(required)

    @property
    def effective_from(self) -> date | None:
        return self.effective_period.start

    @property
    def effective_to(self) -> date | None:
        return self.effective_period.end

    def validate(self, context: SpecificationContext | None = None) -> None:
        """Validate locally available terms. Referenced contents require resolution."""
        missing = []
        for path in self.get_required_fields():
            name, _, key = path.partition(".")
            value = getattr(self, name)
            if key and isinstance(value, Mapping):
                value = value.get(key)
            elif key and isinstance(value, (LifecycleSpecification, UnderlyingSpecification, UnderlyingSchedule)):
                value = getattr(value, key)
            if not value or (isinstance(value, str) and not value.strip()):
                missing.append(path)
        if missing:
            raise ValueError(f"Missing required fields: {', '.join(missing)}")
        if isinstance(self.settlement, SettlementSpecification) and isinstance(self.delivery, DeliverySpecification):
            policy = self.settlement.election_policy
            for route in policy.options if policy else (self.settlement,):
                mechanism = route.delivery_mechanism
                if (isinstance(mechanism, PhysicalDeliveryMechanism)
                        and mechanism != self.delivery.mechanism.mechanism):
                    raise ValueError("Settlement and delivery mechanisms conflict")
        if isinstance(self.underlying, (UnderlyingSpecification, UnderlyingSchedule)):
            entries = self.underlying.entries if isinstance(self.underlying, UnderlyingSchedule) else (self.underlying,)
            for entry in entries:
                validate_underlying(entry, expected=getattr(self.quotation, "price_unit", None))
        for dependency in self.get_dependencies():
            if dependency.specification_id == self.specification_id and dependency.version in (
                None, self.version
            ):
                raise ValueError("A specification cannot reference itself")

    def is_effective(self, effective_date: date | None = None, *, as_of: datetime | None = None) -> bool:
        """Check business validity independently of publication and trading status."""
        if as_of is not None:
            cutoff = UTCTimestamp(as_of).value
            if self.published_at is not None and self.published_at > cutoff:
                return False
        if effective_date is None:
            return self.effective_period == EffectivePeriod()
        return self.effective_period.contains(effective_date)

    def is_applicable(self, context: SpecificationContext) -> bool:
        if not isinstance(context, SpecificationContext):
            raise TypeError("Expected SpecificationContext")
        for name in ("commodity_id", "product_id", "venue_id", "instrument_type", "market_type"):
            requested, defined = getattr(context, name), getattr(self, name)
            if requested is not None and defined is not None and requested != defined:
                return False
        if isinstance(self.underlying, (UnderlyingSchedule, UnderlyingSpecification)):
            try:
                self.underlying.at(context.effective_date, as_of=context.as_of)
            except LookupError:
                return False
        if isinstance(self.quality, QualitySpecification):
            grade = self.quality.grade
            if context.grade_id is not None and context.grade_id != grade.reference.qualified_id:
                return False
            if grade.effective_period != EffectivePeriod() and (
                context.effective_date is None or not grade.effective_period.contains(context.effective_date)
            ):
                return False
        return self.is_effective(context.effective_date, as_of=context.as_of)

    applies_to = is_applicable

    def is_tradeable(self, context: SpecificationContext = SpecificationContext(), *,
                     closing_only: bool = False) -> bool:
        """Product eligibility only. Session availability is determined by Calendar."""
        return (
            self.status == SpecificationStatus.ACTIVE and not self._legacy()
            and (not isinstance(self.trading, TradingSpecification)
                 or self.trading.is_tradeable(closing_only=closing_only))
            and self.is_applicable(context)
        )

    def get_price_increment(self, price=None, *, context=None):
        """Use this product's quotation grid for trading."""
        if not isinstance(self.trading, TradingSpecification):
            raise ValueError("Expected resolved trading terms")
        return self.trading.get_price_increment(self.quotation, price, context=context)

    def _collect(self, explicit, kind):
        result = dict.fromkeys(explicit)
        for name in (*_SECTIONS, "parameters"):
            for ref in _references(getattr(self, name), kind):
                result[ref] = None
        return tuple(result)

    def get_dependencies(self, *, effective_date=None, as_of=None) -> tuple[SpecificationReference, ...]:
        refs = self._collect(self.references, SpecificationReference)
        source = self.underlying
        if isinstance(source, (UnderlyingSpecification, UnderlyingSchedule)):
            if effective_date is not None:
                source = source.at(effective_date, as_of=as_of)
            return tuple(dict.fromkeys((*refs, *source.dependencies())))
        return refs

    def validate_dependencies(self, registry, *, effective_date=None, as_of=None):
        return validate_dependencies(self, registry, effective_date=effective_date, as_of=as_of)

    def get_convention_references(self) -> tuple[ConventionReference, ...]:
        return self._collect(self.conventions.values(), ConventionReference)

    def with_override(self, override: SpecificationOverride) -> Self:
        """Create a detached contract copy. The registered version stays unchanged."""
        if not isinstance(override, SpecificationOverride):
            raise TypeError("Expected a SpecificationOverride")
        if override.target not in (self.reference, SpecificationReference(self.specification_id)):
            raise ValueError("Override targets another specification or version")
        changes = dict(override.changes)
        sections = {name: changes.pop(name) for name in _SECTIONS
                    if name in changes and getattr(self, name) is not None}
        if changes.keys() - self.parameters.keys():
            raise ValueError("Unknown override parameter")
        return replace(self, parameters={**self.parameters, **changes}, **sections)

    def with_version(self, version: SpecificationVersion | str, **changes) -> Self:
        """Create a validated revision while preserving product identity."""
        if {"specification_id", "product_id", "commodity_id"} & changes.keys():
            raise ValueError("A revision cannot change product identity")
        return replace(self, version=version, **changes)

    def to_dict(self) -> dict[str, object]:
        """Return a detached JSON-compatible representation."""
        from .serialisation import encode

        return {item.name: encode(getattr(self, item.name), top_level=True) for item in fields(self)}

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Self:
        from .serialisation import decode

        if not isinstance(data, Mapping):
            raise TypeError("Expected a specification mapping")
        return cls(**{key: decode(value) for key, value in data.items()})

    def fingerprint(self) -> str:
        """Hash the complete definition, including version and provenance."""
        from ...core.conventions.serialisation import fingerprint

        return fingerprint(self.to_dict())

    def equivalent_to(self, other: object) -> bool:
        """Compare product terms independently of revision labels and documentation."""
        if not isinstance(other, ProductSpecification):
            return False
        ignored = {"specification_id", "version", "name", "metadata", "published_at"}
        return all(getattr(self, f.name) == getattr(other, f.name)
                   for f in fields(self) if f.name not in ignored)

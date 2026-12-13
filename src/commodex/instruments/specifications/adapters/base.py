"""Provider protocols, capability interfaces, and base adapter for external specifications (Section 20)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Protocol, TypeAlias, runtime_checkable

from ....core.conventions.enums import SourceType
from ....core.conventions.types import ConventionReference, ConventionSource, EffectivePeriod
from .._common import SpecificationMetadata, SpecificationReference
from ..base import ProductSpecification
from ..enums import CommoditySector, InstrumentType, MarketType, SpecificationStatus
from ..exceptions import SpecificationNotFoundError, SpecificationProviderError
from ..identifiers import _text
from ..protocols import ProviderCapability
from ..serialisation import deserialise_specification
from ..types import SpecificationContext

__all__ = [
    "AdapterError",
    "BaseSpecificationAdapter",
    "DeliveryLocationProvider",
    "GradeCatalogProvider",
    "InstrumentCatalogProvider",
    "InstrumentSpecification",
    "ProductCatalogProvider",
    "ProviderCategory",
    "RegulatoryMetadataProvider",
    "SpecificationNotFoundError",
    "SpecificationProvider",
    "parse_specification_record",
]

InstrumentSpecification: TypeAlias = ProductSpecification


class AdapterError(SpecificationProviderError, ValueError):
    """Raised when an external specification adapter cannot parse or load records."""


class ProviderCategory(StrEnum):
    """External specification data source categories (Section 20.3)."""

    EXCHANGE = "exchange"
    CLEARING_HOUSE = "clearing_house"
    PRA = "pra"
    MARKET_DATA_VENDOR = "market_data_vendor"
    INTERNAL_TRADING_SYSTEM = "internal_trading_system"
    PHYSICAL_TRADING_DESK = "physical_trading_desk"
    WAREHOUSE_OPERATOR = "warehouse_operator"
    REGULATORY_PROVIDER = "regulatory_provider"
    USER_CONFIGURATION = "user_configuration"


@runtime_checkable
class ProductCatalogProvider(Protocol):
    """Capability protocol for providers supplying product-level specifications."""

    @property
    def provider_id(self) -> str: ...

    def get_product(
        self,
        product_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> ProductSpecification: ...

    def list_products(
        self,
        *,
        commodity_id: str | None = None,
        venue_id: str | None = None,
    ) -> tuple[str, ...]: ...


@runtime_checkable
class InstrumentCatalogProvider(Protocol):
    """Capability protocol for providers supplying individual instrument specifications."""

    @property
    def provider_id(self) -> str: ...

    def get_instrument(
        self,
        instrument_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> InstrumentSpecification: ...

    def list_specifications(self) -> Iterable[ProductSpecification]: ...


@runtime_checkable
class DeliveryLocationProvider(Protocol):
    """Capability protocol for warehouse operators or desks supplying delivery locations."""

    @property
    def provider_id(self) -> str: ...

    def list_locations(self, *, commodity_id: str | None = None) -> tuple[str, ...]: ...


@runtime_checkable
class GradeCatalogProvider(Protocol):
    """Capability protocol for providers supplying deliverable grade catalogues."""

    @property
    def provider_id(self) -> str: ...

    def list_grades(self, *, commodity_id: str | None = None) -> tuple[str, ...]: ...


@runtime_checkable
class RegulatoryMetadataProvider(Protocol):
    """Capability protocol for providers supplying external regulatory classification metadata."""

    @property
    def provider_id(self) -> str: ...

    def get_regulatory_metadata(self, product_id: str) -> Mapping[str, object]: ...


@runtime_checkable
class SpecificationProvider(Protocol):
    """Unified external specification provider protocol (Section 20.2)."""

    @property
    def provider_id(self) -> str: ...

    def get_product(
        self,
        product_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> ProductSpecification: ...

    def get_instrument(
        self,
        instrument_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> InstrumentSpecification: ...

    def list_products(
        self,
        *,
        commodity_id: str | None = None,
        venue_id: str | None = None,
    ) -> tuple[str, ...]: ...


def _parse_optional_date(val: Any, name: str) -> date | None:
    if val is None or val == "":
        return None
    if type(val) is date:
        return val
    if isinstance(val, str):
        try:
            return date.fromisoformat(val.strip())
        except ValueError as exc:
            raise AdapterError(f"Invalid ISO date for {name}: {val!r}") from exc
    raise AdapterError(f"Expected date or ISO string for {name}, got {type(val).__name__}")


def _parse_optional_datetime(val: Any, name: str) -> datetime | None:
    if val is None or val == "":
        return None
    if type(val) is datetime:
        return val
    if isinstance(val, str):
        raw = val.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            return datetime.fromisoformat(raw)
        except ValueError as exc:
            raise AdapterError(f"Invalid ISO datetime for {name}: {val!r}") from exc
    raise AdapterError(f"Expected datetime or ISO string for {name}, got {type(val).__name__}")


def _normalise_section_decimals(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(k): _normalise_section_decimals(v) for k, v in value.items()}
    if isinstance(value, list):
        return tuple(_normalise_section_decimals(v) for v in value)
    return value


def parse_specification_record(
    record: ProductSpecification | Mapping[str, Any],
    *,
    provider_id: str = "external",
    default_source_type: SourceType = SourceType.EXTERNAL_PROVIDER,
) -> ProductSpecification:
    """Parse either a versioned serialisation envelope or a user-supplied JSON/dict specification."""
    if isinstance(record, ProductSpecification):
        return record
    if not isinstance(record, Mapping):
        raise AdapterError(f"Expected ProductSpecification or Mapping, got {type(record).__name__}")

    # Full serialisation envelope
    if "specification" in record and "schema_version" in record:
        try:
            return deserialise_specification(record)
        except Exception as exc:
            raise AdapterError(f"Failed to deserialise specification envelope: {exc}") from exc

    # Direct user-supplied specification document (Section 21.1 format)
    try:
        spec_id = record["specification_id"]
        version = record.get("version", "1.0.0")
        product_id = record.get("product_id", spec_id)
        commodity_id = record["commodity_id"]
        instrument_type = InstrumentType(record["instrument_type"])
    except KeyError as exc:
        raise AdapterError(f"Missing required specification field: {exc}") from exc
    except ValueError as exc:
        raise AdapterError(f"Invalid specification classification: {exc}") from exc

    raw_meta = record.get("metadata")
    params: dict[str, Any] = dict(_normalise_section_decimals(record.get("parameters") or {}))
    sources: list[ConventionSource] = []
    description = ""
    if isinstance(raw_meta, SpecificationMetadata):
        metadata = raw_meta
    else:
        if isinstance(raw_meta, Mapping):
            description = str(raw_meta.get("description", ""))
            for tag_key in ("source_type", "verification_status"):
                if tag_key in raw_meta:
                    params.setdefault(tag_key, str(raw_meta[tag_key]))
            raw_sources = raw_meta.get("sources")
            if isinstance(raw_sources, (list, tuple)):
                for s in raw_sources:
                    if isinstance(s, Mapping) and s.get("provider"):
                        sources.append(
                            ConventionSource(
                                provider=str(s["provider"]),
                                source_id=str(s["source_id"]) if s.get("source_id") else None,
                                url=str(s["url"]) if s.get("url") else None,
                            )
                        )
        if not sources:
            sources.append(ConventionSource(provider=provider_id, source_id=str(default_source_type.value)))
        metadata = SpecificationMetadata(description=description, sources=tuple(sources))

    ef = _parse_optional_date(record.get("effective_from"), "effective_from")
    et = _parse_optional_date(record.get("effective_to"), "effective_to")
    eff_raw = record.get("effective_period")
    if isinstance(eff_raw, EffectivePeriod):
        eff_period = eff_raw
    elif isinstance(eff_raw, Mapping):
        eff_period = EffectivePeriod(
            start=_parse_optional_date(eff_raw.get("start"), "effective_period.start"),
            end=_parse_optional_date(eff_raw.get("end"), "effective_period.end"),
        )
    else:
        eff_period = EffectivePeriod(start=ef, end=et)

    conventions_map: dict[str, ConventionReference] = {}
    raw_convs = record.get("conventions")
    if isinstance(raw_convs, Mapping):
        for role, cref in raw_convs.items():
            if isinstance(cref, ConventionReference):
                conventions_map[str(role)] = cref
            elif isinstance(cref, str):
                conventions_map[str(role)] = ConventionReference(cref)
            elif isinstance(cref, Mapping):
                conventions_map[str(role)] = ConventionReference(
                    str(cref["convention_id"]),
                    str(cref["version"]) if cref.get("version") else None,
                )

    raw_refs = record.get("references") or ()
    spec_refs: list[SpecificationReference] = []
    for r in raw_refs:
        if isinstance(r, SpecificationReference):
            spec_refs.append(r)
        elif isinstance(r, str):
            spec_refs.append(SpecificationReference(r))
        elif isinstance(r, Mapping):
            spec_refs.append(
                SpecificationReference(
                    str(r["specification_id"]),
                    str(r["version"]) if r.get("version") else None,
                )
            )

    section_kwargs: dict[str, Any] = {}
    for sec in (
        "quotation",
        "quantity",
        "settlement",
        "lifecycle",
        "underlying",
        "delivery",
        "quality",
        "trading",
        "pricing",
        "currency",
        "contractual",
        "regulatory",
    ):
        if sec in record and record[sec] is not None:
            section_kwargs[sec] = _normalise_section_decimals(record[sec])

    try:
        return ProductSpecification(
            specification_id=str(spec_id),
            version=str(version),
            product_id=str(product_id),
            commodity_id=str(commodity_id),
            instrument_type=instrument_type,
            name=str(record["name"]) if record.get("name") is not None else None,
            market_type=MarketType(record["market_type"]) if record.get("market_type") is not None else None,
            commodity_sector=(
                CommoditySector(record["commodity_sector"])
                if record.get("commodity_sector") is not None
                else None
            ),
            status=(
                SpecificationStatus(record["status"])
                if record.get("status") is not None
                else SpecificationStatus.ACTIVE
            ),
            venue_id=str(record["venue_id"]) if record.get("venue_id") is not None else None,
            parameters=params,
            conventions=conventions_map,
            references=tuple(spec_refs),
            effective_period=eff_period,
            published_at=_parse_optional_datetime(record.get("published_at"), "published_at"),
            metadata=metadata,
            **section_kwargs,
        )
    except Exception as exc:
        raise AdapterError(f"Invalid specification record {spec_id!r}: {exc}") from exc


class BaseSpecificationAdapter(ABC):
    """Base implementation satisfying both :class:`SpecificationProvider` and registry protocol."""

    def __init__(
        self,
        provider_id: str,
        *,
        category: ProviderCategory | str = ProviderCategory.USER_CONFIGURATION,
        provider_version: str | None = "1.0.0",
    ) -> None:
        self._provider_id = _text(provider_id, "provider_id")
        self._category = ProviderCategory(category)
        self._provider_version = provider_version

    @property
    def provider_id(self) -> str:
        return self._provider_id

    @property
    def provider_version(self) -> str | None:
        return self._provider_version

    @property
    def category(self) -> ProviderCategory:
        return self._category

    def get_capabilities(self) -> frozenset[ProviderCapability]:
        return frozenset({ProviderCapability.PRODUCTS, ProviderCapability.INSTRUMENTS})

    def contains_product(
        self,
        product_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> bool:
        try:
            self.get_product(product_id, context=context)
            return True
        except SpecificationNotFoundError:
            return False

    @abstractmethod
    def list_specifications(self) -> tuple[ProductSpecification, ...]:
        """Return all specifications supplied by this provider in deterministic order."""

    def get_product(
        self,
        product_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> ProductSpecification:
        pid = _text(product_id, "product_id")
        ctx = context or SpecificationContext()
        matches = [
            s
            for s in self.list_specifications()
            if str(s.product_id) == pid and (context is None or s.applies_to(ctx))
        ]
        if not matches:
            raise SpecificationNotFoundError(f"Product {pid!r} not found in provider {self.provider_id!r}")
        if len(matches) > 1:
            raise AdapterError(f"Ambiguous product {pid!r} in provider {self.provider_id!r}")
        return matches[0]

    def get_instrument(
        self,
        instrument_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> InstrumentSpecification:
        iid = _text(instrument_id, "instrument_id")
        ctx = context or SpecificationContext()
        matches = [
            s
            for s in self.list_specifications()
            if (str(s.specification_id) == iid or str(s.parameters.get("instrument_id", "")) == iid)
            and (context is None or s.applies_to(ctx))
        ]
        if not matches:
            raise SpecificationNotFoundError(f"Instrument {iid!r} not found in provider {self.provider_id!r}")
        if len(matches) > 1:
            raise AdapterError(f"Ambiguous instrument {iid!r} in provider {self.provider_id!r}")
        return matches[0]

    def list_products(
        self,
        *,
        commodity_id: str | None = None,
        venue_id: str | None = None,
    ) -> tuple[str, ...]:
        out: set[str] = set()
        for s in self.list_specifications():
            if commodity_id is not None and str(s.commodity_id) != commodity_id:
                continue
            if venue_id is not None and (s.venue_id is None or str(s.venue_id) != venue_id):
                continue
            out.add(str(s.product_id))
        return tuple(sorted(out))

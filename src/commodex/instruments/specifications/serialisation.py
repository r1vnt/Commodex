"""Lossless specification serialisation layered on Core's canonical codecs.

Supports dictionary, JSON, and canonical UTF-8 byte representations with exact
Decimal preservation, nested immutable specification records, typed references,
deterministic SHA-256 fingerprints, schema migration, safe allowlisted decoding,
and atomic bulk imports.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import fields
from enum import StrEnum
import hashlib
import json
from typing import Any

from ...core.conventions import serialisation as core
from ...core.calendar.prompts.enums import TenorClassification
from ...core.calendar.rolling.enums import ContractSelectionType
from . import (
    contractual,
    currency,
    delivery,
    enums,
    lifecycle,
    pricing,
    quality,
    quantity,
    quotation,
    regulatory,
    settlement,
    trading,
    underlying,
)
from ._common import SpecificationMetadata, SpecificationReference

__all__ = [
    "MAX_PAYLOAD_BYTES",
    "SCHEMA_VERSION",
    "SUPPORTED_SCHEMA_VERSIONS",
    "canonicalise",
    "decode",
    "deserialise_specification",
    "encode",
    "export_specifications",
    "fingerprint",
    "from_bytes",
    "from_dict",
    "from_json",
    "import_specifications",
    "migrate_payload",
    "register_migration",
    "serialise_specification",
    "to_bytes",
    "to_dict",
    "to_json",
]

SCHEMA_VERSION: str = "1.0.0"
SUPPORTED_SCHEMA_VERSIONS: frozenset[str] = frozenset({"1.0.0"})
MAX_PAYLOAD_BYTES: int = 10 * 1024 * 1024

_MIGRATIONS: dict[tuple[str, str], Callable[[dict[str, Any]], dict[str, Any]]] = {}

_RECORDS: dict[str, type[Any]] = {
    cls.__name__: cls
    for cls in (
        SpecificationMetadata,
        SpecificationReference,
        quotation.QuotationSpecification,
        quotation.TickSizeSpecification,
        quotation.TickBand,
        quotation.TickTable,
        quotation.PriceLimit,
        quotation.PriceLimitAmendment,
        quotation.PriceBoundsSpecification,
        quotation.QuotationBasisSpecification,
        quotation.PriceUnit,
        quantity.QuantitySpecification,
        quantity.LotSizeSpecification,
        quantity.BasketComponent,
        quantity.QuantityProfile,
        quantity.ContractSizeSpecification,
        quantity.TradeSizeSpecification,
        quantity.ContractMultiplierSpecification,
        quantity.QuantityToleranceSpecification,
        quantity.VariableQuantity,
        quantity.DeliveryQuantityLimits,
        delivery.DeliverySpecification,
        delivery.EligibleLocations,
        delivery.LocationEligibility,
        delivery.LocationDifferential,
        delivery.DeliveryWindowReference,
        delivery.DeliveryPeriod,
        delivery.TimeInterval,
        delivery.DateRange,
        quality.QualitySpecification,
        quality.CommodityGrade,
        quality.QualityAttributeSpec,
        quality.QualityLimits,
        quality.QualityConstraint,
        quality.QualityDifferential,
        quality.GradeReference,
        quality.GradeEquivalence,
        settlement.SettlementSpecification,
        settlement.SettlementReferenceSpecification,
        settlement.SettlementElectionPolicy,
        settlement.SettlementOption,
        lifecycle.LifecycleSpecification,
        lifecycle.LifecycleRule,
        lifecycle.ListingSpecification,
        lifecycle.ContractCycleReference,
        lifecycle.PromptSpecification,
        lifecycle.IntradayTenor,
        trading.TradingSpecification,
        trading.TradingVenue,
        trading.TradingSessionReference,
        trading.OrderPermission,
        trading.BlockTradeSpecification,
        trading.PositionLimitReference,
        trading.ClearingSpecification,
        underlying.UnderlyingSpecification,
        underlying.UnderlyingSchedule,
        underlying.BasketLeg,
        underlying.BasketUnderlying,
        underlying.SpreadUnderlying,
        underlying.CommodityUnderlying,
        underlying.FuturesUnderlying,
        underlying.BenchmarkUnderlying,
        underlying.IndexUnderlying,
        underlying.WeatherUnderlying,
        underlying.EntitlementUnderlying,
        underlying.ExternalUnderlying,
        underlying.ContractSelectionSpec,
        underlying.PublishedReference,
        # Pricing specifications
        pricing.PricingSpecification,
        pricing.PricingPeriodSpecification,
        pricing.FixedPriceSpecification,
        pricing.FloatingPriceSpecification,
        pricing.AveragePriceSpecification,
        pricing.DifferentialComponentSpecification,
        pricing.DifferentialPriceSpecification,
        pricing.FormulaInputSpecification,
        pricing.FormulaPriceSpecification,
        pricing.CustomPriceSpecification,
        pricing.IndexLinkedPriceSpecification,
        pricing.EscalationSpecification,
        pricing.EscalationStep,
        pricing.PriceCapSpecification,
        pricing.PriceFloorSpecification,
        pricing.PriceCollarSpecification,
        pricing.PriceOptionalitySpecification,
        pricing.QuantityTierTerm,
        pricing.TieredPriceSpecification,
        pricing.ProvisionalPriceSpecification,
        pricing.FallbackStepSpecification,
        pricing.PricingFallbackSpecification,
        # Currency specifications
        currency.CurrencySpecification,
        currency.CurrencyRoleAssignment,
        currency.QuotationCurrencySpecification,
        currency.SettlementCurrencySpecification,
        currency.ClearingCurrencySpecification,
        currency.PaymentCurrencySpecification,
        currency.FxReferenceSpecification,
        currency.QuantoSpecification,
        # Contractual specifications
        contractual.ContractualSpecification,
        contractual.ContractualDeliveryTerms,
        contractual.ContractualPaymentTerms,
        contractual.CarryForwardRightsSpecification,
        contractual.QuantityOptionalitySpecification,
        contractual.QualitySubstitutionOption,
        contractual.QualityOptionalitySpecification,
        contractual.DeliveryLocationOption,
        contractual.LocationOptionalitySpecification,
        contractual.TakeOrPaySpecification,
        contractual.MakeUpRightsSpecification,
        contractual.SwingRightsSpecification,
        contractual.StorageRightsSpecification,
        contractual.CapacityRightsSpecification,
        contractual.TerminationSpecification,
        contractual.DisruptionPolicySpecification,
        contractual.DocumentaryRequirementsSpecification,
        # Regulatory specifications
        regulatory.RegulatorySpecification,
        regulatory.JurisdictionReference,
        regulatory.ExemptionReference,
        regulatory.RegulatoryClassification,
        regulatory.ReportingEligibilitySpecification,
        regulatory.ClearingEligibilitySpecification,
        regulatory.TradingRestrictionReference,
        regulatory.TradingEligibilitySpecification,
        regulatory.RegulatoryPositionLimitSpecification,
        regulatory.EnvironmentalSchemeSpecification,
    )
}

_ENUMS: dict[str, type[StrEnum]] = {name: getattr(enums, name) for name in enums.__all__}
_ENUMS.update(
    {
        kind.__name__: kind
        for kind in (
            quotation.TickPurpose,
            quotation.QuotationBasis,
            quotation.DifferentialRelationship,
            quantity.LotSizeModel,
            quantity.QuantityProfileType,
            quantity.MultiplierType,
            quantity.TradeSizeBasis,
            quantity.ToleranceScope,
            delivery.DeliveryPointType,
            delivery.LocationAdjustmentType,
            quality.QualityAttributeType,
            quality.GradeEquivalenceType,
            lifecycle.LifecycleEvent,
            lifecycle.AmendmentPolicy,
            TenorClassification,
            trading.ClearingEligibility,
            trading.PositionRuleType,
            trading.OrderType,
            trading.TimeInForce,
            trading.TradingStatus,
            underlying.ReferenceSelection,
            ContractSelectionType,
            # Pricing enums
            pricing.PricingSpecificationScope,
            pricing.PricingPeriodAnchor,
            pricing.ObservationSelection,
            pricing.WeightBasis,
            pricing.DisruptionTrigger,
            pricing.PricingMethod,
            pricing.AveragingMethod,
            pricing.GeometricDomainPolicy,
            pricing.DifferentialCategory,
            pricing.DifferentialMode,
            pricing.EscalationMechanism,
            pricing.PriceLimitKind,
            pricing.PricingFallbackAction,
            pricing.TierPricingMode,
            pricing.WindowBoundStyle,
            pricing.WindowOffsetUnit,
            # Currency enums
            currency.CurrencyRole,
            currency.ConversionRegime,
            currency.FxQuotationConvention,
            currency.FxFixingTiming,
            currency.FxFallbackPolicy,
            # Contractual enums
            contractual.CarryForwardDirection,
            contractual.StorageFacilityType,
            contractual.CapacityType,
            contractual.CapacityFirmness,
            contractual.Incoterm2020,
            contractual.OptionHolder,
            contractual.SwingPeriodUnit,
            contractual.TakeOrPayShortfallTreatment,
            contractual.MakeUpPricingBasis,
            contractual.TerminationTriggerType,
            contractual.DocumentCategory,
            contractual.PaymentTermType,
            contractual.PaymentAnchorType,
            contractual.SettlementDisruptionType,
            contractual.DisruptionResponseAction,
            contractual.PhysicalDeliveryMechanism,
            contractual.TitleTransferTrigger,
            contractual.RiskTransferTrigger,
            # Regulatory enums
            regulatory.ReportingRequirementStatus,
            regulatory.ClearingRequirementStatus,
            regulatory.TradingRestrictionType,
        )
    }
)


def encode(value: Any, *, top_level: bool = False) -> Any:
    """Losslessly encode a specification value into JSON-compatible primitives using Core codecs."""
    if isinstance(value, StrEnum) and type(value) in _ENUMS.values():
        if top_level:
            return value.value
        name = next(name for name, cls in _ENUMS.items() if type(value) is cls)
        return {"__spec__": "enum", "name": name, "value": value.value}
    if type(value) in _RECORDS.values():
        return {
            "__spec__": type(value).__name__,
            "fields": {f.name: encode(getattr(value, f.name)) for f in fields(value)},
        }
    if isinstance(value, Mapping):
        result = {k: encode(v) for k, v in value.items()}
        if "__spec__" in result or "__type__" in result:
            return {"__spec__": "mapping", "fields": result}
        return result
    if isinstance(value, tuple):
        return [encode(v) for v in value]
    if isinstance(value, frozenset):
        return {"__spec__": "set", "items": sorted(map(encode, value), key=core.canonicalise)}
    if isinstance(value, bytes):
        return {"__spec__": "bytes", "hex": value.hex()}
    return core.to_dict(value)


def decode(value: Any) -> Any:
    """Safely reconstruct allowlisted specification records and Core scalar values."""
    if isinstance(value, list):
        return tuple(decode(v) for v in value)
    if not isinstance(value, Mapping):
        return value
    if "__spec__" in value:
        tag = value["__spec__"]
        if tag == "enum":
            enum_name = value["name"]
            if enum_name not in _ENUMS:
                raise ValueError(f"Unknown or disallowed specification enum {enum_name!r}")
            return _ENUMS[enum_name](value["value"])
        if tag == "set":
            return frozenset(decode(v) for v in value["items"])
        if tag == "bytes":
            return bytes.fromhex(value["hex"])
        if tag != "mapping" and tag not in _RECORDS:
            raise ValueError(f"Unknown or disallowed specification record {tag!r}")
        data = {k: decode(v) for k, v in value["fields"].items()}
        return data if tag == "mapping" else _RECORDS[tag](**data)
    if "__type__" in value:
        return core.from_dict(value)
    return {k: decode(v) for k, v in value.items()}


def register_migration(
    from_version: str,
    to_version: str,
    migrator: Callable[[dict[str, Any]], dict[str, Any]],
) -> None:
    """Register a schema migration step between specification envelope schema versions."""
    if not callable(migrator):
        raise TypeError("migrator must be callable")
    _MIGRATIONS[(from_version, to_version)] = migrator


def migrate_payload(
    payload: Mapping[str, Any],
    *,
    target_version: str = SCHEMA_VERSION,
) -> dict[str, Any]:
    """Migrate a serialised specification envelope to ``target_version``."""
    if not isinstance(payload, Mapping):
        raise TypeError("payload must be a Mapping")
    current = dict(payload)
    src_ver = str(current.get("schema_version", SCHEMA_VERSION))
    if src_ver == target_version:
        return current
    key = (src_ver, target_version)
    if key not in _MIGRATIONS:
        raise ValueError(f"No specification schema migration registered from {src_ver!r} to {target_version!r}")
    migrated = dict(_MIGRATIONS[key](current))
    migrated["schema_version"] = target_version
    return migrated


def _canonical_json_str(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sha256_payload(payload: Any) -> str:
    return "sha256:" + hashlib.sha256(_canonical_json_str(payload).encode("utf-8")).hexdigest()


def serialise_specification(
    spec: Any,
    *,
    schema_version: str = SCHEMA_VERSION,
) -> dict[str, Any]:
    """Wrap a :class:`ProductSpecification` in a versioned, portable serialisation envelope."""
    from .base import ProductSpecification

    if not isinstance(spec, ProductSpecification):
        raise TypeError("Expected a ProductSpecification")
    if schema_version not in SUPPORTED_SCHEMA_VERSIONS:
        raise ValueError(f"Unsupported specification schema_version {schema_version!r}")
    body = spec.to_dict()
    return {
        "schema_version": schema_version,
        "kind": "product_specification",
        "specification_id": str(spec.specification_id),
        "version": str(spec.version),
        "fingerprint": _sha256_payload(body),
        "specification": body,
    }


def deserialise_specification(
    payload: Mapping[str, Any],
    *,
    target_schema_version: str = SCHEMA_VERSION,
    verify_fingerprint: bool = True,
) -> Any:
    """Reconstruct a validated :class:`ProductSpecification` from a versioned envelope or raw dict."""
    from .base import ProductSpecification

    if not isinstance(payload, Mapping):
        raise TypeError("payload must be a Mapping")
    if "specification" in payload and "schema_version" in payload:
        migrated = migrate_payload(payload, target_version=target_schema_version)
        sv = str(migrated["schema_version"])
        if sv not in SUPPORTED_SCHEMA_VERSIONS:
            raise ValueError(f"Unsupported specification schema_version {sv!r}")
        body = migrated["specification"]
        if verify_fingerprint and "fingerprint" in migrated:
            expected = migrated["fingerprint"]
            actual = _sha256_payload(body)
            if actual != expected:
                raise ValueError(
                    f"Specification payload fingerprint mismatch: expected {expected!r}, got {actual!r}"
                )
        return ProductSpecification.from_dict(body)
    return ProductSpecification.from_dict(payload)


def to_dict(spec: Any, *, envelope: bool = True) -> dict[str, Any]:
    """Convert a :class:`ProductSpecification` into a portable dictionary."""
    if envelope:
        return serialise_specification(spec)
    return spec.to_dict()


def from_dict(data: Mapping[str, Any]) -> Any:
    """Reconstruct a :class:`ProductSpecification` from a dictionary or envelope."""
    return deserialise_specification(data)


def canonicalise(spec_or_payload: Any) -> str:
    """Produce a deterministic canonical JSON string suitable for hashing and comparison."""
    from .base import ProductSpecification

    if isinstance(spec_or_payload, ProductSpecification):
        return _canonical_json_str(serialise_specification(spec_or_payload))
    return _canonical_json_str(spec_or_payload)


def fingerprint(spec_or_payload: Any) -> str:
    """Compute a deterministic SHA-256 content fingerprint."""
    from .base import ProductSpecification

    if isinstance(spec_or_payload, ProductSpecification):
        return _sha256_payload(spec_or_payload.to_dict())
    return _sha256_payload(spec_or_payload)


def to_json(spec: Any, *, envelope: bool = True, canonical: bool = False) -> str:
    """Serialise a :class:`ProductSpecification` to JSON."""
    payload = to_dict(spec, envelope=envelope)
    if canonical:
        return _canonical_json_str(payload)
    return json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False)


def from_json(text: str) -> Any:
    """Safely deserialise a :class:`ProductSpecification` from JSON."""
    if not isinstance(text, str):
        raise TypeError("Expected JSON string")
    if len(text.encode("utf-8")) > MAX_PAYLOAD_BYTES:
        raise ValueError("Specification JSON payload exceeds maximum allowed byte size")
    parsed = json.loads(text)
    if not isinstance(parsed, Mapping):
        raise ValueError("Specification JSON payload must decode to an object")
    return deserialise_specification(parsed)


def to_bytes(spec: Any, *, envelope: bool = True) -> bytes:
    """Serialise a :class:`ProductSpecification` to canonical UTF-8 bytes."""
    return to_json(spec, envelope=envelope, canonical=True).encode("utf-8")


def from_bytes(raw: bytes) -> Any:
    """Safely deserialise a :class:`ProductSpecification` from canonical UTF-8 bytes."""
    if not isinstance(raw, (bytes, bytearray)):
        raise TypeError("Expected bytes payload")
    if len(raw) > MAX_PAYLOAD_BYTES:
        raise ValueError("Specification byte payload exceeds maximum allowed size")
    return from_json(bytes(raw).decode("utf-8"))


def export_specifications(specs: Iterable[Any]) -> dict[str, Any]:
    """Export a deterministic collection of specifications in a single versioned bundle."""
    ordered = sorted(specs, key=lambda s: (str(s.specification_id), str(s.version)))
    envelopes = [serialise_specification(s) for s in ordered]
    bundle = {
        "schema_version": SCHEMA_VERSION,
        "kind": "specification_bundle",
        "count": len(envelopes),
        "specifications": envelopes,
    }
    bundle["fingerprint"] = core.fingerprint(envelopes)
    return bundle


def import_specifications(
    bundle_or_items: Mapping[str, Any] | Iterable[Mapping[str, Any]],
    *,
    registry: Any | None = None,
) -> tuple[Any, ...]:
    """Atomically deserialise (and optionally register) a batch of specifications.

    All specifications are decoded and validated before any mutation occurs on ``registry``.
    """
    if isinstance(bundle_or_items, Mapping) and "specifications" in bundle_or_items:
        items = bundle_or_items["specifications"]
    else:
        items = list(bundle_or_items)
    if not isinstance(items, (list, tuple)):
        raise TypeError("Expected a sequence of specification payloads")
    specs = tuple(deserialise_specification(item) for item in items)
    if registry is not None:
        if hasattr(registry, "register_many"):
            registry.register_many(specs)
        else:
            for s in specs:
                registry.register(s)
    return specs

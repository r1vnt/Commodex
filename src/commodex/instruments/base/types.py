"""Shared immutable data structures for all Commodex instrument families (Section 3).

Reuses canonical identity, reference, calendar, convention, and unit-aware
quantity types from Core, Specifications, and Lifecycle wherever semantics are
identical, and enforces strict type representations:
- Contractual monetary amounts: ``Decimal`` (exact, finite; floats rejected)
- Contractual physical quantities: Core Units ``PhysicalQuantity`` / ``Quantity``
- Exact ratios & weights: ``Decimal`` or ``Fraction``
- Civil dates: exact ``date`` (not ``datetime``)
- Intraday timestamps: timezone-aware ``datetime`` / ``UTCTimestamp``
- Immutable collections: ``tuple``, ``frozenset``, ``MappingProxyType``
- Documented numerical simulation inputs: finite ``float`` via ``SimulationInput``
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field, fields as dataclass_fields, is_dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from fractions import Fraction
import math
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Self

if TYPE_CHECKING:
    from .quantity import FixedQuantity

from ...core.calendar.lifecycle.types import content_hash
from ...core.calendar.provenance import freeze_audit_value
from ...core.calendar.types import DateRange, UTCTimestamp
from ...core.conventions.types import ConventionId, ConventionReference, ConventionVersion
from ...core.units.registry import Quantity, parse_unit, quantity_from_dict, quantity_to_dict
from ...core.units.types import ExposureQuantity, PhysicalQuantity
from ..lifecycle.types import LifecycleId, LifecycleReference
from ..specifications.identifiers import (
    CommodityId,
    ContractId,
    InstrumentId,
    ProductId,
    SpecificationId,
    SpecificationVersion,
    _text,
)
from ..specifications.types import SpecificationReference
from .context import (
    InstrumentConstructionContext,
    InstrumentContext,
    InstrumentExposureContext,
    InstrumentHistoricalContext,
    InstrumentObservationContext,
    InstrumentQuantityContext,
    InstrumentResolutionContext,
    InstrumentScenarioContext,
    InstrumentValidationContext,
    InstrumentVersion,
    SimulationInput,
)
from .enums import InstrumentCapability, InstrumentType, UnderlyingType, ValidationLevel, ValidationSeverity, VerificationStatus
from .exceptions import (
    IncompatibleInstrumentError, IncompleteInstrumentError, InstrumentConstraintError,
    InstrumentNotionalError, InstrumentObservationError, InstrumentOptionalityError,
    InstrumentSerialisationError, InvalidInstrumentError, InvalidInstrumentLegError,
    InvalidInstrumentQuantityError,
)

__all__ = (
    # Constants
    "INSTRUMENT_SCHEMA_VERSION",
    "FORBIDDEN_INSTRUMENT_ATTRIBUTES",
    # 3.1 Identity and reference types
    "InstrumentId",
    "ProductId",
    "ContractId",
    "CommodityId",
    "SpecificationId",
    "SpecificationVersion",
    "LifecycleId",
    "ConventionId",
    "ConventionVersion",
    "InstrumentVersion",
    "LegId",
    "InstrumentIdentity",
    "InstrumentReference",
    "UnderlyingReference",
    "SpecificationReference",
    "LifecycleReference",
    "ConventionReference",
    "CalendarReference",
    "PartyReference",
    "ObservationReference",
    "PayoffReference",
    "CashFlowReference",
    # 3.2 Economic and contractual types
    "InstrumentCapability",
    "InstrumentCapabilities",
    "InstrumentQuantity",
    "QuantityDefinition",
    "InstrumentNotional",
    "InstrumentExposure",
    "SettlementDefinition",
    "InstrumentObligation",
    "InstrumentConstraint",
    "InstrumentOptionality",
    "InstrumentDependency",
    "ObservationRequirement",
    "PayoffRequirement",
    "CashflowRequirement",
    "InstrumentLeg",
    "InstrumentTerms",
    # 3.3 Infrastructure types
    "ValidationSeverity",
    "SimulationInput",
    "InstrumentContext",
    "InstrumentResolutionContext",
    "InstrumentConstructionContext",
    "InstrumentValidationContext",
    "InstrumentQuantityContext",
    "InstrumentExposureContext",
    "InstrumentObservationContext",
    "InstrumentHistoricalContext",
    "InstrumentScenarioContext",
    "InstrumentValidationIssue",
    "InstrumentValidationResult",
    "InstrumentMetadata",
    "InstrumentFingerprint",
    "InstrumentRevision",
    "InstrumentSnapshot",
    "InstrumentDependencyGraph",
    "InstrumentCompositionResult",
    "InstrumentNormalisationResult",
)

INSTRUMENT_SCHEMA_VERSION = "1.0.0"

# Dynamic market, valuation, risk, lifecycle, and account state that MUST NOT
# be stored on an immutable instrument definition.
FORBIDDEN_INSTRUMENT_ATTRIBUTES: frozenset[str] = frozenset(
    {
        "market_price",
        "current_market_price",
        "fair_value",
        "current_fair_value",
        "npv",
        "pv",
        "delta",
        "current_delta",
        "gamma",
        "vega",
        "theta",
        "rho",
        "greeks",
        "position_size",
        "position_quantity",
        "average_acquisition_price",
        "entry_price_basis",
        "unrealised_pnl",
        "unrealized_pnl",
        "realised_pnl",
        "realized_pnl",
        "actual_delivered_quantity",
        "delivered_quantity",
        "current_settlement_status",
        "settlement_status",
        "margin_requirement",
        "current_margin_requirement",
        "initial_margin",
        "variation_margin",
        "account_balance",
        "trading_account_balance",
    }
)


# ---------------------------------------------------------------------------
# Internal validation, coercion, freezing, and safe serialisation helpers
# ---------------------------------------------------------------------------


def _opt_text(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _check_finite_and_safe(value: Any, *, path: str = "value") -> None:
    """Reject non-finite numbers and forbidden runtime-state keys recursively."""
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"Non-finite floating-point value at {path!r} is not permitted")
        return
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"Non-finite Decimal value at {path!r} is not permitted")
        return
    if isinstance(value, Mapping):
        for k, v in value.items():
            key_str = str(k)
            if key_str.strip().lower() in FORBIDDEN_INSTRUMENT_ATTRIBUTES:
                raise ValueError(
                    f"Forbidden runtime/market/account attribute {key_str!r} cannot be stored in an instrument definition"
                )
            _check_finite_and_safe(v, path=f"{path}.{key_str}")
        return
    if isinstance(value, (tuple, list, set, frozenset)):
        for idx, item in enumerate(value):
            _check_finite_and_safe(item, path=f"{path}[{idx}]")


def _freeze_mapping(data: Mapping[str, Any] | None, name: str) -> Mapping[str, Any]:
    if data is None:
        return MappingProxyType({})
    if not isinstance(data, Mapping):
        raise TypeError(f"{name} must be a mapping")
    _check_finite_and_safe(data, path=name)
    frozen = freeze_audit_value(dict(data))
    if not isinstance(frozen, Mapping):
        raise TypeError(f"{name} could not be frozen as a mapping")
    return frozen


def _freeze_str_mapping(data: Mapping[str, str] | None, name: str) -> Mapping[str, str]:
    if data is None:
        return MappingProxyType({})
    if not isinstance(data, Mapping):
        raise TypeError(f"{name} must be a mapping of strings")
    cleaned: dict[str, str] = {}
    for k, v in sorted(data.items(), key=lambda kv: str(kv[0])):
        cleaned[_text(str(k), f"{name} key")] = _text(str(v), f"{name}[{k!r}]")
    return MappingProxyType(cleaned)


def _coerce_decimal(value: Decimal | int | str | None, name: str) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float)")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


def _coerce_ratio(value: Decimal | Fraction | int | str | None, name: str) -> Decimal | Fraction | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, Fraction, int, or exact string (not float)")
    if isinstance(value, Fraction):
        return value
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"{name} must be finite")
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str):
        text = value.strip()
        if "/" in text:
            return Fraction(text)
        dec = Decimal(text)
        if not dec.is_finite():
            raise ValueError(f"{name} must be finite")
        return dec
    raise TypeError(f"{name} must be Decimal or Fraction")


def _coerce_date(value: date | str | None, name: str) -> date | None:
    if value is None:
        return None
    if isinstance(value, str):
        return date.fromisoformat(value)
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact civil date (not datetime)")
    return value


def _coerce_utc(value: datetime | UTCTimestamp | str | None, name: str) -> UTCTimestamp | None:
    if value is None:
        return None
    if isinstance(value, UTCTimestamp):
        return value
    if isinstance(value, str):
        return UTCTimestamp(datetime.fromisoformat(value))
    if isinstance(value, datetime):
        return UTCTimestamp(value)
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp")


def _encode_value(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, str):
        # Calendar canonical hashing accepts plain strings for typed identifiers.
        return str(value)
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise InstrumentSerialisationError("Cannot serialise non-finite float")
        return value
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise InstrumentSerialisationError("Cannot serialise non-finite Decimal")
        return {"__type__": "decimal", "value": str(value)}
    if isinstance(value, Fraction):
        return {"__type__": "fraction", "numerator": value.numerator, "denominator": value.denominator}
    if isinstance(value, UTCTimestamp):
        return {"__type__": "utc_timestamp", "value": value.isoformat()}
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise InstrumentSerialisationError("Naive datetime is not permitted in instrument definitions")
        return {"__type__": "datetime", "value": value.isoformat()}
    if type(value) is date:
        return {"__type__": "date", "value": value.isoformat()}
    if isinstance(value, Mapping):
        return {str(k): _encode_value(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (tuple, list)):
        return [_encode_value(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted((_encode_value(v) for v in value), key=repr)
    if hasattr(value, "to_dict") and callable(value.to_dict):
        return value.to_dict()
    if is_dataclass(value) and not isinstance(value, type):
        return {
            "__dataclass__": type(value).__name__,
            **{f.name: _encode_value(getattr(value, f.name)) for f in dataclass_fields(value)},
        }
    raise TypeError(f"Unsupported value type for safe instrument serialisation: {type(value).__name__}")


def _decode_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise InstrumentSerialisationError("Cannot deserialise non-finite float")
        return value
    if isinstance(value, list):
        return tuple(_decode_value(v) for v in value)
    if isinstance(value, Mapping):
        tag = value.get("__type__")
        if tag == "decimal":
            dec = Decimal(str(value["value"]))
            if not dec.is_finite():
                raise InstrumentSerialisationError("Cannot deserialise non-finite Decimal")
            return dec
        if tag == "fraction":
            return Fraction(int(value["numerator"]), int(value["denominator"]))
        if tag == "date":
            return date.fromisoformat(str(value["value"]))
        if tag == "utc_timestamp":
            return UTCTimestamp(datetime.fromisoformat(str(value["value"])))
        if tag == "datetime":
            dt = datetime.fromisoformat(str(value["value"]))
            if dt.tzinfo is None:
                raise InstrumentSerialisationError("Naive datetime is not permitted")
            return dt
        return {str(k): _decode_value(v) for k, v in value.items()}
    return value


def _coerce_spec_ref(value: SpecificationReference | Mapping[str, Any]) -> SpecificationReference:
    if isinstance(value, SpecificationReference):
        return value
    if isinstance(value, Mapping):
        return SpecificationReference(
            specification_id=SpecificationId(str(value["specification_id"])),
            version=SpecificationVersion(str(value["version"])) if value.get("version") is not None else None,
        )
    raise TypeError("specification_reference must be a SpecificationReference")


def _encode_spec_ref(ref: SpecificationReference) -> dict[str, Any]:
    return {
        "specification_id": str(ref.specification_id),
        "version": str(ref.version) if ref.version is not None else None,
    }


def _coerce_conv_ref(value: ConventionReference | Mapping[str, Any]) -> ConventionReference:
    if isinstance(value, ConventionReference):
        return value
    if isinstance(value, Mapping):
        return ConventionReference(
            convention_id=ConventionId(str(value["convention_id"])),
            version=ConventionVersion(str(value["version"])) if value.get("version") is not None else None,
        )
    raise TypeError("convention_references must contain ConventionReference instances")


def _encode_conv_ref(ref: ConventionReference) -> dict[str, Any]:
    return {
        "convention_id": str(ref.convention_id),
        "version": str(ref.version) if ref.version is not None else None,
    }


def _coerce_lifecycle_ref(value: LifecycleReference | Mapping[str, Any] | None) -> LifecycleReference | None:
    if value is None:
        return None
    if isinstance(value, LifecycleReference):
        return value
    if isinstance(value, Mapping):
        return LifecycleReference(
            lifecycle_id=LifecycleId(str(value["lifecycle_id"])),
            version=str(value["version"]) if value.get("version") is not None else None,
            instrument_id=InstrumentId(str(value["instrument_id"])) if value.get("instrument_id") is not None else None,
            provider_id=str(value["provider_id"]) if value.get("provider_id") is not None else None,
            effective_date=_coerce_date(value.get("effective_date"), "effective_date"),
        )
    raise TypeError("lifecycle_reference must be a LifecycleReference or None")


def _encode_lifecycle_ref(ref: LifecycleReference | None) -> dict[str, Any] | None:
    if ref is None:
        return None
    return {
        "lifecycle_id": str(ref.lifecycle_id),
        "version": ref.version,
        "instrument_id": str(ref.instrument_id) if ref.instrument_id is not None else None,
        "provider_id": ref.provider_id,
        "effective_date": ref.effective_date.isoformat() if ref.effective_date is not None else None,
    }


def _try_build_physical_quantity(
    amount: Decimal,
    unit: str,
    *,
    commodity_id: CommodityId | None = None,
) -> PhysicalQuantity | None:
    """Wrap a contractual physical amount in Core Units' PhysicalQuantity when the unit is registered."""
    try:
        parse_unit(unit)
    except Exception:
        return None
    return PhysicalQuantity(
        amount,
        unit,
        commodity_id=str(commodity_id) if commodity_id is not None else None,
    )


def _try_build_exposure_quantity(
    amount: Decimal,
    unit: str,
    *,
    risk_factor: str | None = None,
) -> ExposureQuantity | None:
    """Wrap an exposure amount in Core Units' ExposureQuantity when the unit is registered."""
    try:
        parse_unit(unit)
    except Exception:
        return None
    return ExposureQuantity(amount, unit, risk_factor=risk_factor)


# ---------------------------------------------------------------------------
# 3.1. Identity and reference types
# ---------------------------------------------------------------------------


class LegId(str):
    """Canonical validated identifier for an individual instrument leg."""

    __slots__ = ()

    def __new__(cls, value: str) -> Self:
        return super().__new__(cls, _text(value, "LegId"))


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentIdentity:
    """Deterministic identity summary for an instrument definition."""

    instrument_id: InstrumentId
    instrument_type: InstrumentType
    version: InstrumentVersion
    specification_reference: SpecificationReference
    product_id: ProductId | None = None
    contract_id: ContractId | None = None
    external_identifiers: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        it = (
            self.instrument_type
            if isinstance(self.instrument_type, InstrumentType)
            else InstrumentType(str(self.instrument_type).strip().lower())
        )
        object.__setattr__(self, "instrument_type", it)
        object.__setattr__(self, "version", InstrumentVersion(self.version))
        object.__setattr__(self, "specification_reference", _coerce_spec_ref(self.specification_reference))
        if self.product_id is not None:
            object.__setattr__(self, "product_id", ProductId(self.product_id))
        if self.contract_id is not None:
            object.__setattr__(self, "contract_id", ContractId(self.contract_id))
        object.__setattr__(
            self,
            "external_identifiers",
            _freeze_str_mapping(self.external_identifiers, "external_identifiers"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "instrument_id": str(self.instrument_id),
            "instrument_type": self.instrument_type.value,
            "version": str(self.version),
            "specification_reference": _encode_spec_ref(self.specification_reference),
            "product_id": str(self.product_id) if self.product_id is not None else None,
            "contract_id": str(self.contract_id) if self.contract_id is not None else None,
            "external_identifiers": dict(self.external_identifiers),
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentReference:
    """Typed immutable reference to another instrument definition."""

    instrument_id: InstrumentId
    version: InstrumentVersion | None = None
    specification_reference: SpecificationReference | None = None
    role: str | None = None
    provider_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        if self.version is not None:
            object.__setattr__(self, "version", InstrumentVersion(self.version))
        if self.specification_reference is not None:
            object.__setattr__(self, "specification_reference", _coerce_spec_ref(self.specification_reference))
        object.__setattr__(self, "role", _opt_text(self.role, "role"))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "instrument_id": str(self.instrument_id),
            "version": str(self.version) if self.version is not None else None,
            "specification_reference": (
                _encode_spec_ref(self.specification_reference)
                if self.specification_reference is not None
                else None
            ),
            "role": self.role,
            "provider_id": self.provider_id,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        spec_raw = data.get("specification_reference")
        return cls(
            instrument_id=InstrumentId(str(data["instrument_id"])),
            version=InstrumentVersion(str(data["version"])) if data.get("version") is not None else None,
            specification_reference=_coerce_spec_ref(spec_raw) if spec_raw is not None else None,
            role=data.get("role"),
            provider_id=data.get("provider_id"),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class CalendarReference:
    """Immutable reference to a Core Calendar definition."""

    calendar_id: str
    version: str | None = None
    role: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "calendar_id", _text(self.calendar_id, "calendar_id"))
        object.__setattr__(self, "version", _opt_text(self.version, "version"))
        object.__setattr__(self, "role", _opt_text(self.role, "role"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "calendar_id": self.calendar_id,
            "version": self.version,
            "role": self.role,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            calendar_id=str(data["calendar_id"]),
            version=data.get("version"),
            role=data.get("role"),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class PartyReference:
    """Immutable reference to a contractual party or counterparty role."""

    party_id: str
    role: str = "counterparty"
    legal_entity_identifier: str | None = None
    account_id: str | None = None
    jurisdiction: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "party_id", _text(self.party_id, "party_id"))
        object.__setattr__(self, "role", _text(self.role, "role").lower())
        object.__setattr__(
            self,
            "legal_entity_identifier",
            _opt_text(self.legal_entity_identifier, "legal_entity_identifier"),
        )
        object.__setattr__(self, "account_id", _opt_text(self.account_id, "account_id"))
        object.__setattr__(self, "jurisdiction", _opt_text(self.jurisdiction, "jurisdiction"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "party_id": self.party_id,
            "role": self.role,
            "legal_entity_identifier": self.legal_entity_identifier,
            "account_id": self.account_id,
            "jurisdiction": self.jurisdiction,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            party_id=str(data["party_id"]),
            role=str(data.get("role") or "counterparty"),
            legal_entity_identifier=data.get("legal_entity_identifier"),
            account_id=data.get("account_id"),
            jurisdiction=data.get("jurisdiction"),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationReference:
    """Immutable identifier for an externally supplied market, benchmark, or physical observation."""

    observation_id: str
    observation_type: str = "benchmark_fixing"
    provider_id: str | None = None
    benchmark_id: str | None = None
    unit: str | None = None
    currency: str | None = None
    calendar_id: str | None = None
    version: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", _text(self.observation_id, "observation_id"))
        object.__setattr__(self, "observation_type", _text(self.observation_type, "observation_type").lower())
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "benchmark_id", _opt_text(self.benchmark_id, "benchmark_id"))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        cur = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", cur.upper() if cur is not None else None)
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(self, "version", _opt_text(self.version, "version"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "observation_id": self.observation_id,
            "observation_type": self.observation_type,
            "provider_id": self.provider_id,
            "benchmark_id": self.benchmark_id,
            "unit": self.unit,
            "currency": self.currency,
            "calendar_id": self.calendar_id,
            "version": self.version,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            observation_id=str(data["observation_id"]),
            observation_type=str(data.get("observation_type") or "benchmark_fixing"),
            provider_id=data.get("provider_id"),
            benchmark_id=data.get("benchmark_id"),
            unit=data.get("unit"),
            currency=data.get("currency"),
            calendar_id=data.get("calendar_id"),
            version=data.get("version"),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffReference:
    """Immutable reference to a registered contractual payoff definition."""

    payoff_id: str
    payoff_type: str
    version: str | None = None
    is_linear: bool = True
    formula_reference: str | None = None
    currency: str | None = None
    unit: str | None = None
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "payoff_id", _text(self.payoff_id, "payoff_id"))
        object.__setattr__(self, "payoff_type", _text(self.payoff_type, "payoff_type").lower())
        object.__setattr__(self, "version", _opt_text(self.version, "version"))
        if not isinstance(self.is_linear, bool):
            raise TypeError("is_linear must be a bool")
        object.__setattr__(self, "formula_reference", _opt_text(self.formula_reference, "formula_reference"))
        cur = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", cur.upper() if cur is not None else None)
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "payoff_id": self.payoff_id,
            "payoff_type": self.payoff_type,
            "version": self.version,
            "is_linear": self.is_linear,
            "formula_reference": self.formula_reference,
            "currency": self.currency,
            "unit": self.unit,
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            payoff_id=str(data["payoff_id"]),
            payoff_type=str(data["payoff_type"]),
            version=data.get("version"),
            is_linear=bool(data.get("is_linear", True)),
            formula_reference=data.get("formula_reference"),
            currency=data.get("currency"),
            unit=data.get("unit"),
            parameters=_decode_value(data.get("parameters") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class CashFlowReference:
    """Immutable reference to a contractual cash-flow definition."""

    cashflow_id: str
    currency: str
    direction: str | None = None
    payment_convention_id: str | None = None
    calendar_id: str | None = None
    is_contingent: bool = False
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "cashflow_id", _text(self.cashflow_id, "cashflow_id"))
        object.__setattr__(self, "currency", _text(self.currency, "currency").upper())
        object.__setattr__(self, "direction", _opt_text(self.direction, "direction"))
        object.__setattr__(
            self,
            "payment_convention_id",
            _opt_text(self.payment_convention_id, "payment_convention_id"),
        )
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        if not isinstance(self.is_contingent, bool):
            raise TypeError("is_contingent must be a bool")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

    def to_dict(self) -> dict[str, Any]:
        return {
            "cashflow_id": self.cashflow_id,
            "currency": self.currency,
            "direction": self.direction,
            "payment_convention_id": self.payment_convention_id,
            "calendar_id": self.calendar_id,
            "is_contingent": self.is_contingent,
            "description": self.description,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            cashflow_id=str(data["cashflow_id"]),
            currency=str(data["currency"]),
            direction=data.get("direction"),
            payment_convention_id=data.get("payment_convention_id"),
            calendar_id=data.get("calendar_id"),
            is_contingent=bool(data.get("is_contingent", False)),
            description=str(data.get("description") or ""),
        )


# Preserve backwards-compatible alias used in base.py
CashflowRequirement = CashFlowReference


@dataclass(frozen=True, slots=True, kw_only=True)
class UnderlyingReference:
    """Immutable reference to an instrument's underlying commodity, contract, or index."""

    reference_id: str
    underlying_type: UnderlyingType = UnderlyingType.COMMODITY
    commodity_id: CommodityId | None = None
    specification_reference: SpecificationReference | None = None
    instrument_id: InstrumentId | None = None
    benchmark_id: str | None = None
    unit: str | None = None
    currency: str | None = None
    version: str | None = None
    weight: Decimal | Fraction | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "reference_id", _text(self.reference_id, "reference_id"))
        ut = (
            self.underlying_type
            if isinstance(self.underlying_type, UnderlyingType)
            else UnderlyingType(str(self.underlying_type).strip().lower())
        )
        object.__setattr__(self, "underlying_type", ut)
        if self.commodity_id is not None:
            object.__setattr__(self, "commodity_id", CommodityId(self.commodity_id))
        if self.specification_reference is not None:
            object.__setattr__(self, "specification_reference", _coerce_spec_ref(self.specification_reference))
        if self.instrument_id is not None:
            object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "benchmark_id", _opt_text(self.benchmark_id, "benchmark_id"))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        cur = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", cur.upper() if cur is not None else None)
        object.__setattr__(self, "version", _opt_text(self.version, "version"))
        object.__setattr__(self, "weight", _coerce_ratio(self.weight, "weight"))
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata, "metadata"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "reference_id": self.reference_id,
            "underlying_type": self.underlying_type.value,
            "commodity_id": str(self.commodity_id) if self.commodity_id is not None else None,
            "specification_reference": (
                _encode_spec_ref(self.specification_reference)
                if self.specification_reference is not None
                else None
            ),
            "instrument_id": str(self.instrument_id) if self.instrument_id is not None else None,
            "benchmark_id": self.benchmark_id,
            "unit": self.unit,
            "currency": self.currency,
            "version": self.version,
            "weight": _encode_value(self.weight),
            "metadata": _encode_value(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        spec_raw = data.get("specification_reference")
        return cls(
            reference_id=str(data["reference_id"]),
            underlying_type=UnderlyingType(str(data.get("underlying_type", "commodity"))),
            commodity_id=CommodityId(str(data["commodity_id"])) if data.get("commodity_id") is not None else None,
            specification_reference=_coerce_spec_ref(spec_raw) if spec_raw is not None else None,
            instrument_id=InstrumentId(str(data["instrument_id"])) if data.get("instrument_id") is not None else None,
            benchmark_id=data.get("benchmark_id"),
            unit=data.get("unit"),
            currency=data.get("currency"),
            version=data.get("version"),
            weight=_decode_value(data.get("weight")),
            metadata=_decode_value(data.get("metadata") or {}),
        )


# ---------------------------------------------------------------------------
# 3.2. Economic and contractual types
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class InstrumentCapabilities:
    """Immutable, validated collection of supported instrument behaviours."""

    capabilities: frozenset[InstrumentCapability] = field(default_factory=frozenset)

    def __post_init__(self) -> None:
        caps = frozenset(
            c if isinstance(c, InstrumentCapability) else InstrumentCapability(str(c).strip().lower())
            for c in self.capabilities
        )
        object.__setattr__(self, "capabilities", caps)

    def has(self, capability: InstrumentCapability | str) -> bool:
        target = (
            capability
            if isinstance(capability, InstrumentCapability)
            else InstrumentCapability(str(capability).strip().lower())
        )
        return target in self.capabilities

    def supports_all(self, required: Iterable[InstrumentCapability | str]) -> bool:
        return all(self.has(c) for c in required)

    def supports_any(self, candidates: Iterable[InstrumentCapability | str]) -> bool:
        return any(self.has(c) for c in candidates)

    def union(self, other: InstrumentCapabilities | Iterable[InstrumentCapability | str]) -> InstrumentCapabilities:
        extra = other.capabilities if isinstance(other, InstrumentCapabilities) else other
        return InstrumentCapabilities(self.capabilities | frozenset(InstrumentCapabilities(frozenset(extra)).capabilities))

    def __contains__(self, item: object) -> bool:
        if isinstance(item, (InstrumentCapability, str)):
            try:
                return self.has(item)
            except ValueError:
                return False
        return False

    def __iter__(self) -> Iterator[InstrumentCapability]:
        return iter(sorted(self.capabilities, key=lambda c: c.value))

    def __len__(self) -> int:
        return len(self.capabilities)

    def to_dict(self) -> dict[str, Any]:
        return {"capabilities": sorted(c.value for c in self.capabilities)}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(frozenset(InstrumentCapability(str(c)) for c in (data.get("capabilities") or ())))


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentQuantity:
    """Unit-aware contractual quantity definition backed by Core Units ``PhysicalQuantity``."""

    quantity: Decimal | PhysicalQuantity | Quantity | None = None
    unit: str | None = None
    basis: str | None = None
    multiplier: Decimal | Fraction | None = None
    lot_size: Decimal | None = None
    commodity_id: CommodityId | None = None
    physical_quantity: PhysicalQuantity | None = None
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        comm = CommodityId(self.commodity_id) if self.commodity_id is not None else None
        object.__setattr__(self, "commodity_id", comm)

        resolved_phys: PhysicalQuantity | None = self.physical_quantity
        resolved_dec: Decimal | None = None
        resolved_unit: str | None = _opt_text(self.unit, "unit")

        if isinstance(self.quantity, PhysicalQuantity):
            resolved_phys = self.quantity
            resolved_dec = _coerce_decimal(self.quantity.magnitude, "quantity")
            if resolved_unit is None:
                resolved_unit = str(self.quantity.units)
            if comm is None and self.quantity.commodity_id is not None:
                object.__setattr__(self, "commodity_id", CommodityId(self.quantity.commodity_id))
        elif isinstance(self.quantity, Quantity):
            resolved_dec = _coerce_decimal(self.quantity.magnitude, "quantity")
            if resolved_unit is None:
                resolved_unit = str(self.quantity.units)
            resolved_phys = PhysicalQuantity(
                self.quantity,
                commodity_id=str(self.commodity_id) if self.commodity_id is not None else None,
            )
        else:
            resolved_dec = _coerce_decimal(self.quantity, "quantity")
            if resolved_dec is not None and resolved_dec < Decimal("0"):
                raise InvalidInstrumentQuantityError("quantity must be non-negative")

        if resolved_unit is None:
            if resolved_phys is not None:
                resolved_unit = str(resolved_phys.units)
            else:
                raise InvalidInstrumentQuantityError("unit is required on InstrumentQuantity")

        if resolved_phys is None and resolved_dec is not None:
            resolved_phys = _try_build_physical_quantity(
                resolved_dec,
                resolved_unit,
                commodity_id=self.commodity_id,
            )

        object.__setattr__(self, "quantity", resolved_dec)
        object.__setattr__(self, "unit", resolved_unit)
        object.__setattr__(self, "physical_quantity", resolved_phys)
        object.__setattr__(self, "basis", _opt_text(self.basis, "basis"))

        mult = _coerce_ratio(self.multiplier, "multiplier")
        if mult is not None and mult <= 0:
            raise InvalidInstrumentQuantityError("multiplier must be strictly positive")
        object.__setattr__(self, "multiplier", mult)

        lot = _coerce_decimal(self.lot_size, "lot_size")
        if lot is not None and lot <= Decimal("0"):
            raise InvalidInstrumentQuantityError("lot_size must be strictly positive")
        object.__setattr__(self, "lot_size", lot)
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    @property
    def is_unit_aware(self) -> bool:
        """Return True when backed by a Core Units ``PhysicalQuantity`` instance."""
        return self.physical_quantity is not None

    def to_dict(self) -> dict[str, Any]:
        data = {
            "quantity": _encode_value(self.quantity),
            "unit": self.unit,
            "basis": self.basis,
            "multiplier": _encode_value(self.multiplier),
            "lot_size": _encode_value(self.lot_size),
            "commodity_id": str(self.commodity_id) if self.commodity_id is not None else None,
            "parameters": _encode_value(self.parameters),
        }
        # Ordinary scalar/unit pairs already reconstruct a PhysicalQuantity.
        # Retain additional physical information when that pair is insufficient.
        physical = self.physical_quantity
        if physical is not None and (
            physical.location is not None or self.quantity is None or physical.commodity_id != self.commodity_id
        ):
            data["physical_quantity"] = {
                **quantity_to_dict(physical.quantity),
                "location": physical.location,
                "commodity_id": physical.commodity_id,
            }
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        amount = _decode_value(data.get("quantity"))
        physical = None
        raw = data.get("physical_quantity")
        if raw is not None:
            if not isinstance(raw, Mapping) or set(raw) != {"m", "u", "location", "commodity_id"}:
                raise InvalidInstrumentQuantityError("Invalid physical quantity representation")
            physical = PhysicalQuantity(
                quantity_from_dict(dict(raw)), location=raw.get("location"), commodity_id=raw.get("commodity_id"),
            )
            if physical.units != parse_unit(data["unit"]) or (
                amount is not None and physical.magnitude != _coerce_decimal(amount, "quantity")
            ):
                raise InvalidInstrumentQuantityError("Physical quantity conflicts with declared amount or unit")
            if physical.commodity_id and data.get("commodity_id") not in (None, physical.commodity_id):
                raise InvalidInstrumentQuantityError("Physical quantity conflicts with declared commodity")
        return cls(
            quantity=amount,
            physical_quantity=physical,
            unit=str(data["unit"]),
            basis=data.get("basis"),
            multiplier=_decode_value(data.get("multiplier")),
            lot_size=_decode_value(data.get("lot_size")),
            commodity_id=CommodityId(str(data["commodity_id"])) if data.get("commodity_id") is not None else None,
            parameters=_decode_value(data.get("parameters") or {}),
        )


# Alias preserving seamless compatibility with BaseInstrument / base.py
QuantityDefinition = InstrumentQuantity


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentNotional:
    """Exact Decimal monetary or physical reference notional representation (Sections 3.2 & 16)."""

    amount: Decimal | None = None
    currency: str
    notional_basis: str = "contractual"
    basis: str | None = None
    notional_type: str = "monetary"
    quantity: InstrumentQuantity | Any | None = None
    reference_price: Decimal | None = None
    reference_price_type: str | None = None
    price_unit: str | None = None
    quote_scale: Decimal | Fraction = Decimal("1")
    price_sign_mode: str = "absolute"
    is_signed: bool = False
    fx_rate: Decimal | Fraction | None = None
    effective_at: date | UTCTimestamp | None = None
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        nt_raw = self.notional_type.value if isinstance(self.notional_type, Enum) else str(self.notional_type)
        nt = _text(nt_raw, "notional_type").lower()
        object.__setattr__(self, "notional_type", nt)

        psm_raw = self.price_sign_mode.value if isinstance(self.price_sign_mode, Enum) else str(self.price_sign_mode)
        psm = _text(psm_raw, "price_sign_mode").lower()
        if psm not in {"absolute", "signed"}:
            raise InstrumentNotionalError("price_sign_mode must be 'absolute' or 'signed'")
        object.__setattr__(self, "price_sign_mode", psm)

        if not isinstance(self.is_signed, bool):
            raise TypeError("is_signed must be a bool")
        signed_allowed = self.is_signed or nt in {"signed", "net", "leg"} or psm == "signed"
        object.__setattr__(self, "is_signed", signed_allowed)

        amt = _coerce_decimal(self.amount, "amount")
        if amt is not None and amt < Decimal("0") and not signed_allowed:
            raise InstrumentNotionalError(
                "Unsigned notional amount must be non-negative; set is_signed=True, notional_type='signed', or price_sign_mode='signed'"
            )
        object.__setattr__(self, "amount", amt)
        object.__setattr__(self, "currency", _text(self.currency, "currency").upper())

        eff_basis = self.basis if self.basis is not None else self.notional_basis
        eff_basis_clean = _text(str(eff_basis), "basis").lower()
        object.__setattr__(self, "notional_basis", eff_basis_clean)
        object.__setattr__(self, "basis", eff_basis_clean)

        object.__setattr__(self, "reference_price", _coerce_decimal(self.reference_price, "reference_price"))
        if self.reference_price_type is not None:
            rpt_raw = (
                self.reference_price_type.value
                if isinstance(self.reference_price_type, Enum)
                else str(self.reference_price_type)
            )
            object.__setattr__(self, "reference_price_type", _text(rpt_raw, "reference_price_type").lower())
        object.__setattr__(self, "price_unit", _opt_text(self.price_unit, "price_unit"))
        qs = _coerce_ratio(self.quote_scale, "quote_scale")
        if qs is None or qs <= 0:
            raise InstrumentNotionalError("quote_scale must be strictly positive")
        object.__setattr__(self, "quote_scale", qs)
        fx = _coerce_ratio(self.fx_rate, "fx_rate")
        if fx is not None and fx <= 0:
            raise InstrumentNotionalError("fx_rate must be strictly positive")
        object.__setattr__(self, "fx_rate", fx)

        if self.effective_at is not None:
            if type(self.effective_at) is date:
                object.__setattr__(self, "effective_at", self.effective_at)
            elif isinstance(self.effective_at, (datetime, UTCTimestamp)):
                object.__setattr__(self, "effective_at", _coerce_utc(self.effective_at, "effective_at"))
            elif isinstance(self.effective_at, str):
                if "T" in self.effective_at or " " in self.effective_at:
                    object.__setattr__(self, "effective_at", _coerce_utc(self.effective_at, "effective_at"))
                else:
                    object.__setattr__(self, "effective_at", _coerce_date(self.effective_at, "effective_at"))
            else:
                raise TypeError("effective_at must be a date, timezone-aware datetime, UTCTimestamp, or None")

        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "amount": _encode_value(self.amount),
            "currency": self.currency,
            "notional_basis": self.notional_basis,
            "basis": self.basis,
            "notional_type": self.notional_type,
            "quantity": self.quantity.to_dict() if hasattr(self.quantity, "to_dict") else None,
            "reference_price": _encode_value(self.reference_price),
            "reference_price_type": self.reference_price_type,
            "price_unit": self.price_unit,
            "quote_scale": _encode_value(self.quote_scale),
            "price_sign_mode": self.price_sign_mode,
            "is_signed": self.is_signed,
            "fx_rate": _encode_value(self.fx_rate),
            "effective_at": _encode_value(self.effective_at),
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        q_raw = data.get("quantity")
        return cls(
            amount=_decode_value(data.get("amount")),
            currency=str(data["currency"]),
            notional_basis=str(data.get("notional_basis") or data.get("basis") or "contractual"),
            basis=data.get("basis"),
            notional_type=str(data.get("notional_type") or "monetary"),
            quantity=InstrumentQuantity.from_dict(q_raw) if isinstance(q_raw, Mapping) and "unit" in q_raw else None,
            reference_price=_decode_value(data.get("reference_price")),
            reference_price_type=data.get("reference_price_type"),
            price_unit=data.get("price_unit"),
            quote_scale=_decode_value(data.get("quote_scale")) if data.get("quote_scale") is not None else Decimal("1"),
            price_sign_mode=str(data.get("price_sign_mode") or "absolute"),
            is_signed=bool(data.get("is_signed", False)),
            fx_rate=_decode_value(data.get("fx_rate")),
            effective_at=_decode_value(data.get("effective_at")),
            parameters=_decode_value(data.get("parameters") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentExposure:
    """Contractual economic exposure backed by Core Units when unit-aware (Sections 3.2 & 17.2)."""

    underlying_reference: UnderlyingReference
    exposure_id: str | None = None
    direction: str = "long"
    quantity: Quantity | PhysicalQuantity | ExposureQuantity | None = None
    exposure_quantity: ExposureQuantity | None = None
    quantity_amount: Decimal | None = None
    unit: str | None = None
    delivery_period: Any = None
    currency: str | None = None
    location_reference: Any = None
    grade_reference: Any = None
    exposure_type: str = "physical_quantity"
    is_contingent: bool = False
    ratio: Decimal | Fraction = Decimal("1")
    exposure_basis: str = "contractual"
    is_linear: bool = True
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.underlying_reference, UnderlyingReference):
            raise TypeError("underlying_reference must be an UnderlyingReference")
        et_raw = self.exposure_type.value if isinstance(self.exposure_type, Enum) else str(self.exposure_type)
        et = _text(et_raw, "exposure_type").lower()
        object.__setattr__(self, "exposure_type", et)

        eid = (
            _text(self.exposure_id, "exposure_id")
            if self.exposure_id is not None
            else f"EXP:{self.underlying_reference.reference_id}:{et}"
        )
        object.__setattr__(self, "exposure_id", eid)
        object.__setattr__(self, "direction", _text(self.direction, "direction").lower())

        # Reconcile quantity / exposure_quantity / quantity_amount / unit seamlessly
        eq: ExposureQuantity | None = self.exposure_quantity
        raw_q = self.quantity
        amt = _coerce_decimal(self.quantity_amount, "quantity_amount")
        unit = _opt_text(self.unit, "unit")

        if isinstance(raw_q, ExposureQuantity):
            if eq is None:
                eq = raw_q
            if amt is None:
                amt = _coerce_decimal(raw_q.magnitude, "quantity")
            if unit is None:
                unit = str(raw_q.units)
        elif isinstance(raw_q, PhysicalQuantity):
            if amt is None:
                amt = _coerce_decimal(raw_q.magnitude, "quantity")
            if unit is None:
                unit = str(raw_q.units)
            if eq is None:
                eq = ExposureQuantity(raw_q.quantity, risk_factor=self.underlying_reference.reference_id)
        elif isinstance(raw_q, Quantity):
            if amt is None:
                amt = _coerce_decimal(raw_q.magnitude, "quantity")
            if unit is None:
                unit = str(raw_q.units)
            if eq is None:
                eq = ExposureQuantity(raw_q, risk_factor=self.underlying_reference.reference_id)
        elif raw_q is not None:
            raise TypeError("quantity must be a Core Units Quantity, PhysicalQuantity, ExposureQuantity, or None")

        if eq is not None:
            if not isinstance(eq, ExposureQuantity):
                raise TypeError("exposure_quantity must be an ExposureQuantity or None")
            if amt is None:
                amt = _coerce_decimal(eq.magnitude, "exposure_quantity")
            if unit is None:
                unit = str(eq.units)
            if raw_q is None:
                raw_q = eq.quantity
        elif amt is not None and unit is not None:
            eq = _try_build_exposure_quantity(amt, unit, risk_factor=self.underlying_reference.reference_id)
            if eq is not None and raw_q is None:
                raw_q = eq.quantity

        object.__setattr__(self, "quantity", raw_q)
        object.__setattr__(self, "exposure_quantity", eq)
        object.__setattr__(self, "quantity_amount", amt)
        object.__setattr__(self, "unit", unit)

        cur = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", cur.upper() if cur is not None else None)
        if not isinstance(self.is_contingent, bool):
            raise TypeError("is_contingent must be a bool")
        ratio = _coerce_ratio(self.ratio, "ratio")
        assert ratio is not None
        object.__setattr__(self, "ratio", ratio)
        object.__setattr__(self, "exposure_basis", _text(self.exposure_basis, "exposure_basis").lower())
        if not isinstance(self.is_linear, bool):
            raise TypeError("is_linear must be a bool")
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        dp_dict = None
        if self.delivery_period is not None and hasattr(self.delivery_period, "interval"):
            dp_dict = {
                "start": self.delivery_period.interval.start.isoformat(),
                "end": self.delivery_period.interval.end.isoformat(),
                "timezone": getattr(self.delivery_period, "timezone", "UTC"),
                "commodity": getattr(self.delivery_period, "commodity", None),
            }
        return {
            "exposure_id": self.exposure_id,
            "underlying_reference": self.underlying_reference.to_dict(),
            "direction": self.direction,
            "quantity_amount": _encode_value(self.quantity_amount),
            "unit": self.unit,
            "delivery_period": dp_dict,
            "currency": self.currency,
            "location_reference": (
                self.location_reference.to_dict() if hasattr(self.location_reference, "to_dict") else None
            ),
            "grade_reference": (
                self.grade_reference.to_dict() if hasattr(self.grade_reference, "to_dict") else None
            ),
            "exposure_type": self.exposure_type,
            "is_contingent": self.is_contingent,
            "ratio": _encode_value(self.ratio),
            "exposure_basis": self.exposure_basis,
            "is_linear": self.is_linear,
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        dp_raw = data.get("delivery_period")
        dp_obj = None
        if isinstance(dp_raw, Mapping) and "start" in dp_raw and "end" in dp_raw:
            from ...core.calendar.types import DateRange, DeliveryPeriod

            dp_obj = DeliveryPeriod(
                interval=DateRange(date.fromisoformat(str(dp_raw["start"])), date.fromisoformat(str(dp_raw["end"]))),
                timezone=str(dp_raw.get("timezone") or "UTC"),
                commodity=dp_raw.get("commodity"),
            )
        loc_raw = data.get("location_reference")
        grade_raw = data.get("grade_reference")
        loc_obj = None
        grade_obj = None
        if loc_raw is not None or grade_raw is not None:
            from . import references as refs_mod

            if isinstance(loc_raw, Mapping):
                loc_obj = refs_mod.LocationReference.from_dict(loc_raw)
            if isinstance(grade_raw, Mapping):
                grade_obj = refs_mod.GradeReference.from_dict(grade_raw)
        return cls(
            exposure_id=data.get("exposure_id"),
            underlying_reference=UnderlyingReference.from_dict(data["underlying_reference"]),
            direction=str(data.get("direction") or "long"),
            quantity_amount=_decode_value(data.get("quantity_amount")),
            unit=data.get("unit"),
            delivery_period=dp_obj,
            currency=data.get("currency"),
            location_reference=loc_obj,
            grade_reference=grade_obj,
            exposure_type=str(data.get("exposure_type") or "physical_quantity"),
            is_contingent=bool(data.get("is_contingent", False)),
            ratio=_decode_value(data.get("ratio")) if data.get("ratio") is not None else Decimal("1"),
            exposure_basis=str(data.get("exposure_basis") or "contractual"),
            is_linear=bool(data.get("is_linear", True)),
            parameters=_decode_value(data.get("parameters") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementDefinition:
    """Immutable contractual settlement definition (independent of live settlement status)."""

    settlement_method: str
    settlement_currency: str | None = None
    delivery_mechanism: str | None = None
    convention_reference: ConventionReference | None = None
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "settlement_method", _text(self.settlement_method, "settlement_method").lower())
        cur = _opt_text(self.settlement_currency, "settlement_currency")
        object.__setattr__(self, "settlement_currency", cur.upper() if cur is not None else None)
        object.__setattr__(self, "delivery_mechanism", _opt_text(self.delivery_mechanism, "delivery_mechanism"))
        if self.convention_reference is not None:
            object.__setattr__(self, "convention_reference", _coerce_conv_ref(self.convention_reference))
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "settlement_method": self.settlement_method,
            "settlement_currency": self.settlement_currency,
            "delivery_mechanism": self.delivery_mechanism,
            "convention_reference": (
                _encode_conv_ref(self.convention_reference)
                if self.convention_reference is not None
                else None
            ),
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        conv_raw = data.get("convention_reference")
        return cls(
            settlement_method=str(data["settlement_method"]),
            settlement_currency=data.get("settlement_currency"),
            delivery_mechanism=data.get("delivery_mechanism"),
            convention_reference=_coerce_conv_ref(conv_raw) if conv_raw is not None else None,
            parameters=_decode_value(data.get("parameters") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentObligation:
    """Declarative reference to a contractual monetary, physical, or service obligation."""

    obligation_id: str
    obligation_type: str
    payer_reference: PartyReference | None = None
    receiver_reference: PartyReference | None = None
    currency: str | None = None
    amount: Decimal | None = None
    quantity: InstrumentQuantity | None = None
    due_date: date | None = None
    convention_reference: ConventionReference | None = None
    is_contingent: bool = False
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "obligation_id", _text(self.obligation_id, "obligation_id"))
        object.__setattr__(self, "obligation_type", _text(self.obligation_type, "obligation_type").lower())
        if self.payer_reference is not None and not isinstance(self.payer_reference, PartyReference):
            raise TypeError("payer_reference must be a PartyReference or None")
        if self.receiver_reference is not None and not isinstance(self.receiver_reference, PartyReference):
            raise TypeError("receiver_reference must be a PartyReference or None")
        cur = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", cur.upper() if cur is not None else None)
        object.__setattr__(self, "amount", _coerce_decimal(self.amount, "amount"))
        if self.quantity is not None and not isinstance(self.quantity, InstrumentQuantity):
            raise TypeError("quantity must be an InstrumentQuantity or None")
        object.__setattr__(self, "due_date", _coerce_date(self.due_date, "due_date"))
        if self.convention_reference is not None:
            object.__setattr__(self, "convention_reference", _coerce_conv_ref(self.convention_reference))
        if not isinstance(self.is_contingent, bool):
            raise TypeError("is_contingent must be a bool")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

    def to_dict(self) -> dict[str, Any]:
        return {
            "obligation_id": self.obligation_id,
            "obligation_type": self.obligation_type,
            "payer_reference": self.payer_reference.to_dict() if self.payer_reference is not None else None,
            "receiver_reference": self.receiver_reference.to_dict() if self.receiver_reference is not None else None,
            "currency": self.currency,
            "amount": _encode_value(self.amount),
            "quantity": self.quantity.to_dict() if self.quantity is not None else None,
            "due_date": self.due_date.isoformat() if self.due_date is not None else None,
            "convention_reference": (
                _encode_conv_ref(self.convention_reference)
                if self.convention_reference is not None
                else None
            ),
            "is_contingent": self.is_contingent,
            "description": self.description,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        pr = data.get("payer_reference")
        rr = data.get("receiver_reference")
        qr = data.get("quantity")
        cr = data.get("convention_reference")
        return cls(
            obligation_id=str(data["obligation_id"]),
            obligation_type=str(data["obligation_type"]),
            payer_reference=PartyReference.from_dict(pr) if pr is not None else None,
            receiver_reference=PartyReference.from_dict(rr) if rr is not None else None,
            currency=data.get("currency"),
            amount=_decode_value(data.get("amount")),
            quantity=InstrumentQuantity.from_dict(qr) if qr is not None else None,
            due_date=_coerce_date(data.get("due_date"), "due_date"),
            convention_reference=_coerce_conv_ref(cr) if cr is not None else None,
            is_contingent=bool(data.get("is_contingent", False)),
            description=str(data.get("description") or ""),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentConstraint:
    """Declarative contractual constraint (Sections 3.2 & 23.2)."""

    constraint_id: str
    constraint_type: str
    scope: str = "instrument"
    target_reference: str | None = None
    lower_bound: Decimal | None = None
    upper_bound: Decimal | None = None
    min_value: Decimal | None = None
    max_value: Decimal | None = None
    unit: str | None = None
    currency: str | None = None
    effective_period: Any = None
    condition_reference: str | None = None
    allowed_values: frozenset[str] = field(default_factory=frozenset)
    inclusive_lower: bool = True
    inclusive_upper: bool = True
    enforcement: str = "hard"
    description: str = ""
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "constraint_id", _text(self.constraint_id, "constraint_id"))
        object.__setattr__(self, "constraint_type", _text(str(self.constraint_type), "constraint_type").lower())
        object.__setattr__(self, "scope", _text(self.scope, "scope").lower())
        object.__setattr__(self, "target_reference", _opt_text(self.target_reference, "target_reference"))

        lb = _coerce_decimal(self.lower_bound, "lower_bound")
        mv = _coerce_decimal(self.min_value, "min_value")
        if lb is not None and mv is not None and lb != mv:
            raise InstrumentConstraintError(f"Conflicting lower_bound ({lb}) and min_value ({mv})")
        lo = lb if lb is not None else mv

        ub = _coerce_decimal(self.upper_bound, "upper_bound")
        xv = _coerce_decimal(self.max_value, "max_value")
        if ub is not None and xv is not None and ub != xv:
            raise InstrumentConstraintError(f"Conflicting upper_bound ({ub}) and max_value ({xv})")
        hi = ub if ub is not None else xv

        if lo is not None and hi is not None and lo > hi:
            raise InstrumentConstraintError("lower_bound/min_value cannot exceed upper_bound/max_value")
        object.__setattr__(self, "lower_bound", lo)
        object.__setattr__(self, "min_value", lo)
        object.__setattr__(self, "upper_bound", hi)
        object.__setattr__(self, "max_value", hi)

        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        cur = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", cur.upper() if cur is not None else None)

        ep = self.effective_period
        if isinstance(ep, Mapping) and "start" in ep and "end" in ep:
            ep = DateRange(date.fromisoformat(str(ep["start"])), date.fromisoformat(str(ep["end"])))
        object.__setattr__(self, "effective_period", ep)

        object.__setattr__(self, "condition_reference", _opt_text(self.condition_reference, "condition_reference"))
        if isinstance(self.allowed_values, (str, bytes)):
            raise TypeError("allowed_values must be a collection of strings")
        object.__setattr__(
            self,
            "allowed_values",
            frozenset(_text(str(v), "allowed_value") for v in self.allowed_values),
        )
        if not isinstance(self.inclusive_lower, bool) or not isinstance(self.inclusive_upper, bool):
            raise TypeError("inclusive_lower and inclusive_upper must be bools")
        object.__setattr__(self, "enforcement", _text(self.enforcement, "enforcement").lower())
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        ep_enc: Any = None
        if isinstance(self.effective_period, DateRange):
            ep_enc = {
                "start": self.effective_period.start.isoformat(),
                "end": self.effective_period.end.isoformat(),
            }
        elif self.effective_period is not None:
            ef = getattr(self.effective_period, "effective_from", None) or getattr(self.effective_period, "start", None)
            et = getattr(self.effective_period, "effective_to", None) or getattr(self.effective_period, "end", None)
            if ef is not None or et is not None:
                ep_enc = {
                    "effective_from": ef.isoformat() if ef is not None else None,
                    "effective_to": et.isoformat() if et is not None else None,
                }
        return {
            "constraint_id": self.constraint_id,
            "constraint_type": self.constraint_type,
            "scope": self.scope,
            "target_reference": self.target_reference,
            "lower_bound": _encode_value(self.lower_bound),
            "upper_bound": _encode_value(self.upper_bound),
            "min_value": _encode_value(self.min_value),
            "max_value": _encode_value(self.max_value),
            "unit": self.unit,
            "currency": self.currency,
            "effective_period": ep_enc,
            "condition_reference": self.condition_reference,
            "allowed_values": sorted(self.allowed_values),
            "inclusive_lower": self.inclusive_lower,
            "inclusive_upper": self.inclusive_upper,
            "enforcement": self.enforcement,
            "description": self.description,
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        ep_raw = data.get("effective_period")
        ep: Any = None
        if isinstance(ep_raw, Mapping) and "start" in ep_raw and "end" in ep_raw:
            ep = DateRange(date.fromisoformat(str(ep_raw["start"])), date.fromisoformat(str(ep_raw["end"])))
        elif ep_raw is not None:
            ep = ep_raw
        return cls(
            constraint_id=str(data["constraint_id"]),
            constraint_type=str(data["constraint_type"]),
            scope=str(data.get("scope") or "instrument"),
            target_reference=data.get("target_reference"),
            lower_bound=_decode_value(data.get("lower_bound")) if data.get("lower_bound") is not None else None,
            upper_bound=_decode_value(data.get("upper_bound")) if data.get("upper_bound") is not None else None,
            min_value=_decode_value(data.get("min_value")) if data.get("min_value") is not None else None,
            max_value=_decode_value(data.get("max_value")) if data.get("max_value") is not None else None,
            unit=data.get("unit"),
            currency=data.get("currency"),
            effective_period=ep,
            condition_reference=data.get("condition_reference"),
            allowed_values=frozenset(data.get("allowed_values") or ()),
            inclusive_lower=bool(data.get("inclusive_lower", True)),
            inclusive_upper=bool(data.get("inclusive_upper", True)),
            enforcement=str(data.get("enforcement") or "hard"),
            description=str(data.get("description") or ""),
            parameters=_decode_value(data.get("parameters") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentOptionality:
    """Declarative contractual rights and elections (Sections 3.2 & 22.2)."""

    optionality_type: str
    optionality_id: str | None = None
    holder_reference: PartyReference | None = None
    exercise_rule_reference: str | None = None
    eligible_actions: tuple[str, ...] = ()
    constraints: tuple[InstrumentConstraint, ...] = ()
    outcome_reference: str | None = None
    exercise_style: str | None = None
    notice_period_days: int | None = None
    window_start: date | None = None
    window_end: date | None = None
    settlement_options: tuple[str, ...] = ()
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        otype = _text(str(self.optionality_type), "optionality_type").lower()
        object.__setattr__(self, "optionality_type", otype)
        oid = _opt_text(self.optionality_id, "optionality_id") or f"OPT:{otype}"
        object.__setattr__(self, "optionality_id", oid)
        if self.holder_reference is not None and not isinstance(self.holder_reference, PartyReference):
            raise TypeError("holder_reference must be a PartyReference or None")
        object.__setattr__(
            self,
            "exercise_rule_reference",
            _opt_text(self.exercise_rule_reference, "exercise_rule_reference"),
        )
        if isinstance(self.eligible_actions, (str, bytes)):
            raise TypeError("eligible_actions must be a sequence of strings")
        object.__setattr__(
            self,
            "eligible_actions",
            tuple(_text(str(a), "eligible_action").lower() for a in self.eligible_actions),
        )
        cons = tuple(
            c if isinstance(c, InstrumentConstraint) else InstrumentConstraint.from_dict(c)
            for c in self.constraints
        )
        object.__setattr__(self, "constraints", cons)
        object.__setattr__(self, "outcome_reference", _opt_text(self.outcome_reference, "outcome_reference"))
        object.__setattr__(self, "exercise_style", _opt_text(self.exercise_style, "exercise_style"))
        if self.notice_period_days is not None:
            if isinstance(self.notice_period_days, bool) or not isinstance(self.notice_period_days, int):
                raise TypeError("notice_period_days must be an int or None")
            if self.notice_period_days < 0:
                raise InstrumentOptionalityError("notice_period_days must be non-negative")
        ws = _coerce_date(self.window_start, "window_start")
        we = _coerce_date(self.window_end, "window_end")
        if ws is not None and we is not None and we < ws:
            raise InstrumentOptionalityError("window_end cannot precede window_start")
        object.__setattr__(self, "window_start", ws)
        object.__setattr__(self, "window_end", we)
        if isinstance(self.settlement_options, (str, bytes)):
            raise TypeError("settlement_options must be a sequence of strings")
        object.__setattr__(
            self,
            "settlement_options",
            tuple(_text(str(s), "settlement_option").lower() for s in self.settlement_options),
        )
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "optionality_id": self.optionality_id,
            "optionality_type": self.optionality_type,
            "holder_reference": self.holder_reference.to_dict() if self.holder_reference is not None else None,
            "exercise_rule_reference": self.exercise_rule_reference,
            "eligible_actions": list(self.eligible_actions),
            "constraints": [c.to_dict() for c in self.constraints],
            "outcome_reference": self.outcome_reference,
            "exercise_style": self.exercise_style,
            "notice_period_days": self.notice_period_days,
            "window_start": self.window_start.isoformat() if self.window_start is not None else None,
            "window_end": self.window_end.isoformat() if self.window_end is not None else None,
            "settlement_options": list(self.settlement_options),
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        hr = data.get("holder_reference")
        return cls(
            optionality_id=data.get("optionality_id"),
            optionality_type=str(data["optionality_type"]),
            holder_reference=PartyReference.from_dict(hr) if hr is not None else None,
            exercise_rule_reference=data.get("exercise_rule_reference"),
            eligible_actions=tuple(data.get("eligible_actions") or ()),
            constraints=tuple(InstrumentConstraint.from_dict(c) for c in (data.get("constraints") or ())),
            outcome_reference=data.get("outcome_reference"),
            exercise_style=data.get("exercise_style"),
            notice_period_days=data.get("notice_period_days"),
            window_start=_coerce_date(data.get("window_start"), "window_start"),
            window_end=_coerce_date(data.get("window_end"), "window_end"),
            settlement_options=tuple(data.get("settlement_options") or ()),
            parameters=_decode_value(data.get("parameters") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentDependency:
    """Explicit declaration of an upstream dependency required by an instrument."""

    dependency_id: str
    dependency_type: str
    target_id: str
    version: str | None = None
    required: bool = True
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "dependency_id", _text(self.dependency_id, "dependency_id"))
        object.__setattr__(self, "dependency_type", _text(self.dependency_type, "dependency_type").lower())
        object.__setattr__(self, "target_id", _text(self.target_id, "target_id"))
        object.__setattr__(self, "version", _opt_text(self.version, "version"))
        if not isinstance(self.required, bool):
            raise TypeError("required must be a bool")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

    def to_dict(self) -> dict[str, Any]:
        return {
            "dependency_id": self.dependency_id,
            "dependency_type": self.dependency_type,
            "target_id": self.target_id,
            "version": self.version,
            "required": self.required,
            "description": self.description,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            dependency_id=str(data["dependency_id"]),
            dependency_type=str(data["dependency_type"]),
            target_id=str(data["target_id"]),
            version=data.get("version"),
            required=bool(data.get("required", True)),
            description=str(data.get("description") or ""),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationRequirement:
    """Declarative specification of a contractual observation requirement (Sections 3.2 & 24.2)."""

    observation_type: str
    requirement_id: str | None = None
    observation_id: str | None = None
    reference_id: str | None = None
    observable_reference: ObservationReference | str | None = None
    observation_reference: ObservationReference | None = None
    observation_schedule_reference: str | None = None
    unit: str | None = None
    required_unit: str | None = None
    currency: str | None = None
    required_currency: str | None = None
    calendar_id: str | None = None
    missing_data_policy: str | None = None
    required: bool = True
    description: str = ""

    def __post_init__(self) -> None:
        otype = _text(str(self.observation_type), "observation_type").lower()
        object.__setattr__(self, "observation_type", otype)

        req_id = _opt_text(self.requirement_id, "requirement_id")
        obs_id = _opt_text(self.observation_id, "observation_id")
        if req_id is not None and obs_id is not None and req_id != obs_id:
            raise InstrumentObservationError(f"Conflicting requirement_id ({req_id!r}) and observation_id ({obs_id!r})")
        resolved_id = obs_id or req_id
        if resolved_id is None:
            raise InstrumentObservationError("ObservationRequirement requires either observation_id or requirement_id")
        object.__setattr__(self, "requirement_id", resolved_id)
        object.__setattr__(self, "observation_id", resolved_id)

        obs_ref = self.observation_reference
        if obs_ref is not None and not isinstance(obs_ref, ObservationReference):
            raise TypeError("observation_reference must be an ObservationReference or None")

        observable = self.observable_reference
        if isinstance(observable, ObservationReference):
            if obs_ref is None:
                obs_ref = observable
            observable_id = observable.observation_id
        elif observable is not None:
            observable_id = _text(str(observable), "observable_reference")
        else:
            observable_id = None

        ref_id = _opt_text(self.reference_id, "reference_id")
        resolved_ref_id = ref_id or observable_id or (obs_ref.observation_id if obs_ref is not None else None)
        if resolved_ref_id is None:
            raise InstrumentObservationError("ObservationRequirement requires reference_id or observable_reference")
        object.__setattr__(self, "reference_id", resolved_ref_id)
        object.__setattr__(
            self,
            "observable_reference",
            observable if observable is not None else (obs_ref if obs_ref is not None else resolved_ref_id),
        )
        object.__setattr__(self, "observation_reference", obs_ref)

        object.__setattr__(
            self,
            "observation_schedule_reference",
            _opt_text(self.observation_schedule_reference, "observation_schedule_reference"),
        )

        u1 = _opt_text(self.unit, "unit")
        u2 = _opt_text(self.required_unit, "required_unit")
        if u1 is not None and u2 is not None and u1 != u2:
            raise InstrumentObservationError(f"Conflicting unit ({u1!r}) and required_unit ({u2!r})")
        resolved_unit = u2 or u1
        object.__setattr__(self, "unit", resolved_unit)
        object.__setattr__(self, "required_unit", resolved_unit)

        c1 = _opt_text(self.currency, "currency")
        c2 = _opt_text(self.required_currency, "required_currency")
        c1_up = c1.upper() if c1 is not None else None
        c2_up = c2.upper() if c2 is not None else None
        if c1_up is not None and c2_up is not None and c1_up != c2_up:
            raise InstrumentObservationError(f"Conflicting currency ({c1_up!r}) and required_currency ({c2_up!r})")
        resolved_cur = c2_up or c1_up
        object.__setattr__(self, "currency", resolved_cur)
        object.__setattr__(self, "required_currency", resolved_cur)

        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        mdp = _opt_text(str(self.missing_data_policy), "missing_data_policy") if self.missing_data_policy is not None else None
        object.__setattr__(self, "missing_data_policy", mdp.lower() if mdp is not None else None)
        if not isinstance(self.required, bool):
            raise TypeError("required must be a bool")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

    def to_dict(self) -> dict[str, Any]:
        return {
            "requirement_id": self.requirement_id,
            "observation_id": self.observation_id,
            "observation_type": self.observation_type,
            "reference_id": self.reference_id,
            "observable_reference": (
                self.observable_reference.to_dict()
                if isinstance(self.observable_reference, ObservationReference)
                else self.observable_reference
            ),
            "observation_reference": (
                self.observation_reference.to_dict() if self.observation_reference is not None else None
            ),
            "observation_schedule_reference": self.observation_schedule_reference,
            "unit": self.unit,
            "required_unit": self.required_unit,
            "currency": self.currency,
            "required_currency": self.required_currency,
            "calendar_id": self.calendar_id,
            "missing_data_policy": self.missing_data_policy,
            "required": self.required,
            "description": self.description,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        obs_ref = data.get("observation_reference")
        observable_raw = data.get("observable_reference")
        observable_val: ObservationReference | str | None
        if isinstance(observable_raw, Mapping):
            observable_val = ObservationReference.from_dict(observable_raw)
        else:
            observable_val = observable_raw
        return cls(
            requirement_id=data.get("requirement_id"),
            observation_id=data.get("observation_id"),
            observation_type=str(data["observation_type"]),
            reference_id=data.get("reference_id"),
            observable_reference=observable_val,
            observation_reference=ObservationReference.from_dict(obs_ref) if obs_ref is not None else None,
            observation_schedule_reference=data.get("observation_schedule_reference"),
            unit=data.get("unit"),
            required_unit=data.get("required_unit"),
            currency=data.get("currency"),
            required_currency=data.get("required_currency"),
            calendar_id=data.get("calendar_id"),
            missing_data_policy=data.get("missing_data_policy"),
            required=bool(data.get("required", True)),
            description=str(data.get("description") or ""),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffRequirement:
    """Declarative payoff input requirements consumed by downstream payoff/pricing layers."""

    payoff_type: str
    is_linear: bool = True
    required_inputs: tuple[str, ...] = ()
    formula_reference: str | None = None
    payoff_reference: PayoffReference | None = None
    currency: str | None = None
    unit: str | None = None
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "payoff_type", _text(self.payoff_type, "payoff_type").lower())
        if not isinstance(self.is_linear, bool):
            raise TypeError("is_linear must be a bool")
        if isinstance(self.required_inputs, (str, bytes)):
            raise TypeError("required_inputs must be a sequence of input names")
        object.__setattr__(
            self,
            "required_inputs",
            tuple(_text(str(item), "required_inputs item") for item in self.required_inputs),
        )
        object.__setattr__(self, "formula_reference", _opt_text(self.formula_reference, "formula_reference"))
        if self.payoff_reference is not None and not isinstance(self.payoff_reference, PayoffReference):
            raise TypeError("payoff_reference must be a PayoffReference or None")
        cur = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", cur.upper() if cur is not None else None)
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "payoff_type": self.payoff_type,
            "is_linear": self.is_linear,
            "required_inputs": list(self.required_inputs),
            "formula_reference": self.formula_reference,
            "payoff_reference": self.payoff_reference.to_dict() if self.payoff_reference is not None else None,
            "currency": self.currency,
            "unit": self.unit,
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        pr = data.get("payoff_reference")
        return cls(
            payoff_type=str(data["payoff_type"]),
            is_linear=bool(data.get("is_linear", True)),
            required_inputs=tuple(data.get("required_inputs") or ()),
            formula_reference=data.get("formula_reference"),
            payoff_reference=PayoffReference.from_dict(pr) if pr is not None else None,
            currency=data.get("currency"),
            unit=data.get("unit"),
            parameters=_decode_value(data.get("parameters") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentLeg:
    """Individual immutable economic component retaining full leg independence (Sections 3.2 & 13)."""

    leg_id: LegId
    role: str = "primary"
    leg_type: str | None = None
    direction: str = "long"
    instrument_reference: InstrumentReference | None = None
    underlying_reference: UnderlyingReference | None = None
    underlying_references: tuple[UnderlyingReference, ...] = ()
    payoff_reference: PayoffReference | None = None
    cashflow_reference: CashFlowReference | None = None
    quantity: InstrumentQuantity | FixedQuantity | None = None
    notional: InstrumentNotional | None = None
    quotation_basis: str | None = None
    settlement_definition: SettlementDefinition | None = None
    settlement_reference: ConventionReference | None = None
    lifecycle_reference: LifecycleReference | None = None
    ratio: Decimal | Fraction | None = None
    ratio_basis: str | None = None
    weight: Decimal | Fraction | None = None
    currency: str | None = None
    effective_date: date | None = None
    maturity_date: date | None = None
    delivery_start: date | None = None
    delivery_end: date | None = None
    child_legs: tuple[InstrumentLeg, ...] = ()
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "leg_id", LegId(self.leg_id))
        role_val = self.role.value if isinstance(self.role, Enum) else str(self.role)
        object.__setattr__(self, "role", _text(role_val, "role").lower())
        if self.leg_type is not None:
            lt_val = self.leg_type.value if isinstance(self.leg_type, Enum) else str(self.leg_type)
            object.__setattr__(self, "leg_type", _text(lt_val, "leg_type").lower())
        dir_val = self.direction.value if isinstance(self.direction, Enum) else str(self.direction)
        object.__setattr__(self, "direction", _text(dir_val, "direction").lower())

        if self.instrument_reference is not None and not isinstance(self.instrument_reference, InstrumentReference):
            raise TypeError("instrument_reference must be an InstrumentReference or None")

        # Synchronise singular underlying_reference and plural underlying_references
        unds_list = [
            u if isinstance(u, UnderlyingReference) else UnderlyingReference.from_dict(u)
            for u in self.underlying_references
        ]
        primary_und = self.underlying_reference
        if primary_und is not None:
            if not isinstance(primary_und, UnderlyingReference):
                primary_und = UnderlyingReference.from_dict(primary_und)
            if not any(u.reference_id == primary_und.reference_id for u in unds_list):
                unds_list.insert(0, primary_und)
        elif unds_list:
            primary_und = unds_list[0]
        object.__setattr__(self, "underlying_reference", primary_und)
        object.__setattr__(self, "underlying_references", tuple(unds_list))

        if self.payoff_reference is not None and not isinstance(self.payoff_reference, PayoffReference):
            raise TypeError("payoff_reference must be a PayoffReference or None")
        if self.cashflow_reference is not None and not isinstance(self.cashflow_reference, CashFlowReference):
            raise TypeError("cashflow_reference must be a CashFlowReference or None")
        if self.quantity is not None and not isinstance(self.quantity, InstrumentQuantity):
            from .quantity import FixedQuantity

            if not isinstance(self.quantity, FixedQuantity):
                raise TypeError("quantity must be an InstrumentQuantity or FixedQuantity or None")
            resolved = self.quantity.resolve()
            object.__setattr__(self, "quantity", InstrumentQuantity(
                quantity=resolved.amount, unit=resolved.unit, commodity_id=resolved.commodity_id,
                lot_size=self.quantity.quantity_per_lot or None,
                parameters={key: bound for key, bound in (
                    ("minimum_quantity", self.quantity.minimum_quantity),
                    ("maximum_quantity", self.quantity.maximum_quantity),
                ) if bound is not None},
            ))
        if self.notional is not None and not isinstance(self.notional, InstrumentNotional):
            raise TypeError("notional must be an InstrumentNotional or None")
        object.__setattr__(self, "quotation_basis", _opt_text(self.quotation_basis, "quotation_basis"))
        if self.settlement_definition is not None and not isinstance(self.settlement_definition, SettlementDefinition):
            raise TypeError("settlement_definition must be a SettlementDefinition or None")
        if self.settlement_reference is not None:
            object.__setattr__(self, "settlement_reference", _coerce_conv_ref(self.settlement_reference))
        object.__setattr__(self, "lifecycle_reference", _coerce_lifecycle_ref(self.lifecycle_reference))

        # Reconcile ratio and weight seamlessly
        r_val = _coerce_ratio(self.ratio, "ratio")
        w_val = _coerce_ratio(self.weight, "weight")
        if r_val is None and w_val is None:
            r_val = w_val = Decimal("1")
        elif r_val is None:
            r_val = w_val
        elif w_val is None:
            w_val = r_val
        elif r_val != w_val:
            raise InvalidInstrumentLegError("Cannot specify conflicting ratio and weight on InstrumentLeg")
        assert r_val is not None and w_val is not None
        object.__setattr__(self, "ratio", r_val)
        object.__setattr__(self, "weight", w_val)

        if self.ratio_basis is not None:
            rb_val = self.ratio_basis.value if isinstance(self.ratio_basis, Enum) else str(self.ratio_basis)
            object.__setattr__(self, "ratio_basis", _text(rb_val, "ratio_basis").lower())

        cur = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", cur.upper() if cur is not None else None)
        eff = _coerce_date(self.effective_date, "effective_date")
        mat = _coerce_date(self.maturity_date, "maturity_date")
        if eff is not None and mat is not None and mat < eff:
            raise InvalidInstrumentLegError("maturity_date cannot precede effective_date")
        ds = _coerce_date(self.delivery_start, "delivery_start")
        de = _coerce_date(self.delivery_end, "delivery_end")
        if ds is not None and de is not None and de < ds:
            raise InvalidInstrumentLegError("delivery_end cannot precede delivery_start")
        object.__setattr__(self, "effective_date", eff)
        object.__setattr__(self, "maturity_date", mat)
        object.__setattr__(self, "delivery_start", ds)
        object.__setattr__(self, "delivery_end", de)

        children = tuple(
            c if isinstance(c, InstrumentLeg) else InstrumentLeg.from_dict(c)
            for c in self.child_legs
        )
        object.__setattr__(self, "child_legs", children)
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "leg_id": str(self.leg_id),
            "role": self.role,
            "leg_type": self.leg_type,
            "direction": self.direction,
            "instrument_reference": (
                self.instrument_reference.to_dict() if self.instrument_reference is not None else None
            ),
            "underlying_reference": (
                self.underlying_reference.to_dict() if self.underlying_reference is not None else None
            ),
            "underlying_references": [u.to_dict() for u in self.underlying_references],
            "payoff_reference": self.payoff_reference.to_dict() if self.payoff_reference is not None else None,
            "cashflow_reference": self.cashflow_reference.to_dict() if self.cashflow_reference is not None else None,
            "quantity": self.quantity.to_dict() if self.quantity is not None else None,
            "notional": self.notional.to_dict() if self.notional is not None else None,
            "quotation_basis": self.quotation_basis,
            "settlement_definition": (
                self.settlement_definition.to_dict() if self.settlement_definition is not None else None
            ),
            "settlement_reference": (
                _encode_conv_ref(self.settlement_reference) if self.settlement_reference is not None else None
            ),
            "lifecycle_reference": _encode_lifecycle_ref(self.lifecycle_reference),
            "ratio": _encode_value(self.ratio),
            "ratio_basis": self.ratio_basis,
            "weight": _encode_value(self.weight),
            "currency": self.currency,
            "effective_date": self.effective_date.isoformat() if self.effective_date is not None else None,
            "maturity_date": self.maturity_date.isoformat() if self.maturity_date is not None else None,
            "delivery_start": self.delivery_start.isoformat() if self.delivery_start is not None else None,
            "delivery_end": self.delivery_end.isoformat() if self.delivery_end is not None else None,
            "child_legs": [c.to_dict() for c in self.child_legs],
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        ir = data.get("instrument_reference")
        ur = data.get("underlying_reference")
        pr = data.get("payoff_reference")
        cr = data.get("cashflow_reference")
        qr = data.get("quantity")
        nr = data.get("notional")
        sr = data.get("settlement_definition")
        sref = data.get("settlement_reference")
        lref = data.get("lifecycle_reference")
        return cls(
            leg_id=LegId(str(data["leg_id"])),
            role=str(data.get("role") or "primary"),
            leg_type=data.get("leg_type"),
            direction=str(data.get("direction") or "long"),
            instrument_reference=InstrumentReference.from_dict(ir) if ir is not None else None,
            underlying_reference=UnderlyingReference.from_dict(ur) if ur is not None else None,
            underlying_references=tuple(
                UnderlyingReference.from_dict(u) for u in (data.get("underlying_references") or ())
            ),
            payoff_reference=PayoffReference.from_dict(pr) if pr is not None else None,
            cashflow_reference=CashFlowReference.from_dict(cr) if cr is not None else None,
            quantity=InstrumentQuantity.from_dict(qr) if qr is not None else None,
            notional=InstrumentNotional.from_dict(nr) if nr is not None else None,
            quotation_basis=data.get("quotation_basis"),
            settlement_definition=SettlementDefinition.from_dict(sr) if sr is not None else None,
            settlement_reference=_coerce_conv_ref(sref) if sref is not None else None,
            lifecycle_reference=_coerce_lifecycle_ref(lref),
            ratio=_decode_value(data.get("ratio")),
            ratio_basis=data.get("ratio_basis"),
            weight=_decode_value(data.get("weight")),
            currency=data.get("currency"),
            effective_date=_coerce_date(data.get("effective_date"), "effective_date"),
            maturity_date=_coerce_date(data.get("maturity_date"), "maturity_date"),
            delivery_start=_coerce_date(data.get("delivery_start"), "delivery_start"),
            delivery_end=_coerce_date(data.get("delivery_end"), "delivery_end"),
            child_legs=tuple(InstrumentLeg.from_dict(c) for c in (data.get("child_legs") or ())),
            parameters=_decode_value(data.get("parameters") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentTerms:
    """Immutable container for an instrument's contractual terms and reference bindings."""

    effective_date: date | None = None
    maturity_date: date | None = None
    currency: Any = None
    quantity_definition: InstrumentQuantity | None = None
    notional_definition: InstrumentNotional | None = None
    settlement_definition: SettlementDefinition | None = None
    convention_references: tuple[ConventionReference, ...] = ()
    calendar_references: tuple[CalendarReference, ...] = ()
    observation_requirements: tuple[ObservationRequirement, ...] = ()
    payoff_requirements: tuple[PayoffRequirement, ...] = ()
    cashflow_requirements: tuple[CashFlowReference, ...] = ()
    obligations: tuple[InstrumentObligation, ...] = ()
    constraints: tuple[InstrumentConstraint, ...] = ()
    optionalities: tuple[InstrumentOptionality, ...] = ()
    parties: tuple[PartyReference, ...] = ()
    legs: tuple[InstrumentLeg, ...] = ()
    # Section 11.1 structured contractual term categories & Section 11.2 provenance
    quantity: Any = None
    pricing: Any = None
    delivery: Any = None
    settlement: Any = None
    payment: Any = None
    underlying: Any = None
    optionality: Any = None
    lifecycle: Any = None
    currency_terms: Any = None
    financing: Any = None
    collateral: Any = None
    disruption: Any = None
    termination: Any = None
    provenance: Mapping[str, Any] = field(default_factory=dict)
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        eff = _coerce_date(self.effective_date, "effective_date")
        mat = _coerce_date(self.maturity_date, "maturity_date")
        if eff is not None and mat is not None and mat < eff:
            raise InvalidInstrumentError("maturity_date cannot precede effective_date")
        object.__setattr__(self, "effective_date", eff)
        object.__setattr__(self, "maturity_date", mat)
        # Support either currency code str or structured CurrencyTerms passed to currency=
        if self.currency is not None and not isinstance(self.currency, str):
            if hasattr(self.currency, "all_currencies") and hasattr(self.currency, "to_dict"):
                if self.currency_terms is None:
                    object.__setattr__(self, "currency_terms", self.currency)
                cc = getattr(self.currency, "contract_currency", None)
                object.__setattr__(self, "currency", cc.upper() if isinstance(cc, str) else None)
            else:
                raise TypeError("currency must be a currency code string, CurrencyTerms, or None")
        else:
            cur = _opt_text(self.currency, "currency")
            object.__setattr__(self, "currency", cur.upper() if cur is not None else None)
        if self.quantity_definition is not None and not isinstance(self.quantity_definition, InstrumentQuantity):
            raise TypeError("quantity_definition must be an InstrumentQuantity or None")
        if self.notional_definition is not None and not isinstance(self.notional_definition, InstrumentNotional):
            raise TypeError("notional_definition must be an InstrumentNotional or None")
        if self.settlement_definition is not None and not isinstance(self.settlement_definition, SettlementDefinition):
            raise TypeError("settlement_definition must be a SettlementDefinition or None")
        object.__setattr__(
            self,
            "convention_references",
            tuple(_coerce_conv_ref(r) for r in self.convention_references),
        )
        object.__setattr__(
            self,
            "calendar_references",
            tuple(
                r if isinstance(r, CalendarReference) else CalendarReference.from_dict(r)
                for r in self.calendar_references
            ),
        )
        object.__setattr__(
            self,
            "observation_requirements",
            tuple(
                r if isinstance(r, ObservationRequirement) else ObservationRequirement.from_dict(r)
                for r in self.observation_requirements
            ),
        )
        object.__setattr__(
            self,
            "payoff_requirements",
            tuple(
                r if isinstance(r, PayoffRequirement) else PayoffRequirement.from_dict(r)
                for r in self.payoff_requirements
            ),
        )
        object.__setattr__(
            self,
            "cashflow_requirements",
            tuple(
                r if isinstance(r, CashFlowReference) else CashFlowReference.from_dict(r)
                for r in self.cashflow_requirements
            ),
        )
        object.__setattr__(
            self,
            "obligations",
            tuple(
                o if isinstance(o, InstrumentObligation) else InstrumentObligation.from_dict(o)
                for o in self.obligations
            ),
        )
        object.__setattr__(
            self,
            "constraints",
            tuple(
                c if isinstance(c, InstrumentConstraint) else InstrumentConstraint.from_dict(c)
                for c in self.constraints
            ),
        )
        object.__setattr__(
            self,
            "optionalities",
            tuple(
                op if isinstance(op, InstrumentOptionality) else InstrumentOptionality.from_dict(op)
                for op in self.optionalities
            ),
        )
        object.__setattr__(
            self,
            "parties",
            tuple(
                p if isinstance(p, PartyReference) else PartyReference.from_dict(p)
                for p in self.parties
            ),
        )
        object.__setattr__(
            self,
            "legs",
            tuple(
                lg if isinstance(lg, InstrumentLeg) else InstrumentLeg.from_dict(lg)
                for lg in self.legs
            ),
        )
        if not isinstance(self.provenance, Mapping):
            raise TypeError("provenance must be a mapping")
        object.__setattr__(
            self,
            "provenance",
            MappingProxyType(dict(sorted(self.provenance.items(), key=lambda kv: str(kv[0])))),
        )
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "effective_date": self.effective_date.isoformat() if self.effective_date is not None else None,
            "maturity_date": self.maturity_date.isoformat() if self.maturity_date is not None else None,
            "currency": self.currency,
            "quantity_definition": (
                self.quantity_definition.to_dict() if self.quantity_definition is not None else None
            ),
            "notional_definition": (
                self.notional_definition.to_dict() if self.notional_definition is not None else None
            ),
            "settlement_definition": (
                self.settlement_definition.to_dict() if self.settlement_definition is not None else None
            ),
            "convention_references": [_encode_conv_ref(r) for r in self.convention_references],
            "calendar_references": [r.to_dict() for r in self.calendar_references],
            "observation_requirements": [r.to_dict() for r in self.observation_requirements],
            "payoff_requirements": [r.to_dict() for r in self.payoff_requirements],
            "cashflow_requirements": [r.to_dict() for r in self.cashflow_requirements],
            "obligations": [o.to_dict() for o in self.obligations],
            "constraints": [c.to_dict() for c in self.constraints],
            "optionalities": [op.to_dict() for op in self.optionalities],
            "parties": [p.to_dict() for p in self.parties],
            "legs": [lg.to_dict() for lg in self.legs],
            "parameters": _encode_value(self.parameters),
        }
        for section_name in (
            "quantity",
            "pricing",
            "delivery",
            "settlement",
            "payment",
            "underlying",
            "optionality",
            "lifecycle",
            "currency_terms",
            "financing",
            "collateral",
            "disruption",
            "termination",
        ):
            sec = getattr(self, section_name)
            if sec is not None:
                payload[section_name] = sec.to_dict() if hasattr(sec, "to_dict") else _encode_value(sec)
        if self.provenance:
            payload["provenance"] = {
                str(k): (v.to_dict() if hasattr(v, "to_dict") else _encode_value(v))
                for k, v in sorted(self.provenance.items(), key=lambda kv: str(kv[0]))
            }
        return payload

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        qd = data.get("quantity_definition")
        nd = data.get("notional_definition")
        sd = data.get("settlement_definition")
        extra_sections: dict[str, Any] = {}
        section_names = (
            "quantity",
            "pricing",
            "delivery",
            "settlement",
            "payment",
            "underlying",
            "optionality",
            "lifecycle",
            "currency_terms",
            "financing",
            "collateral",
            "disruption",
            "termination",
        )
        if any(data.get(name) is not None for name in section_names) or data.get("provenance"):
            from . import terms as terms_mod

            for name in section_names:
                raw = data.get(name)
                if raw is not None:
                    sec_cls = terms_mod._TERM_CLASSES[name]
                    extra_sections[name] = sec_cls.from_dict(raw) if isinstance(raw, Mapping) else raw
            raw_prov = data.get("provenance")
            if raw_prov:
                extra_sections["provenance"] = {
                    str(k): (
                        terms_mod.TermProvenance.from_dict(v)
                        if isinstance(v, Mapping) and "origin" in v
                        else _decode_value(v)
                    )
                    for k, v in raw_prov.items()
                }
        return cls(
            effective_date=_coerce_date(data.get("effective_date"), "effective_date"),
            maturity_date=_coerce_date(data.get("maturity_date"), "maturity_date"),
            currency=data.get("currency"),
            quantity_definition=InstrumentQuantity.from_dict(qd) if qd is not None else None,
            notional_definition=InstrumentNotional.from_dict(nd) if nd is not None else None,
            settlement_definition=SettlementDefinition.from_dict(sd) if sd is not None else None,
            convention_references=tuple(
                _coerce_conv_ref(r) for r in (data.get("convention_references") or ())
            ),
            calendar_references=tuple(
                CalendarReference.from_dict(r) for r in (data.get("calendar_references") or ())
            ),
            observation_requirements=tuple(
                ObservationRequirement.from_dict(r) for r in (data.get("observation_requirements") or ())
            ),
            payoff_requirements=tuple(
                PayoffRequirement.from_dict(r) for r in (data.get("payoff_requirements") or ())
            ),
            cashflow_requirements=tuple(
                CashFlowReference.from_dict(r) for r in (data.get("cashflow_requirements") or ())
            ),
            obligations=tuple(
                InstrumentObligation.from_dict(o) for o in (data.get("obligations") or ())
            ),
            constraints=tuple(
                InstrumentConstraint.from_dict(c) for c in (data.get("constraints") or ())
            ),
            optionalities=tuple(
                InstrumentOptionality.from_dict(op) for op in (data.get("optionalities") or ())
            ),
            parties=tuple(PartyReference.from_dict(p) for p in (data.get("parties") or ())),
            legs=tuple(InstrumentLeg.from_dict(lg) for lg in (data.get("legs") or ())),
            parameters=_decode_value(data.get("parameters") or {}),
            **extra_sections,
        )


# ---------------------------------------------------------------------------
# 3.3. Infrastructure types (contexts imported & re-exported from .context)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentValidationIssue:
    """Structured diagnostic emitted during instrument validation."""

    code: str
    message: str
    severity: ValidationSeverity = ValidationSeverity.ERROR
    field_path: str | None = None
    instrument_id: InstrumentId | None = None
    details: Mapping[str, Any] = field(default_factory=dict)
    # A live cause is local to the process and deliberately excluded from to_dict().
    cause: Exception | None = field(default=None, compare=False, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "code", _text(self.code, "code"))
        object.__setattr__(self, "message", _text(self.message, "message"))
        sev = (
            self.severity
            if isinstance(self.severity, ValidationSeverity)
            else ValidationSeverity(str(self.severity).strip().lower())
        )
        object.__setattr__(self, "severity", sev)
        object.__setattr__(self, "field_path", _opt_text(self.field_path, "field_path"))
        if self.instrument_id is not None:
            object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "details", _freeze_mapping(self.details, "details"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity.value,
            "message": self.message,
            "field_path": self.field_path,
            "instrument_id": str(self.instrument_id) if self.instrument_id is not None else None,
            "details": _encode_value(self.details),
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentValidationResult:
    """Immutable aggregate outcome of validating an instrument definition."""

    is_valid: bool
    issues: tuple[InstrumentValidationIssue, ...] = ()
    instrument_id: InstrumentId | None = None
    checked_at: UTCTimestamp | None = None
    unresolved_dependencies: tuple[InstrumentDependency, ...] = ()
    validation_level: ValidationLevel = ValidationLevel.STRUCTURAL

    def __post_init__(self) -> None:
        issues_tuple = tuple(self.issues)
        if any(not isinstance(i, InstrumentValidationIssue) for i in issues_tuple):
            raise TypeError("issues must contain InstrumentValidationIssue instances")
        object.__setattr__(self, "issues", issues_tuple)
        has_errors = any(i.severity is ValidationSeverity.ERROR for i in issues_tuple)
        if not isinstance(self.is_valid, bool):
            raise TypeError("is_valid must be a bool")
        if self.is_valid and has_errors:
            raise ValueError("InstrumentValidationResult cannot be is_valid=True when ERROR issues exist")
        if self.instrument_id is not None:
            object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "checked_at", _coerce_utc(self.checked_at, "checked_at"))
        unresolved = tuple(self.unresolved_dependencies)
        if any(not isinstance(d, InstrumentDependency) for d in unresolved):
            raise TypeError("Expected unresolved InstrumentDependency records")
        object.__setattr__(self, "unresolved_dependencies", unresolved)
        object.__setattr__(self, "validation_level", ValidationLevel(self.validation_level))

    @property
    def errors(self) -> tuple[InstrumentValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity is ValidationSeverity.ERROR)

    @property
    def warnings(self) -> tuple[InstrumentValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity is ValidationSeverity.WARNING)

    def raise_for_errors(self) -> None:
        if not self.is_valid or self.errors:
            errors = self.errors
            messages = "; ".join(f"[{e.code}] {e.message}" for e in errors)
            error_type = InvalidInstrumentError
            if errors and all(e.code.startswith("MISSING_") for e in errors):
                error_type = IncompleteInstrumentError
            elif errors and all(e.code.startswith(("INCOMPATIBLE_", "CONFLICTING_")) for e in errors):
                error_type = IncompatibleInstrumentError
            cause = next((e.cause for e in errors if e.cause is not None), None)
            raise error_type(
                messages or "Instrument validation failed",
                instrument_id=self.instrument_id,
                field_path=errors[0].field_path if errors else None,
                issues=self.issues,
                context={"validation_level": self.validation_level.value},
            ) from cause


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentMetadata:
    """Immutable provenance and descriptive metadata for an instrument definition."""

    source_type: str | None = None
    provider_id: str | None = None
    description: str = ""
    tags: tuple[str, ...] = ()
    external_references: Mapping[str, str] = field(default_factory=dict)
    created_at: UTCTimestamp | None = None
    attributes: Mapping[str, Any] = field(default_factory=dict)
    display_name: str | None = None
    source_id: str | None = None
    provider_version: str | None = None
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    external_identifiers: Mapping[str, str] = field(default_factory=dict)
    verification_status: VerificationStatus = VerificationStatus.UNKNOWN
    documentation_reference: str | None = None
    verified_by: str | None = None
    verification_reference: str | None = None

    def __post_init__(self) -> None:
        from .metadata import validate_provenance

        for name in ("source_type", "source_id", "provider_id", "provider_version", "display_name",
                     "documentation_reference", "verified_by", "verification_reference"):
            object.__setattr__(self, name, _opt_text(getattr(self, name), name))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        if isinstance(self.tags, (str, bytes)):
            raise TypeError("tags must be an iterable of strings")
        object.__setattr__(self, "tags", tuple(sorted({_text(str(t), "tag") for t in self.tags})))
        object.__setattr__(
            self,
            "external_references",
            _freeze_str_mapping(self.external_references, "external_references"),
        )
        for name in ("created_at", "published_at", "recorded_at"):
            object.__setattr__(self, name, _coerce_utc(getattr(self, name), name))
        for name in ("effective_from", "effective_to"):
            object.__setattr__(self, name, _coerce_date(getattr(self, name), name))
        if self.effective_from and self.effective_to and self.effective_to <= self.effective_from:
            raise InvalidInstrumentError("Metadata effective_from must precede effective_to")
        object.__setattr__(self, "external_identifiers", _freeze_str_mapping(
            self.external_identifiers, "external_identifiers",
        ))
        status = _text(self.verification_status, "verification_status").lower()
        object.__setattr__(self, "verification_status", VerificationStatus(status))
        object.__setattr__(self, "attributes", _freeze_mapping(self.attributes, "attributes"))
        validate_provenance(self)

    def to_dict(self) -> dict[str, Any]:
        data = {
            "source_type": self.source_type,
            "provider_id": self.provider_id,
            "description": self.description,
            "tags": list(self.tags),
            "external_references": dict(self.external_references),
            "created_at": self.created_at.isoformat() if self.created_at is not None else None,
            "attributes": _encode_value(self.attributes),
        }
        # Keep pre-extension canonical payloads and historical fingerprints stable.
        for name in ("display_name", "source_id", "provider_version", "documentation_reference",
                     "verified_by", "verification_reference"):
            if (value := getattr(self, name)) is not None:
                data[name] = value
        for name in ("published_at", "recorded_at", "effective_from", "effective_to"):
            if (value := getattr(self, name)) is not None:
                data[name] = value.isoformat()
        if self.external_identifiers:
            data["external_identifiers"] = dict(self.external_identifiers)
        if self.verification_status is not VerificationStatus.UNKNOWN:
            data["verification_status"] = self.verification_status.value
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            source_type=data.get("source_type"),
            provider_id=data.get("provider_id"),
            description=data.get("description", ""),
            tags=data.get("tags", ()),
            external_references=dict(data.get("external_references") or {}),
            created_at=_coerce_utc(data.get("created_at"), "created_at"),
            attributes=_decode_value(data.get("attributes") or {}),
            display_name=data.get("display_name"),
            source_id=data.get("source_id"),
            provider_version=data.get("provider_version"),
            published_at=data.get("published_at"),
            recorded_at=data.get("recorded_at"),
            effective_from=data.get("effective_from"),
            effective_to=data.get("effective_to"),
            external_identifiers=data.get("external_identifiers", {}),
            verification_status=data.get("verification_status", VerificationStatus.UNKNOWN),
            documentation_reference=data.get("documentation_reference"),
            verified_by=data.get("verified_by"),
            verification_reference=data.get("verification_reference"),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentFingerprint:
    """Typed digest. Legacy wire checksums omit kind and canonicalisation version."""

    digest: str
    algorithm: str = "sha256"
    schema_version: str = INSTRUMENT_SCHEMA_VERSION
    instrument_id: InstrumentId | None = None
    version: InstrumentVersion | None = None
    kind: str | None = None
    canonicalisation_version: str | None = None

    def __post_init__(self) -> None:
        alg = _text(self.algorithm, "algorithm").lower()
        dig = _text(self.digest, "digest").lower()
        if alg == "sha256":
            if len(dig) != 64 or any(ch not in "0123456789abcdef" for ch in dig):
                raise ValueError("sha256 digest must be a 64-character lowercase hexadecimal string")
        object.__setattr__(self, "algorithm", alg)
        object.__setattr__(self, "digest", dig)
        object.__setattr__(self, "schema_version", _text(self.schema_version, "schema_version"))
        if (self.kind is None) != (self.canonicalisation_version is None):
            raise ValueError("Fingerprint kind and canonicalisation version must be supplied together")
        if self.kind is not None:
            object.__setattr__(self, "kind", _text(self.kind, "kind"))
            object.__setattr__(self, "canonicalisation_version", _text(
                self.canonicalisation_version, "canonicalisation_version",
            ))
        if self.instrument_id is not None:
            object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        if self.version is not None:
            object.__setattr__(self, "version", InstrumentVersion(self.version))

    def __str__(self) -> str:
        return self.digest

    def to_dict(self) -> dict[str, Any]:
        data = {
            "algorithm": self.algorithm,
            "digest": self.digest,
            "schema_version": self.schema_version,
            "instrument_id": str(self.instrument_id) if self.instrument_id is not None else None,
            "version": str(self.version) if self.version is not None else None,
        }
        if self.kind is not None:
            data.update(kind=self.kind, canonicalisation_version=self.canonicalisation_version)
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            digest=str(data["digest"]),
            algorithm=str(data.get("algorithm") or "sha256"),
            schema_version=str(data.get("schema_version") or INSTRUMENT_SCHEMA_VERSION),
            kind=data.get("kind"),
            canonicalisation_version=data.get("canonicalisation_version"),
            instrument_id=InstrumentId(str(data["instrument_id"])) if data.get("instrument_id") is not None else None,
            version=InstrumentVersion(str(data["version"])) if data.get("version") is not None else None,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentRevision:
    """Immutable audit record of a versioned revision to an instrument definition."""

    revision_id: str
    instrument_id: InstrumentId
    from_version: InstrumentVersion | None = None
    to_version: InstrumentVersion
    effective_date: date | None = None
    recorded_at: UTCTimestamp | None = None
    reason: str = ""
    previous_fingerprint: InstrumentFingerprint | None = None
    new_fingerprint: InstrumentFingerprint | None = None
    changes: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "revision_id", _text(self.revision_id, "revision_id"))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        if self.from_version is not None:
            object.__setattr__(self, "from_version", InstrumentVersion(self.from_version))
        object.__setattr__(self, "to_version", InstrumentVersion(self.to_version))
        object.__setattr__(self, "effective_date", _coerce_date(self.effective_date, "effective_date"))
        object.__setattr__(self, "recorded_at", _coerce_utc(self.recorded_at, "recorded_at"))
        if not isinstance(self.reason, str):
            raise TypeError("reason must be a string")
        if self.previous_fingerprint is not None and not isinstance(self.previous_fingerprint, InstrumentFingerprint):
            raise TypeError("previous_fingerprint must be an InstrumentFingerprint or None")
        if self.new_fingerprint is not None and not isinstance(self.new_fingerprint, InstrumentFingerprint):
            raise TypeError("new_fingerprint must be an InstrumentFingerprint or None")
        object.__setattr__(self, "changes", _freeze_mapping(self.changes, "changes"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "revision_id": self.revision_id,
            "instrument_id": str(self.instrument_id),
            "from_version": str(self.from_version) if self.from_version is not None else None,
            "to_version": str(self.to_version),
            "effective_date": self.effective_date.isoformat() if self.effective_date is not None else None,
            "recorded_at": self.recorded_at.isoformat() if self.recorded_at is not None else None,
            "reason": self.reason,
            "previous_fingerprint": (
                self.previous_fingerprint.to_dict() if self.previous_fingerprint is not None else None
            ),
            "new_fingerprint": self.new_fingerprint.to_dict() if self.new_fingerprint is not None else None,
            "changes": _encode_value(self.changes),
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentSnapshot:
    """Immutable historical point-in-time snapshot of an instrument definition."""

    snapshot_id: str
    instrument_id: InstrumentId
    version: InstrumentVersion
    as_of: UTCTimestamp
    payload: Mapping[str, Any]
    fingerprint: InstrumentFingerprint | None = None
    effective_date: date | None = None
    captured_at: UTCTimestamp | None = None
    metadata: InstrumentMetadata | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "snapshot_id", _text(self.snapshot_id, "snapshot_id"))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "version", InstrumentVersion(self.version))
        as_of_ts = _coerce_utc(self.as_of, "as_of")
        if as_of_ts is None:
            raise ValueError("as_of is required on InstrumentSnapshot")
        object.__setattr__(self, "as_of", as_of_ts)
        frozen_payload = _freeze_mapping(self.payload, "payload")
        object.__setattr__(self, "payload", frozen_payload)
        if self.fingerprint is None:
            fp = InstrumentFingerprint(
                digest=content_hash(_encode_value(frozen_payload)),
                instrument_id=self.instrument_id,
                version=self.version,
            )
            object.__setattr__(self, "fingerprint", fp)
        elif not isinstance(self.fingerprint, InstrumentFingerprint):
            raise TypeError("fingerprint must be an InstrumentFingerprint or None")
        object.__setattr__(self, "effective_date", _coerce_date(self.effective_date, "effective_date"))
        object.__setattr__(self, "captured_at", _coerce_utc(self.captured_at, "captured_at"))
        if self.metadata is not None and not isinstance(self.metadata, InstrumentMetadata):
            raise TypeError("metadata must be an InstrumentMetadata or None")

    def to_dict(self) -> dict[str, Any]:
        return {
            "snapshot_id": self.snapshot_id,
            "instrument_id": str(self.instrument_id),
            "version": str(self.version),
            "as_of": self.as_of.isoformat(),
            "effective_date": self.effective_date.isoformat() if self.effective_date is not None else None,
            "captured_at": self.captured_at.isoformat() if self.captured_at is not None else None,
            "fingerprint": self.fingerprint.to_dict() if self.fingerprint is not None else None,
            "payload": _encode_value(self.payload),
            "metadata": self.metadata.to_dict() if self.metadata is not None else None,
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentDependencyGraph:
    """Immutable directed dependency graph for an instrument and its components."""

    root_instrument_id: InstrumentId
    dependencies: tuple[InstrumentDependency, ...] = ()
    edges: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "root_instrument_id", InstrumentId(self.root_instrument_id))
        deps = tuple(self.dependencies)
        if any(not isinstance(d, InstrumentDependency) for d in deps):
            raise TypeError("dependencies must contain InstrumentDependency instances")
        object.__setattr__(self, "dependencies", deps)
        cleaned_edges: list[tuple[str, str]] = []
        for src, dst in self.edges:
            cleaned_edges.append((_text(str(src), "edge source"), _text(str(dst), "edge target")))
        if not cleaned_edges and deps:
            root = str(self.root_instrument_id)
            cleaned_edges = sorted({(root, d.target_id) for d in deps})
        else:
            cleaned_edges = sorted(set(cleaned_edges))
        object.__setattr__(self, "edges", tuple(cleaned_edges))

    def targets_of(self, node_id: str) -> tuple[str, ...]:
        key = _text(str(node_id), "node_id")
        return tuple(dst for src, dst in self.edges if src == key)

    def by_type(self, dependency_type: str) -> tuple[InstrumentDependency, ...]:
        key = _text(dependency_type, "dependency_type").lower()
        return tuple(d for d in self.dependencies if d.dependency_type == key)

    def required_dependencies(self) -> tuple[InstrumentDependency, ...]:
        return tuple(d for d in self.dependencies if d.required)

    def has_cycle(self) -> bool:
        adj: dict[str, list[str]] = {}
        nodes: set[str] = set()
        for src, dst in self.edges:
            adj.setdefault(src, []).append(dst)
            nodes.add(src)
            nodes.add(dst)
        state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done

        def _dfs(node: str) -> bool:
            state[node] = 1
            for nxt in adj.get(node, ()):
                st = state.get(nxt, 0)
                if st == 1:
                    return True
                if st == 0 and _dfs(nxt):
                    return True
            state[node] = 2
            return False

        return any(state.get(n, 0) == 0 and _dfs(n) for n in sorted(nodes))


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentCompositionResult:
    """Immutable outcome of composing instruments or legs into a composite instrument."""

    instrument: Any
    component_ids: tuple[InstrumentId, ...] = ()
    weights: tuple[Decimal | Fraction, ...] = ()
    composition_rule: str = "bundle"
    warnings: tuple[str, ...] = ()
    fingerprint: InstrumentFingerprint | None = None

    def __post_init__(self) -> None:
        if self.instrument is None:
            raise ValueError("instrument is required on InstrumentCompositionResult")
        object.__setattr__(self, "component_ids", tuple(InstrumentId(c) for c in self.component_ids))
        weights = tuple(_coerce_ratio(w, "weights item") for w in self.weights)
        object.__setattr__(self, "weights", weights)
        object.__setattr__(self, "composition_rule", _text(self.composition_rule, "composition_rule").lower())
        if isinstance(self.warnings, (str, bytes)):
            raise TypeError("warnings must be a sequence of strings")
        object.__setattr__(self, "warnings", tuple(str(w) for w in self.warnings))
        if self.fingerprint is not None and not isinstance(self.fingerprint, InstrumentFingerprint):
            raise TypeError("fingerprint must be an InstrumentFingerprint or None")


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentNormalisationResult:
    """Immutable outcome of normalising an instrument definition to canonical form."""

    instrument: Any
    original_fingerprint: InstrumentFingerprint
    normalised_fingerprint: InstrumentFingerprint
    applied_steps: tuple[str, ...] = ()
    changed: bool | None = None

    def __post_init__(self) -> None:
        if self.instrument is None:
            raise ValueError("instrument is required on InstrumentNormalisationResult")
        if not isinstance(self.original_fingerprint, InstrumentFingerprint):
            raise TypeError("original_fingerprint must be an InstrumentFingerprint")
        if not isinstance(self.normalised_fingerprint, InstrumentFingerprint):
            raise TypeError("normalised_fingerprint must be an InstrumentFingerprint")
        if isinstance(self.applied_steps, (str, bytes)):
            raise TypeError("applied_steps must be a sequence of step names")
        object.__setattr__(
            self,
            "applied_steps",
            tuple(_text(str(s), "applied_step") for s in self.applied_steps),
        )
        derived_changed = self.original_fingerprint.digest != self.normalised_fingerprint.digest
        object.__setattr__(
            self,
            "changed",
            derived_changed if self.changed is None else bool(self.changed),
        )

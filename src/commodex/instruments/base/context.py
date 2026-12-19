"""Immutable operational contexts and resolver protocols for Commodex instruments (Section 8).

Separates construction, resolution, validation, quantity, exposure, observation,
historical point-in-time, and hypothetical scenario contexts with strict
offline, clock-free, protocol-injected dependency boundaries.

Critical guarantees (Section 8.2):
- Explicit civil ``effective_date`` and timezone-aware UTC ``as_of`` knowledge time.
- Zero reliance on system wall-clock time (never calls ``datetime.now()`` or ``date.today()``).
- Dependency injection via structural protocols (no implicit global registries).
- Offline operation with optional pinned dependency versions for deterministic replay.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction
import math
from types import MappingProxyType
from typing import Any, Protocol, Self, runtime_checkable

from ...core.calendar.provenance import freeze_audit_value
from ...core.calendar.types import UTCTimestamp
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
from .enums import ReferencePolicy, ValidationMode

__all__ = (
    # Shared primitives re-exported by types.py
    "InstrumentVersion",
    "SimulationInput",
    # Dependency-injection resolver protocols
    "SpecificationResolverProtocol",
    "CalendarResolverProtocol",
    "ConventionResolverProtocol",
    "InstrumentResolverProtocol",
    "LifecycleResolverProtocol",
    "ObservationProviderProtocol",
    # Section 8.1 Context hierarchy
    "InstrumentContext",
    "InstrumentConstructionContext",
    "InstrumentResolutionContext",
    "InstrumentValidationContext",
    "InstrumentQuantityContext",
    "InstrumentExposureContext",
    "InstrumentObservationContext",
    "InstrumentHistoricalContext",
    "InstrumentScenarioContext",
)

_FORBIDDEN_CONTEXT_KEYS: frozenset[str] = frozenset(
    {
        "market_price",
        "current_market_price",
        "fair_value",
        "current_fair_value",
        "unrealised_pnl",
        "unrealized_pnl",
        "account_balance",
        "trading_account_balance",
    }
)


# ---------------------------------------------------------------------------
# Internal helpers (clock-free, finite-checked, deeply frozen)
# ---------------------------------------------------------------------------


def _opt_text(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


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


def _check_finite_tree(value: Any, *, path: str = "value", check_forbidden: bool = False) -> None:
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
            ks = str(k)
            if check_forbidden and ks.strip().lower() in _FORBIDDEN_CONTEXT_KEYS:
                raise ValueError(f"Forbidden runtime/market/account attribute {ks!r} at {path!r}")
            _check_finite_tree(v, path=f"{path}.{ks}", check_forbidden=check_forbidden)
        return
    if isinstance(value, (tuple, list, set, frozenset)):
        for i, item in enumerate(value):
            _check_finite_tree(item, path=f"{path}[{i}]", check_forbidden=check_forbidden)


def _freeze_mapping(
    data: Mapping[str, Any] | None,
    name: str,
    *,
    check_forbidden: bool = True,
) -> Mapping[str, Any]:
    if data is None:
        return MappingProxyType({})
    if not isinstance(data, Mapping):
        raise TypeError(f"{name} must be a mapping")
    _check_finite_tree(data, path=name, check_forbidden=check_forbidden)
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


def _coerce_spec_ref(value: SpecificationReference | Mapping[str, Any]) -> SpecificationReference:
    if isinstance(value, SpecificationReference):
        return value
    if isinstance(value, Mapping):
        return SpecificationReference(
            specification_id=SpecificationId(str(value["specification_id"])),
            version=SpecificationVersion(str(value["version"])) if value.get("version") is not None else None,
        )
    raise TypeError("specification_reference must be a SpecificationReference")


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


def _check_resolver(resolver: Any, protocol: type, name: str) -> None:
    if resolver is not None and not isinstance(resolver, protocol):
        raise TypeError(f"{name} must satisfy {protocol.__name__}")


# ---------------------------------------------------------------------------
# Shared primitives (re-exported by types.py)
# ---------------------------------------------------------------------------


class InstrumentVersion(str):
    """Opaque validated version label for an immutable instrument definition."""

    __slots__ = ()

    def __new__(cls, value: str) -> Self:
        return super().__new__(cls, _text(value, "InstrumentVersion"))


@dataclass(frozen=True, slots=True, kw_only=True)
class SimulationInput:
    """Explicitly documented finite floating-point input for numerical simulation only."""

    name: str
    value: float
    unit: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _text(self.name, "name"))
        if isinstance(self.value, bool) or not isinstance(self.value, (int, float)):
            raise TypeError("SimulationInput value must be a finite real float")
        fval = float(self.value)
        if not math.isfinite(fval):
            raise ValueError("SimulationInput value must be finite")
        object.__setattr__(self, "value", fval)
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "value": self.value,
            "unit": self.unit,
            "description": self.description,
        }


# ---------------------------------------------------------------------------
# Dependency-injection resolver protocols (Section 8.1 & 8.2)
# ---------------------------------------------------------------------------


@runtime_checkable
class SpecificationResolverProtocol(Protocol):
    """Protocol for offline resolution of product/instrument specifications."""

    def resolve(
        self,
        reference: Any,
        *,
        effective_date: date | None = None,
        as_of: UTCTimestamp | datetime | None = None,
    ) -> Any: ...


@runtime_checkable
class CalendarResolverProtocol(Protocol):
    """Protocol for offline resolution of Core Calendar definitions."""

    def resolve(
        self,
        calendar_id: str,
        *,
        version: str | None = None,
        effective_date: date | None = None,
        as_of: UTCTimestamp | datetime | None = None,
    ) -> Any: ...


@runtime_checkable
class ConventionResolverProtocol(Protocol):
    """Protocol for offline resolution of Core Convention definitions."""

    def resolve(
        self,
        convention_id: str,
        *,
        version: str | None = None,
        effective_date: date | None = None,
        as_of: UTCTimestamp | datetime | None = None,
    ) -> Any: ...


@runtime_checkable
class InstrumentResolverProtocol(Protocol):
    """Protocol for offline resolution of referenced or component instruments."""

    def resolve(
        self,
        instrument_id: InstrumentId | str,
        *,
        version: str | None = None,
        effective_date: date | None = None,
        as_of: UTCTimestamp | datetime | None = None,
    ) -> Any: ...


@runtime_checkable
class LifecycleResolverProtocol(Protocol):
    """Protocol for offline resolution of instrument lifecycle definitions."""

    def resolve(
        self,
        lifecycle_id: str,
        *,
        version: str | None = None,
        effective_date: date | None = None,
        as_of: UTCTimestamp | datetime | None = None,
    ) -> Any: ...


@runtime_checkable
class ObservationProviderProtocol(Protocol):
    """Protocol for offline resolution of externally supplied benchmark/physical observations."""

    def get_observation(
        self,
        reference_id: str,
        *,
        observation_date: date | None = None,
        as_of: UTCTimestamp | datetime | None = None,
    ) -> Any: ...


# ---------------------------------------------------------------------------
# Section 8.1 — Base & 8 Specialized Contexts
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class InstrumentContext:
    """Base immutable, offline context shared across instrument operations."""

    effective_date: date | None = None
    as_of: UTCTimestamp | None = None
    market_id: str | None = None
    venue_id: str | None = None
    jurisdiction: str | None = None
    currency: str | None = None
    specification_version: SpecificationVersion | None = None
    reference_policy: ReferencePolicy = ReferencePolicy.EFFECTIVE_DATED
    pinned_versions: Mapping[str, str] = field(default_factory=dict)
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "effective_date", _coerce_date(self.effective_date, "effective_date"))
        object.__setattr__(self, "as_of", _coerce_utc(self.as_of, "as_of"))
        object.__setattr__(self, "market_id", _opt_text(self.market_id, "market_id"))
        object.__setattr__(self, "venue_id", _opt_text(self.venue_id, "venue_id"))
        object.__setattr__(self, "jurisdiction", _opt_text(self.jurisdiction, "jurisdiction"))
        cur = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", cur.upper() if cur is not None else None)
        if self.specification_version is not None:
            object.__setattr__(self, "specification_version", SpecificationVersion(self.specification_version))
        rp = (
            self.reference_policy
            if isinstance(self.reference_policy, ReferencePolicy)
            else ReferencePolicy(str(self.reference_policy).strip().lower())
        )
        object.__setattr__(self, "reference_policy", rp)
        object.__setattr__(self, "pinned_versions", _freeze_str_mapping(self.pinned_versions, "pinned_versions"))
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters", check_forbidden=True))

    def get_pinned_version(self, key: str) -> str | None:
        """Return the pinned dependency version for ``key``, if declared."""
        return self.pinned_versions.get(_text(key, "key"))

    def is_known_at_cutoff(
        self,
        *,
        published_at: datetime | UTCTimestamp | None = None,
        recorded_at: datetime | UTCTimestamp | None = None,
    ) -> bool:
        """Return True if a record with ``published_at`` / ``recorded_at`` is visible at ``self.as_of``."""
        if self.as_of is None:
            return True
        cutoff = self.as_of.value
        for ts_raw in (published_at, recorded_at):
            if ts_raw is None:
                continue
            ts = _coerce_utc(ts_raw, "timestamp")
            assert ts is not None
            if ts.value > cutoff:
                return False
        return True


@dataclass(frozen=True, kw_only=True)
class InstrumentConstructionContext(InstrumentContext):
    """Context supplying provenance, resolvers, and defaults during initial instrument creation."""

    specification_reference: SpecificationReference | None = None
    lifecycle_reference: LifecycleReference | None = None
    default_version: InstrumentVersion = InstrumentVersion("1.0.0")
    strict_validation: bool = True
    source_type: str | None = None
    provider_id: str | None = None
    specification_resolver: SpecificationResolverProtocol | None = None
    calendar_resolver: CalendarResolverProtocol | None = None
    convention_resolver: ConventionResolverProtocol | None = None
    instrument_resolver: InstrumentResolverProtocol | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.specification_reference is not None:
            object.__setattr__(self, "specification_reference", _coerce_spec_ref(self.specification_reference))
        object.__setattr__(self, "lifecycle_reference", _coerce_lifecycle_ref(self.lifecycle_reference))
        object.__setattr__(self, "default_version", InstrumentVersion(self.default_version))
        if not isinstance(self.strict_validation, bool):
            raise TypeError("strict_validation must be a bool")
        object.__setattr__(self, "source_type", _opt_text(self.source_type, "source_type"))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        _check_resolver(self.specification_resolver, SpecificationResolverProtocol, "specification_resolver")
        _check_resolver(self.calendar_resolver, CalendarResolverProtocol, "calendar_resolver")
        _check_resolver(self.convention_resolver, ConventionResolverProtocol, "convention_resolver")
        _check_resolver(self.instrument_resolver, InstrumentResolverProtocol, "instrument_resolver")


@dataclass(frozen=True, kw_only=True)
class InstrumentResolutionContext(InstrumentContext):
    """Context for resolving specifications, calendars, conventions, and referenced instruments."""

    specification_resolver: SpecificationResolverProtocol | None = None
    calendar_resolver: CalendarResolverProtocol | None = None
    convention_resolver: ConventionResolverProtocol | None = None
    instrument_resolver: InstrumentResolverProtocol | None = None
    lifecycle_resolver: LifecycleResolverProtocol | None = None
    instrument_id: InstrumentId | None = None
    product_id: ProductId | None = None
    contract_id: ContractId | None = None
    commodity_id: CommodityId | None = None
    provider_ids: tuple[str, ...] = ()
    allow_fallback: bool = False

    def __post_init__(self) -> None:
        super().__post_init__()
        _check_resolver(self.specification_resolver, SpecificationResolverProtocol, "specification_resolver")
        _check_resolver(self.calendar_resolver, CalendarResolverProtocol, "calendar_resolver")
        _check_resolver(self.convention_resolver, ConventionResolverProtocol, "convention_resolver")
        _check_resolver(self.instrument_resolver, InstrumentResolverProtocol, "instrument_resolver")
        _check_resolver(self.lifecycle_resolver, LifecycleResolverProtocol, "lifecycle_resolver")
        if self.instrument_id is not None:
            object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        if self.product_id is not None:
            object.__setattr__(self, "product_id", ProductId(self.product_id))
        if self.contract_id is not None:
            object.__setattr__(self, "contract_id", ContractId(self.contract_id))
        if self.commodity_id is not None:
            object.__setattr__(self, "commodity_id", CommodityId(self.commodity_id))
        if isinstance(self.provider_ids, (str, bytes)):
            raise TypeError("provider_ids must be a sequence of strings")
        object.__setattr__(self, "provider_ids", tuple(_text(str(p), "provider_id") for p in self.provider_ids))
        if not isinstance(self.allow_fallback, bool):
            raise TypeError("allow_fallback must be a bool")

    @property
    def has_core_resolvers(self) -> bool:
        """Return True when specification, calendar, and convention resolvers are all injected."""
        return (
            self.specification_resolver is not None
            and self.calendar_resolver is not None
            and self.convention_resolver is not None
        )

    def require_core_resolvers(self) -> None:
        """Raise ``ValueError`` if any core offline resolver has not been injected."""
        missing = [
            name
            for name, obj in (
                ("specification_resolver", self.specification_resolver),
                ("calendar_resolver", self.calendar_resolver),
                ("convention_resolver", self.convention_resolver),
            )
            if obj is None
        ]
        if missing:
            raise ValueError(f"Missing required injected resolver(s): {', '.join(missing)}")


@dataclass(frozen=True, kw_only=True)
class InstrumentValidationContext(InstrumentContext):
    """Context governing contextual consistency checks and validation strictness."""

    mode: ValidationMode = ValidationMode.COMPLETE
    strict: bool = True
    allow_custom_capabilities: bool = True
    require_lifecycle_reference: bool = False
    require_quantity_definition: bool = False
    require_settlement_definition: bool = False
    specification_resolver: SpecificationResolverProtocol | None = None
    calendar_resolver: CalendarResolverProtocol | None = None
    convention_resolver: ConventionResolverProtocol | None = None
    instrument_resolver: InstrumentResolverProtocol | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        m = self.mode if isinstance(self.mode, ValidationMode) else ValidationMode(str(self.mode).strip().lower())
        object.__setattr__(self, "mode", m)
        for flag_name in (
            "strict",
            "allow_custom_capabilities",
            "require_lifecycle_reference",
            "require_quantity_definition",
            "require_settlement_definition",
        ):
            if not isinstance(getattr(self, flag_name), bool):
                raise TypeError(f"{flag_name} must be a bool")
        _check_resolver(self.specification_resolver, SpecificationResolverProtocol, "specification_resolver")
        _check_resolver(self.calendar_resolver, CalendarResolverProtocol, "calendar_resolver")
        _check_resolver(self.convention_resolver, ConventionResolverProtocol, "convention_resolver")
        _check_resolver(self.instrument_resolver, InstrumentResolverProtocol, "instrument_resolver")


@dataclass(frozen=True, kw_only=True)
class InstrumentQuantityContext(InstrumentContext):
    """Context for resolving contractual quantities over delivery periods and unit policies."""

    delivery_period_start: date | None = None
    delivery_period_end: date | None = None
    calendar_resolver: CalendarResolverProtocol | None = None
    convention_resolver: ConventionResolverProtocol | None = None
    unit_conversion_policy: Any | None = None
    nominated_quantity: Decimal | None = None
    quantity_overrides: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        super().__post_init__()
        ds = _coerce_date(self.delivery_period_start, "delivery_period_start")
        de = _coerce_date(self.delivery_period_end, "delivery_period_end")
        if ds is not None and de is not None and de < ds:
            raise ValueError("delivery_period_end cannot precede delivery_period_start")
        object.__setattr__(self, "delivery_period_start", ds)
        object.__setattr__(self, "delivery_period_end", de)
        _check_resolver(self.calendar_resolver, CalendarResolverProtocol, "calendar_resolver")
        _check_resolver(self.convention_resolver, ConventionResolverProtocol, "convention_resolver")
        nq = _coerce_decimal(self.nominated_quantity, "nominated_quantity")
        if nq is not None and nq < Decimal("0"):
            raise ValueError("nominated_quantity must be non-negative")
        object.__setattr__(self, "nominated_quantity", nq)
        object.__setattr__(
            self,
            "quantity_overrides",
            _freeze_mapping(self.quantity_overrides, "quantity_overrides", check_forbidden=True),
        )


@dataclass(frozen=True, kw_only=True)
class InstrumentExposureContext(InstrumentContext):
    """Context for resolving contractual economic exposure across units, currencies, and components."""

    base_currency: str | None = None
    target_unit: str | None = None
    quantity_context: InstrumentQuantityContext | None = None
    instrument_resolver: InstrumentResolverProtocol | None = None
    fx_rates: Mapping[str, Decimal | Fraction] = field(default_factory=dict)
    decompose_composite: bool = True

    def __post_init__(self) -> None:
        super().__post_init__()
        bc = _opt_text(self.base_currency, "base_currency")
        object.__setattr__(self, "base_currency", bc.upper() if bc is not None else None)
        object.__setattr__(self, "target_unit", _opt_text(self.target_unit, "target_unit"))
        if self.quantity_context is not None and not isinstance(self.quantity_context, InstrumentQuantityContext):
            raise TypeError("quantity_context must be an InstrumentQuantityContext or None")
        _check_resolver(self.instrument_resolver, InstrumentResolverProtocol, "instrument_resolver")
        if not isinstance(self.fx_rates, Mapping):
            raise TypeError("fx_rates must be a mapping of pair -> Decimal/Fraction")
        cleaned_fx: dict[str, Decimal | Fraction] = {}
        for pair, rate in sorted(self.fx_rates.items(), key=lambda kv: str(kv[0])):
            r = _coerce_ratio(rate, f"fx_rates[{pair!r}]")
            if r is None or r <= 0:
                raise ValueError(f"FX rate for {pair!r} must be strictly positive")
            cleaned_fx[_text(str(pair), "fx pair").upper()] = r
        object.__setattr__(self, "fx_rates", MappingProxyType(cleaned_fx))
        if not isinstance(self.decompose_composite, bool):
            raise TypeError("decompose_composite must be a bool")


@dataclass(frozen=True, kw_only=True)
class InstrumentObservationContext(InstrumentContext):
    """Context for resolving required external benchmark, market, or physical observations."""

    observation_start: date | None = None
    observation_end: date | None = None
    observation_provider: ObservationProviderProtocol | None = None
    calendar_resolver: CalendarResolverProtocol | None = None
    include_preliminary: bool = False
    include_corrected: bool = True
    supplied_observations: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        super().__post_init__()
        os = _coerce_date(self.observation_start, "observation_start")
        oe = _coerce_date(self.observation_end, "observation_end")
        if os is not None and oe is not None and oe < os:
            raise ValueError("observation_end cannot precede observation_start")
        object.__setattr__(self, "observation_start", os)
        object.__setattr__(self, "observation_end", oe)
        _check_resolver(self.observation_provider, ObservationProviderProtocol, "observation_provider")
        _check_resolver(self.calendar_resolver, CalendarResolverProtocol, "calendar_resolver")
        if not isinstance(self.include_preliminary, bool):
            raise TypeError("include_preliminary must be a bool")
        if not isinstance(self.include_corrected, bool):
            raise TypeError("include_corrected must be a bool")
        object.__setattr__(
            self,
            "supplied_observations",
            _freeze_mapping(self.supplied_observations, "supplied_observations", check_forbidden=False),
        )


@dataclass(frozen=True, kw_only=True)
class InstrumentHistoricalContext(InstrumentContext):
    """Bi-temporal historical reconstruction context requiring explicit knowledge timestamp ``as_of``.

    Never falls back to the system clock; ensures reconstructed instruments use only
    the specifications, calendars, conventions, and terms known at ``as_of``.
    """

    effective_date: date
    as_of: UTCTimestamp
    specification_resolver: SpecificationResolverProtocol | None = None
    calendar_resolver: CalendarResolverProtocol | None = None
    convention_resolver: ConventionResolverProtocol | None = None
    instrument_resolver: InstrumentResolverProtocol | None = None
    lifecycle_resolver: LifecycleResolverProtocol | None = None
    strict_point_in_time: bool = True

    def __post_init__(self) -> None:
        if self.effective_date is None:
            raise ValueError("InstrumentHistoricalContext requires an explicit effective_date")
        if self.as_of is None:
            raise ValueError("InstrumentHistoricalContext requires an explicit knowledge timestamp as_of")
        super().__post_init__()
        _check_resolver(self.specification_resolver, SpecificationResolverProtocol, "specification_resolver")
        _check_resolver(self.calendar_resolver, CalendarResolverProtocol, "calendar_resolver")
        _check_resolver(self.convention_resolver, ConventionResolverProtocol, "convention_resolver")
        _check_resolver(self.instrument_resolver, InstrumentResolverProtocol, "instrument_resolver")
        _check_resolver(self.lifecycle_resolver, LifecycleResolverProtocol, "lifecycle_resolver")
        if not isinstance(self.strict_point_in_time, bool):
            raise TypeError("strict_point_in_time must be a bool")

    def to_resolution_context(self) -> InstrumentResolutionContext:
        """Project this historical context into a point-in-time :class:`InstrumentResolutionContext`."""
        return InstrumentResolutionContext(
            effective_date=self.effective_date,
            as_of=self.as_of,
            market_id=self.market_id,
            venue_id=self.venue_id,
            jurisdiction=self.jurisdiction,
            currency=self.currency,
            specification_version=self.specification_version,
            reference_policy=self.reference_policy,
            pinned_versions=dict(self.pinned_versions),
            parameters=dict(self.parameters),
            specification_resolver=self.specification_resolver,
            calendar_resolver=self.calendar_resolver,
            convention_resolver=self.convention_resolver,
            instrument_resolver=self.instrument_resolver,
            lifecycle_resolver=self.lifecycle_resolver,
        )


@dataclass(frozen=True, kw_only=True)
class InstrumentScenarioContext(InstrumentContext):
    """Hypothetical contractual analysis context isolated from live contractual records."""

    scenario_id: str
    base_context: InstrumentContext | None = None
    term_overrides: Mapping[str, Any] = field(default_factory=dict)
    observation_overrides: Mapping[str, Any] = field(default_factory=dict)
    simulation_inputs: tuple[SimulationInput, ...] = ()
    description: str = ""
    is_hypothetical: bool = True

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "scenario_id", _text(self.scenario_id, "scenario_id"))
        if self.base_context is not None and not isinstance(self.base_context, InstrumentContext):
            raise TypeError("base_context must be an InstrumentContext or None")
        object.__setattr__(
            self,
            "term_overrides",
            _freeze_mapping(self.term_overrides, "term_overrides", check_forbidden=True),
        )
        object.__setattr__(
            self,
            "observation_overrides",
            _freeze_mapping(self.observation_overrides, "observation_overrides", check_forbidden=False),
        )
        sims = tuple(self.simulation_inputs)
        if any(not isinstance(s, SimulationInput) for s in sims):
            raise TypeError("simulation_inputs must contain SimulationInput instances")
        object.__setattr__(self, "simulation_inputs", sims)
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        if self.is_hypothetical is not True:
            raise ValueError("InstrumentScenarioContext must remain hypothetical (is_hypothetical=True)")

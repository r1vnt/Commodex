"""Portable, reproducible, lossless serialisation for Commodex convention definitions.

Design & security guarantees:
  * Reuses Calendar's temporal/numeric codec conventions (including ``Decimal``,
    ``ZoneInfo``, and DST-ambiguous ``datetime`` envelopes with ``utc``, ``local``,
    ``zone``, ``offset_us``, ``fold``, and ``tz_name``) and Units' canonical
    ``quantity_to_dict`` / ``quantity_from_dict`` numerical representations.
  * Never uses ``pickle``, ``eval``, ``exec``, or arbitrary dynamic imports.
  * Reconstructs dataclasses and enums strictly through a closed package-owned
    allowlist plus explicitly registered codecs (``register_codec``).
  * Rejects arbitrary executable Python functions; custom formulas must use
    :class:`FormulaReference` (registered implementation ID + safe parameters/expression).
  * Separates serialisation ``schema_version`` (SemVer, e.g. ``"1.0.0"``) from
    individual ``convention_version`` labels, with explicit schema migration support.
  * Enforces payload size, nesting-depth, and node-count limits, detects circular
    references and duplicate identifiers, rejects non-finite numbers, distinguishes
    explicit ``None`` (``null``) from omitted optional fields, and supports atomic
    bulk imports with strict pre-insertion validation.
"""

from __future__ import annotations

import csv
import hashlib
import importlib
import io
import json
import math
import re
import types
import zlib
from collections.abc import Callable, Iterable, Mapping
from dataclasses import MISSING, dataclass, field, fields, is_dataclass, replace
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from enum import Enum, StrEnum
from fractions import Fraction
from pathlib import Path
from threading import RLock
from typing import Any, Final
from uuid import UUID
from zoneinfo import ZoneInfo

from ..calendar.enums import ALL_CALENDAR_ENUMS
from ..calendar.provenance import freeze_audit_value
from ..calendar.settlement_calendars import (
    LatePublicationPolicy,
    SettlementAnchorKind,
    SettlementCountingBasis,
    SettlementEventType,
)
from ..calendar.types import CalendarDefinition, CalendarID, CalendarVersion, UTCTimestamp
from ..units.registry import (
    Quantity,
    Unit,
    parse_unit,
    quantity_from_dict,
    quantity_to_dict,
)
from .day_count.registry import DEFAULT_REGISTRY as DEFAULT_DAY_COUNT_REGISTRY
from .day_count.types import DayCountConvention
from .enums import ConventionFamily, OverridePolicy, SourceType
from .protocols import ConventionProviderProtocol, ConventionValidatorProtocol
from .registry import ConventionRegistry, ConventionRegistrySnapshot
from .types import (
    ConventionId,
    ConventionMetadata,
    ConventionReference,
    ConventionSource,
    ConventionSpec,
    ConventionVersion,
    EffectivePeriod,
    MarketConventionProfile as CoreMarketConventionProfile,
)
from .validation import validate_convention

__all__ = [
    "CalendarReference",
    "CircularReferenceError",
    "DuplicateConventionError",
    "FormulaReference",
    "FormulaRegistry",
    "OMITTED",
    "OptionalDependencyError",
    "PayloadLimitError",
    "SCHEMA_VERSION",
    "SUPPORTED_SCHEMA_VERSIONS",
    "SchemaVersionError",
    "SerialisationCodec",
    "SerialisationError",
    "SerialisationLimits",
    "UnknownFieldError",
    "UnknownFieldPolicy",
    "UnsupportedCallableSerialisationError",
    "UnsupportedConventionTypeError",
    "canonicalise",
    "content_hash",
    "convention_hash",
    "conventions_equal",
    "deserialise_convention",
    "deserialise_profile",
    "deserialise_registry",
    "export_conventions",
    "fingerprint",
    "from_bytes",
    "from_csv",
    "from_dict",
    "from_json",
    "from_json_lines",
    "from_jsonl",
    "from_yaml",
    "import_conventions",
    "load_json",
    "load_jsonl",
    "migrate_payload",
    "register_codec",
    "register_migration",
    "save_json",
    "save_jsonl",
    "serialise_convention",
    "serialise_profile",
    "serialise_registry",
    "to_bytes",
    "to_canonical_json",
    "to_csv",
    "to_dict",
    "to_json",
    "to_json_lines",
    "to_jsonl",
    "to_yaml",
    "unregister_codec",
    "validate_payload",
    "validate_schema_version",
]

SCHEMA_VERSION: Final[str] = "1.0.0"
SUPPORTED_SCHEMA_VERSIONS: Final[frozenset[str]] = frozenset({"1.0.0"})
_MIGRATABLE_SCHEMA_VERSIONS: Final[frozenset[str]] = frozenset({"0.9.0", "1.0.0"})
_SEMVER_RE: Final[re.Pattern[str]] = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")

_COMPRESSED_MAGIC: Final[bytes] = b"CDXZ"
_PICKLE_PROTO_MAGICS: Final[tuple[bytes, ...]] = (
    b"\x80\x02",
    b"\x80\x03",
    b"\x80\x04",
    b"\x80\x05",
)

_ENVELOPE_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "schema_version",
        "convention_id",
        "convention_family",
        "convention_version",
        "type",
        "effective_from",
        "effective_to",
        "published_at",
        "required_context",
        "parameters",
        "references",
        "metadata",
        "payload",
        "unknown_fields",
    }
)


# ---------------------------------------------------------------------------
# Exceptions, policies, and limits
# ---------------------------------------------------------------------------


from .exceptions import (
    CircularConventionReferenceError as _ExcCircularConventionReferenceError,
    ConventionSerialisationError as _ExcConventionSerialisationError,
    DuplicateConventionError as _ExcDuplicateConventionError,
    InvalidConventionPayloadError as _ExcInvalidConventionPayloadError,
    UnsupportedConventionTypeError as _ExcUnsupportedConventionTypeError,
    UnsupportedSchemaVersionError as _ExcUnsupportedSchemaVersionError,
)


class SerialisationError(_ExcConventionSerialisationError):
    """Base error for convention serialisation, validation, and reconstruction failures."""


class UnsupportedCallableSerialisationError(SerialisationError, _ExcUnsupportedConventionTypeError):
    """Raised when attempting to serialise an executable Python callable."""


class UnsupportedConventionTypeError(SerialisationError, _ExcUnsupportedConventionTypeError):
    """Raised when encountering an unrecognised or disallowed convention type."""


class SchemaVersionError(SerialisationError, _ExcUnsupportedSchemaVersionError):
    """Raised when a payload declares an invalid or unsupported serialisation schema_version."""


class UnknownFieldError(SerialisationError, _ExcInvalidConventionPayloadError):
    """Raised when unknown fields are present under ``UnknownFieldPolicy.REJECT``."""


class CircularReferenceError(SerialisationError, _ExcCircularConventionReferenceError):
    """Raised when a cyclic object graph is encountered during serialisation."""


class DuplicateConventionError(SerialisationError, _ExcDuplicateConventionError):
    """Raised when duplicate ``(convention_id, convention_version)`` entries are detected."""


class PayloadLimitError(SerialisationError, _ExcInvalidConventionPayloadError):
    """Raised when a payload exceeds configured byte-size, depth, or node-count limits."""


class OptionalDependencyError(SerialisationError):
    """Raised when an optional format (e.g. YAML) requires an uninstalled dependency."""


class UnknownFieldPolicy(StrEnum):
    """How deserialisers respond to unexpected fields in wire payloads."""

    REJECT = "reject"
    IGNORE = "ignore"
    PRESERVE = "preserve"


@dataclass(frozen=True, slots=True)
class SerialisationLimits:
    """Resource bounds guarding against oversized or deeply nested untrusted payloads."""

    max_bytes: int = 16 * 1024 * 1024  # 16 MiB
    max_depth: int = 64
    max_nodes: int = 100_000

    def __post_init__(self) -> None:
        for attr in ("max_bytes", "max_depth", "max_nodes"):
            val = getattr(self, attr)
            if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
                raise ValueError(f"SerialisationLimits.{attr} must be a positive int")


class _OmittedType:
    """Sentinel distinguishing an omitted optional field from explicit ``None`` (``null``)."""

    __slots__ = ()

    def __repr__(self) -> str:
        return "OMITTED"


OMITTED: Final[_OmittedType] = _OmittedType()


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


# ---------------------------------------------------------------------------
# Portable reference types & custom formula/codec registries
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CalendarReference:
    """Portable calendar reference storing canonical calendar identifier and optional version."""

    calendar_id: str
    version: str | None = None

    def __post_init__(self) -> None:
        cid = str(self.calendar_id) if isinstance(self.calendar_id, CalendarID) else self.calendar_id
        object.__setattr__(self, "calendar_id", _text(cid, "calendar_id"))
        object.__setattr__(self, "version", _opt_text(self.version, "version"))


@dataclass(frozen=True, slots=True)
class FormulaReference:
    """Safe, data-only reference to a registered custom pricing or settlement formula."""

    formula_id: str
    parameters: Mapping[str, Any] = field(default_factory=dict)
    expression: str | None = None
    version: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "formula_id", _text(self.formula_id, "formula_id"))
        if not isinstance(self.parameters, Mapping):
            raise TypeError("parameters must be a mapping")
        object.__setattr__(self, "parameters", freeze_audit_value(self.parameters))
        object.__setattr__(self, "expression", _opt_text(self.expression, "expression"))
        object.__setattr__(self, "version", _opt_text(self.version, "version"))


class FormulaRegistry:
    """Explicit allowlist mapping registered ``formula_id`` strings to callables."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._formulas: dict[str, Callable[..., Any]] = {}

    def register(
        self,
        formula_id: str,
        implementation: Callable[..., Any],
        *,
        overwrite: bool = False,
    ) -> None:
        fid = _text(formula_id, "formula_id")
        if not callable(implementation):
            raise TypeError("implementation must be callable")
        with self._lock:
            if not overwrite and fid in self._formulas:
                raise ValueError(f"Duplicate formula_id {fid!r}")
            self._formulas[fid] = implementation

    def get(self, formula_id: str) -> Callable[..., Any]:
        fid = _text(formula_id, "formula_id")
        with self._lock:
            try:
                return self._formulas[fid]
            except KeyError:
                raise KeyError(f"Unregistered formula_id {fid!r}") from None

    def has(self, formula_id: str) -> bool:
        with self._lock:
            return _text(formula_id, "formula_id") in self._formulas


@dataclass(frozen=True, slots=True)
class SerialisationCodec:
    """Explicit allowlisted custom codec for user-defined extension types."""

    codec_id: str
    type_cls: type[Any]
    encoder: Callable[[Any], Mapping[str, Any]]
    decoder: Callable[[Mapping[str, Any]], Any]

    def __post_init__(self) -> None:
        object.__setattr__(self, "codec_id", _text(self.codec_id, "codec_id"))
        if not isinstance(self.type_cls, type):
            raise TypeError("type_cls must be a class")
        if not callable(self.encoder) or not callable(self.decoder):
            raise TypeError("encoder and decoder must be callable")


_CODEC_LOCK = RLock()
_CODECS_BY_ID: dict[str, SerialisationCodec] = {}
_CODECS_BY_TYPE: dict[type[Any], SerialisationCodec] = {}


def register_codec(
    codec_id: str,
    *,
    type_cls: type[Any],
    encoder: Callable[[Any], Mapping[str, Any]],
    decoder: Callable[[Mapping[str, Any]], Any],
    overwrite: bool = False,
) -> SerialisationCodec:
    """Register an allowlisted custom serialisation codec without dynamic imports."""
    codec = SerialisationCodec(
        codec_id=codec_id,
        type_cls=type_cls,
        encoder=encoder,
        decoder=decoder,
    )
    with _CODEC_LOCK:
        if not overwrite and (codec.codec_id in _CODECS_BY_ID or codec.type_cls in _CODECS_BY_TYPE):
            raise ValueError(f"Codec {codec.codec_id!r} or type {codec.type_cls.__name__} already registered")
        if overwrite and codec.codec_id in _CODECS_BY_ID:
            old = _CODECS_BY_ID[codec.codec_id]
            _CODECS_BY_TYPE.pop(old.type_cls, None)
        _CODECS_BY_ID[codec.codec_id] = codec
        _CODECS_BY_TYPE[codec.type_cls] = codec
    return codec


def unregister_codec(codec_id: str) -> None:
    """Remove a previously registered custom serialisation codec."""
    cid = _text(codec_id, "codec_id")
    with _CODEC_LOCK:
        codec = _CODECS_BY_ID.pop(cid, None)
        if codec is None:
            raise KeyError(f"Unknown codec_id {cid!r}")
        _CODECS_BY_TYPE.pop(codec.type_cls, None)


# ---------------------------------------------------------------------------
# Schema version validation & migration registry
# ---------------------------------------------------------------------------

MigrationFn = Callable[[dict[str, Any]], dict[str, Any]]
_MIGRATION_LOCK = RLock()
_MIGRATIONS: dict[tuple[str, str], MigrationFn] = {}


def validate_schema_version(
    version: object,
    *,
    allow_migratable: bool = False,
) -> tuple[int, int, int]:
    """Validate a SemVer serialisation ``schema_version`` string (distinct from convention version)."""
    if not isinstance(version, str):
        raise SchemaVersionError(
            f"schema_version must be a SemVer string (e.g. {SCHEMA_VERSION!r}), got {type(version).__name__}"
        )
    cleaned = version.strip()
    match = _SEMVER_RE.fullmatch(cleaned)
    if match is None:
        raise SchemaVersionError(
            f"Invalid SemVer schema_version {version!r}; expected MAJOR.MINOR.PATCH"
        )
    allowed = _MIGRATABLE_SCHEMA_VERSIONS if allow_migratable else SUPPORTED_SCHEMA_VERSIONS
    if cleaned not in allowed:
        raise SchemaVersionError(
            f"Unsupported schema_version {cleaned!r} (supported: {sorted(allowed)})"
        )
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def _migrate_0_9_to_1_0(payload: dict[str, Any]) -> dict[str, Any]:
    """Built-in migration from legacy 0.9.0 convention envelopes to 1.0.0."""
    migrated = dict(payload)
    if "family" in migrated and "convention_family" not in migrated:
        migrated["convention_family"] = migrated.pop("family")
    if "version" in migrated and "convention_version" not in migrated:
        migrated["convention_version"] = migrated.pop("version")
    migrated.setdefault("type", "convention_spec")
    migrated.setdefault("references", [])
    migrated.setdefault("metadata", {})
    migrated.setdefault("parameters", {})
    migrated.setdefault("effective_from", None)
    migrated.setdefault("effective_to", None)
    migrated["schema_version"] = "1.0.0"
    return migrated


_MIGRATIONS[("0.9.0", "1.0.0")] = _migrate_0_9_to_1_0


def register_migration(
    from_version: str,
    to_version: str,
    migrator: MigrationFn,
    *,
    overwrite: bool = False,
) -> None:
    """Register a deterministic schema migration function between SemVer schema versions."""
    src = _text(from_version, "from_version")
    dst = _text(to_version, "to_version")
    if not _SEMVER_RE.fullmatch(src) or not _SEMVER_RE.fullmatch(dst):
        raise SchemaVersionError("Migration versions must be SemVer MAJOR.MINOR.PATCH strings")
    if not callable(migrator):
        raise TypeError("migrator must be callable")
    with _MIGRATION_LOCK:
        if not overwrite and (src, dst) in _MIGRATIONS:
            raise ValueError(f"Migration {src} -> {dst} already registered")
        _MIGRATIONS[(src, dst)] = migrator


def migrate_payload(
    payload: Mapping[str, Any],
    *,
    target_version: str = SCHEMA_VERSION,
) -> dict[str, Any]:
    """Migrate a serialised convention/registry/profile payload to ``target_version``."""
    if not isinstance(payload, Mapping):
        raise SerialisationError("Expected a mapping payload for migration")
    validate_schema_version(target_version)

    current = dict(payload)
    raw_ver = current.get("schema_version")
    if raw_ver == 1:
        # Handle legacy integer schema_version=1 envelopes cleanly
        raw_ver = "0.9.0"
        current["schema_version"] = raw_ver
    if not isinstance(raw_ver, str) or not _SEMVER_RE.fullmatch(raw_ver.strip()):
        raise SchemaVersionError(f"Cannot migrate payload with invalid schema_version={raw_ver!r}")
    ver = raw_ver.strip()
    if ver == target_version:
        return current

    visited = {ver}
    with _MIGRATION_LOCK:
        migrations = dict(_MIGRATIONS)

    while ver != target_version:
        # Direct edge first, otherwise single-step chain
        if (ver, target_version) in migrations:
            current = dict(migrations[(ver, target_version)](current))
            ver = str(current.get("schema_version", target_version))
        else:
            next_edges = [(dst, fn) for (src, dst), fn in migrations.items() if src == ver and dst not in visited]
            if not next_edges:
                raise SchemaVersionError(
                    f"No schema migration path from {ver!r} to {target_version!r}"
                )
            next_ver, fn = sorted(next_edges, key=lambda kv: kv[0])[0]
            current = dict(fn(current))
            ver = str(current.get("schema_version", next_ver))
        if ver in visited:
            raise SchemaVersionError(f"Cycle detected while migrating schema_version at {ver!r}")
        visited.add(ver)
    return current


# ---------------------------------------------------------------------------
# Closed package-owned allowlist for dataclasses and enums (no arbitrary imports)
# ---------------------------------------------------------------------------

_ALLOWLIST_MODULES: Final[tuple[str, ...]] = (
    "commodex.core.conventions.enums",
    "commodex.core.conventions.types",
    "commodex.core.conventions.base",
    "commodex.core.conventions.settlement",
    "commodex.core.conventions.quotation",
    "commodex.core.conventions.pricing",
    "commodex.core.conventions.delivery",
    "commodex.core.conventions.quantity",
    "commodex.core.conventions.quality",
    "commodex.core.conventions.payment",
    "commodex.core.conventions.contract",
    "commodex.core.conventions.collateral",
    "commodex.core.conventions.trade",
    "commodex.core.conventions.benchmarks",
    "commodex.core.conventions.market_profiles.base",
)

_CALENDAR_ENUM_ALLOWLIST: Final[tuple[type[Enum], ...]] = (
    *ALL_CALENDAR_ENUMS,
    LatePublicationPolicy,
    SettlementAnchorKind,
    SettlementCountingBasis,
    SettlementEventType,
)

_ALLOWLIST_LOCK = RLock()
_DATACLASS_BY_NAME: dict[str, type[Any]] | None = None
_NAME_BY_DATACLASS: dict[type[Any], str] | None = None
_ENUM_BY_NAME: dict[str, type[Enum]] | None = None
_NAME_BY_ENUM: dict[type[Enum], str] | None = None


def _wire_name(cls: type[Any]) -> str:
    mod = cls.__module__
    prefix = "commodex.core.conventions."
    if mod.startswith(prefix):
        return f"{mod[len(prefix) :]}.{cls.__name__}"
    cal_prefix = "commodex.core.calendar."
    if mod.startswith(cal_prefix):
        return f"calendar.{mod[len(cal_prefix) :]}.{cls.__name__}"
    return f"{mod}.{cls.__name__}"


def _ensure_allowlists() -> tuple[
    dict[str, type[Any]],
    dict[type[Any], str],
    dict[str, type[Enum]],
    dict[type[Enum], str],
]:
    global _DATACLASS_BY_NAME, _NAME_BY_DATACLASS, _ENUM_BY_NAME, _NAME_BY_ENUM
    if _DATACLASS_BY_NAME is not None:
        assert _NAME_BY_DATACLASS is not None
        assert _ENUM_BY_NAME is not None
        assert _NAME_BY_ENUM is not None
        return _DATACLASS_BY_NAME, _NAME_BY_DATACLASS, _ENUM_BY_NAME, _NAME_BY_ENUM

    with _ALLOWLIST_LOCK:
        if _DATACLASS_BY_NAME is not None:
            assert _NAME_BY_DATACLASS is not None
            assert _ENUM_BY_NAME is not None
            assert _NAME_BY_ENUM is not None
            return _DATACLASS_BY_NAME, _NAME_BY_DATACLASS, _ENUM_BY_NAME, _NAME_BY_ENUM

        dc_by_name: dict[str, type[Any]] = {}
        name_by_dc: dict[type[Any], str] = {}
        enum_by_name: dict[str, type[Enum]] = {}
        name_by_enum: dict[type[Enum], str] = {}

        def _register_type(obj: Any) -> None:
            if not isinstance(obj, type):
                return
            if issubclass(obj, Enum):
                wname = _wire_name(obj)
                enum_by_name[wname] = obj
                name_by_enum[obj] = wname
            elif is_dataclass(obj) and obj is not DayCountConvention:
                wname = _wire_name(obj)
                dc_by_name[wname] = obj
                name_by_dc[obj] = wname

        for cls in (CalendarReference, FormulaReference):
            _register_type(cls)
        for enum_cls in _CALENDAR_ENUM_ALLOWLIST:
            _register_type(enum_cls)

        for mod_name in _ALLOWLIST_MODULES:
            module = importlib.import_module(mod_name)
            export_names = getattr(module, "__all__", None) or list(vars(module).keys())
            for attr_name in export_names:
                _register_type(getattr(module, attr_name, None))

        _DATACLASS_BY_NAME = dc_by_name
        _NAME_BY_DATACLASS = name_by_dc
        _ENUM_BY_NAME = enum_by_name
        _NAME_BY_ENUM = name_by_enum
        return dc_by_name, name_by_dc, enum_by_name, name_by_enum


# ---------------------------------------------------------------------------
# Calendar-compatible datetime / Decimal / ZoneInfo & Units-compatible Quantity codecs
# ---------------------------------------------------------------------------


def _encode_aware_datetime(value: datetime) -> dict[str, Any]:
    """Encode timezone-aware datetime matching Calendar's lossless fold-preserving envelope."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise SerialisationError(
            "Naive datetime objects are not supported; supply a timezone-aware datetime"
        )
    if not isinstance(value.tzinfo, (timezone, ZoneInfo)):
        raise SerialisationError(
            "Convert custom tzinfo objects to an explicit IANA ZoneInfo or datetime.timezone before serialisation"
        )
    offset = value.utcoffset()
    assert offset is not None
    return {
        "__type__": "datetime",
        "utc": value.astimezone(UTC).isoformat(),
        "local": value.replace(tzinfo=None).isoformat(),
        "zone": getattr(value.tzinfo, "key", None),
        "offset_us": (offset.days * 86400 + offset.seconds) * 1_000_000 + offset.microseconds,
        "fold": value.fold,
        "tz_name": value.tzname(),
    }


def _decode_aware_datetime(data: Mapping[str, Any]) -> datetime:
    """Reconstruct timezone-aware datetime verifying IANA zone, offset, and fold consistency."""
    if "utc" in data and "local" in data:
        zone_key = data.get("zone")
        fold = int(data.get("fold", 0))
        if fold not in (0, 1):
            raise SerialisationError(f"Invalid datetime fold={fold!r}")
        offset_us = int(data["offset_us"])
        expected_offset = timedelta(microseconds=offset_us)
        local_dt = datetime.fromisoformat(str(data["local"]))
        if zone_key is not None:
            tz: Any = ZoneInfo(str(zone_key))
            reconstructed = local_dt.replace(tzinfo=tz, fold=fold)
        else:
            reconstructed = local_dt.replace(tzinfo=timezone(expected_offset), fold=fold)
        if reconstructed.utcoffset() != expected_offset:
            raise SerialisationError(
                f"Timezone offset mismatch while decoding datetime in zone {zone_key!r}: "
                f"expected {expected_offset}, got {reconstructed.utcoffset()}"
            )
        expected_utc = datetime.fromisoformat(str(data["utc"]))
        if reconstructed.astimezone(UTC) != expected_utc.astimezone(UTC):
            raise SerialisationError("Decoded datetime UTC instant contradicts stored 'utc' field")
        return reconstructed

    # Fallback ISO 8601 string form
    raw = str(data["value"])
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise SerialisationError("Decoded datetime is missing timezone information")
    tz_key = data.get("timezone") or data.get("zone")
    if tz_key is not None:
        dt = dt.astimezone(ZoneInfo(str(tz_key)))
    return dt


def _is_raw_callable(value: Any) -> bool:
    return isinstance(
        value,
        (
            types.FunctionType,
            types.MethodType,
            types.BuiltinFunctionType,
            types.BuiltinMethodType,
            types.CodeType,
            types.ModuleType,
        ),
    )


class _Encoder:
    """Stateful encoder enforcing depth, node, and circular-reference limits."""

    __slots__ = ("limits", "omit_unset", "nodes", "active")

    def __init__(self, limits: SerialisationLimits, *, omit_unset: bool = False) -> None:
        self.limits = limits
        self.omit_unset = omit_unset
        self.nodes = 0
        self.active: set[int] = set()

    def encode(self, value: Any, depth: int = 0) -> Any:
        self.nodes += 1
        if self.nodes > self.limits.max_nodes:
            raise PayloadLimitError(
                f"Payload exceeded max_nodes limit ({self.limits.max_nodes})"
            )
        if depth > self.limits.max_depth:
            raise PayloadLimitError(
                f"Payload exceeded max_depth limit ({self.limits.max_depth})"
            )

        if value is OMITTED:
            raise SerialisationError("OMITTED sentinel cannot be serialised as a standalone value")
        if value is None or type(value) is bool:
            return value
        if isinstance(value, Enum):
            _, _, _, name_by_enum = _ensure_allowlists()
            enum_name = name_by_enum.get(type(value))
            if enum_name is None:
                raise UnsupportedConventionTypeError(
                    f"Enum {type(value).__module__}.{type(value).__name__} is not in the serialisation allowlist"
                )
            return {"__type__": "enum", "enum": enum_name, "value": value.value}
        if type(value) is int:
            return value
        if type(value) is float:
            if not math.isfinite(value):
                raise SerialisationError(f"Non-finite float value is forbidden: {value!r}")
            return value
        if isinstance(value, str):
            return str(value)
        if isinstance(value, Decimal):
            if not value.is_finite():
                raise SerialisationError(f"Non-finite Decimal value is forbidden: {value!r}")
            return {"__type__": "Decimal", "value": str(value)}
        if isinstance(value, Fraction):
            return {
                "__type__": "Fraction",
                "numerator": value.numerator,
                "denominator": value.denominator,
            }
        if isinstance(value, UUID):
            return {"__type__": "UUID", "value": str(value)}
        if isinstance(value, ZoneInfo):
            return {"__type__": "ZoneInfo", "value": value.key}
        if isinstance(value, UTCTimestamp):
            return {
                "__type__": "utc_timestamp",
                "value": value.value.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            }
        if type(value) is datetime:
            return _encode_aware_datetime(value)
        if type(value) is date:
            return {"__type__": "date", "value": value.isoformat()}
        if type(value) is time:
            if value.tzinfo is not None:
                raise SerialisationError(
                    "Timezone-aware time objects are not supported; store timezone separately"
                )
            return {"__type__": "time", "value": value.isoformat(), "fold": value.fold}
        if isinstance(value, timedelta):
            return {
                "__type__": "timedelta",
                "days": value.days,
                "seconds": value.seconds,
                "microseconds": value.microseconds,
            }
        if isinstance(value, DayCountConvention):
            return {"__type__": "day_count_ref", "convention_id": str(value.convention_id)}
        if isinstance(value, (CalendarDefinition, CalendarVersion)):
            return {
                "__type__": "calendar_ref",
                "calendar_id": str(value.calendar_id),
                "version": str(
                    getattr(value, "version", None) or getattr(value, "version_id", None)
                ),
            }
        if isinstance(value, CalendarID):
            return {"__type__": "calendar_ref", "calendar_id": str(value), "version": None}
        if isinstance(value, Quantity):
            # Reuse Units' canonical quantity_to_dict representation
            q_dict = quantity_to_dict(value, include_metadata=False)
            return {"__type__": "quantity", **q_dict}
        if isinstance(value, Unit):
            return {"__type__": "unit", "unit": str(value)}

        # Check custom registered codecs before generic container/dataclass handling
        with _CODEC_LOCK:
            custom_codec = _CODECS_BY_TYPE.get(type(value))
        if custom_codec is not None:
            identity = id(value)
            if identity in self.active:
                raise CircularReferenceError(
                    f"Circular reference detected while encoding {type(value).__name__}"
                )
            self.active.add(identity)
            try:
                raw_payload = custom_codec.encoder(value)
                if not isinstance(raw_payload, Mapping):
                    raise SerialisationError(
                        f"Codec {custom_codec.codec_id!r} encoder must return a Mapping"
                    )
                return {
                    "__type__": "codec",
                    "codec_id": custom_codec.codec_id,
                    "data": self.encode(dict(raw_payload), depth + 1),
                }
            finally:
                self.active.remove(identity)

        if _is_raw_callable(value):
            raise UnsupportedCallableSerialisationError(
                f"Refusing to serialise executable callable {value!r}; "
                "use FormulaReference with a registered formula_id instead"
            )

        # Container & dataclass types require cycle tracking
        identity = id(value)
        if identity in self.active:
            raise CircularReferenceError(
                f"Circular reference detected while encoding {type(value).__name__}"
            )
        self.active.add(identity)
        try:
            if isinstance(value, tuple):
                return {
                    "__type__": "tuple",
                    "items": [self.encode(item, depth + 1) for item in value],
                }
            if isinstance(value, list):
                return [self.encode(item, depth + 1) for item in value]
            if isinstance(value, frozenset):
                encoded_items = [self.encode(item, depth + 1) for item in value]
                encoded_items.sort(
                    key=lambda x: json.dumps(
                        x, sort_keys=True, separators=(",", ":"), ensure_ascii=True
                    )
                )
                return {"__type__": "frozenset", "items": encoded_items}
            if isinstance(value, set):
                raise SerialisationError(
                    "Mutable sets are not supported for deterministic serialisation; use frozenset"
                )
            if isinstance(value, Mapping):
                encoded_map: dict[str, Any] = {}
                for k in sorted(value.keys(), key=lambda x: str(x)):
                    if not isinstance(k, str):
                        raise SerialisationError(
                            f"Mapping keys must be strings, got {type(k).__name__}"
                        )
                    v = value[k]
                    if v is OMITTED:
                        continue
                    encoded_map[k] = self.encode(v, depth + 1)
                if "__type__" in encoded_map:
                    return {"__type__": "mapping", "entries": encoded_map}
                return encoded_map
            if is_dataclass(value) and not isinstance(value, type):
                _, name_by_dc, _, _ = _ensure_allowlists()
                dc_name = name_by_dc.get(type(value))
                if dc_name is None:
                    raise UnsupportedConventionTypeError(
                        f"Dataclass {type(value).__module__}.{type(value).__name__} is not in the serialisation allowlist"
                    )
                encoded_fields: dict[str, Any] = {}
                for f in fields(value):
                    if not f.init:
                        continue
                    fval = getattr(value, f.name)
                    if self.omit_unset and f.default is not MISSING and fval == f.default:
                        continue
                    encoded_fields[f.name] = self.encode(fval, depth + 1)
                return {
                    "__type__": "dataclass",
                    "schema_version": SCHEMA_VERSION,
                    "name": dc_name,
                    "fields": encoded_fields,
                }
        finally:
            self.active.remove(identity)

        if callable(value):
            raise UnsupportedCallableSerialisationError(
                f"Refusing to serialise callable object {type(value).__name__}; "
                "use FormulaReference with a registered formula_id instead"
            )
        raise UnsupportedConventionTypeError(
            f"Unsupported type for convention serialisation: {type(value).__name__}"
        )


class _Decoder:
    """Stateful decoder enforcing depth, node limits, and unknown-field policies."""

    __slots__ = (
        "limits",
        "unknown_fields",
        "calendar_registry",
        "formula_registry",
        "nodes",
    )

    def __init__(
        self,
        limits: SerialisationLimits,
        *,
        unknown_fields: UnknownFieldPolicy = UnknownFieldPolicy.REJECT,
        calendar_registry: Any = None,
        formula_registry: FormulaRegistry | None = None,
    ) -> None:
        self.limits = limits
        self.unknown_fields = UnknownFieldPolicy(unknown_fields)
        self.calendar_registry = calendar_registry
        self.formula_registry = formula_registry
        self.nodes = 0

    def decode(self, data: Any, depth: int = 0) -> Any:
        self.nodes += 1
        if self.nodes > self.limits.max_nodes:
            raise PayloadLimitError(
                f"Payload exceeded max_nodes limit ({self.limits.max_nodes})"
            )
        if depth > self.limits.max_depth:
            raise PayloadLimitError(
                f"Payload exceeded max_depth limit ({self.limits.max_depth})"
            )

        if data is None or type(data) is bool or type(data) is int or isinstance(data, str):
            return data
        if type(data) is float:
            if not math.isfinite(data):
                raise SerialisationError(f"Non-finite float value in payload: {data!r}")
            return data
        if isinstance(data, list):
            return [self.decode(item, depth + 1) for item in data]
        if not isinstance(data, Mapping):
            raise SerialisationError(f"Unexpected wire data type: {type(data).__name__}")

        tag = data.get("__type__")
        if tag is None:
            return {str(k): self.decode(v, depth + 1) for k, v in data.items()}

        if tag == "mapping":
            entries = data.get("entries")
            if not isinstance(entries, Mapping):
                raise SerialisationError("Invalid 'mapping' envelope")
            return {str(k): self.decode(v, depth + 1) for k, v in entries.items()}
        if tag in ("Decimal", "decimal"):
            dec = Decimal(str(data["value"]))
            if not dec.is_finite():
                raise SerialisationError(f"Non-finite Decimal value in payload: {data['value']!r}")
            return dec
        if tag in ("Fraction", "fraction"):
            if "numerator" in data and "denominator" in data:
                return Fraction(int(data["numerator"]), int(data["denominator"]))
            return Fraction(str(data["value"]))
        if tag in ("UUID", "uuid"):
            return UUID(str(data["value"]))
        if tag in ("ZoneInfo", "zoneinfo"):
            key = data["value"] if "value" in data else data["key"]
            return ZoneInfo(str(key))
        if tag == "date":
            return date.fromisoformat(str(data["value"]))
        if tag == "time":
            t = time.fromisoformat(str(data["value"]))
            fold = int(data.get("fold", 0))
            return t.replace(fold=fold) if fold else t
        if tag == "utc_timestamp":
            raw = str(data["value"])
            if raw.endswith("Z"):
                raw = raw[:-1] + "+00:00"
            return UTCTimestamp(datetime.fromisoformat(raw))
        if tag == "datetime":
            return _decode_aware_datetime(data)
        if tag == "timedelta":
            return timedelta(
                days=int(data["days"]),
                seconds=int(data["seconds"]),
                microseconds=int(data["microseconds"]),
            )
        if tag == "tuple":
            items = data.get("items")
            if not isinstance(items, list):
                raise SerialisationError("Invalid 'tuple' envelope")
            return tuple(self.decode(item, depth + 1) for item in items)
        if tag == "frozenset":
            items = data.get("items")
            if not isinstance(items, list):
                raise SerialisationError("Invalid 'frozenset' envelope")
            return frozenset(self.decode(item, depth + 1) for item in items)
        if tag == "enum":
            _, _, enum_by_name, _ = _ensure_allowlists()
            enum_name = str(data.get("enum", ""))
            enum_cls = enum_by_name.get(enum_name)
            if enum_cls is None:
                raise UnsupportedConventionTypeError(
                    f"Unrecognised or disallowed enum wire name: {enum_name!r}"
                )
            return enum_cls(data["value"])
        if tag == "day_count_ref":
            return DEFAULT_DAY_COUNT_REGISTRY.get(str(data["convention_id"]))
        if tag == "calendar_ref":
            ref = CalendarReference(
                calendar_id=str(data["calendar_id"]),
                version=data.get("version"),
            )
            if self.calendar_registry is not None:
                return self.calendar_registry.get_calendar(ref.calendar_id, version=ref.version)
            return ref
        if tag == "unit":
            return parse_unit(str(data["unit"]))
        if tag == "quantity":
            # Reuse Units' canonical quantity_from_dict (exact Decimal magnitude!)
            if "m" in data and "u" in data:
                return quantity_from_dict(
                    {"m": str(data["m"]), "u": str(data["u"])}, as_decimal=True
                )
            mag = self.decode(data["magnitude"], depth + 1)
            return quantity_from_dict({"m": str(mag), "u": str(data["unit"])}, as_decimal=True)
        if tag == "codec":
            cid = str(data.get("codec_id", ""))
            with _CODEC_LOCK:
                codec = _CODECS_BY_ID.get(cid)
            if codec is None:
                raise UnsupportedConventionTypeError(f"Unregistered custom codec_id: {cid!r}")
            decoded_data = self.decode(data.get("data"), depth + 1)
            if not isinstance(decoded_data, Mapping):
                raise SerialisationError(f"Invalid payload for codec {cid!r}")
            return codec.decoder(decoded_data)
        if tag == "dataclass":
            validate_schema_version(data.get("schema_version"))
            dc_by_name, _, _, _ = _ensure_allowlists()
            dc_name = str(data.get("name", ""))
            dc_cls = dc_by_name.get(dc_name)
            if dc_cls is None:
                raise UnsupportedConventionTypeError(
                    f"Unrecognised or disallowed dataclass wire name: {dc_name!r}"
                )
            raw_fields = data.get("fields")
            if not isinstance(raw_fields, Mapping):
                raise SerialisationError("Dataclass envelope 'fields' must be a mapping")

            allowed_fields = {f.name: f for f in fields(dc_cls) if f.init}
            unknown = sorted(set(raw_fields.keys()) - set(allowed_fields.keys()))
            if unknown and self.unknown_fields is UnknownFieldPolicy.REJECT:
                raise UnknownFieldError(
                    f"Unknown fields {unknown} for dataclass {dc_name!r}"
                )

            # Distinguish explicit null from omitted keys: only pass present keys.
            kwargs: dict[str, Any] = {}
            preserved_unknown: dict[str, Any] = {}
            for fname, fval in raw_fields.items():
                if fname in allowed_fields:
                    kwargs[fname] = self.decode(fval, depth + 1)
                elif self.unknown_fields is UnknownFieldPolicy.PRESERVE:
                    preserved_unknown[fname] = self.decode(fval, depth + 1)

            if preserved_unknown and "parameters" in allowed_fields:
                existing_params = dict(kwargs.get("parameters") or {})
                existing_params.setdefault("__unknown_fields__", preserved_unknown)
                kwargs["parameters"] = existing_params

            for fname, fmeta in allowed_fields.items():
                if (
                    fname not in kwargs
                    and fmeta.default is MISSING
                    and fmeta.default_factory is MISSING
                ):
                    raise SerialisationError(
                        f"Missing required field {fname!r} for dataclass {dc_name!r}"
                    )

            obj = dc_cls(**kwargs)
            if isinstance(obj, FormulaReference) and self.formula_registry is not None:
                if not self.formula_registry.has(obj.formula_id):
                    raise SerialisationError(
                        f"FormulaReference {obj.formula_id!r} is not registered in formula_registry"
                    )
            return obj

        raise UnsupportedConventionTypeError(f"Unsupported wire __type__ tag: {tag!r}")


# ---------------------------------------------------------------------------
# Low-level format functions (1.1 & 1.3)
# ---------------------------------------------------------------------------


def _check_byte_limit(raw_bytes: bytes, limits: SerialisationLimits) -> None:
    if len(raw_bytes) > limits.max_bytes:
        raise PayloadLimitError(
            f"Payload size ({len(raw_bytes)} bytes) exceeds max_bytes limit ({limits.max_bytes})"
        )


def to_dict(
    obj: Any,
    *,
    omit_unset: bool = False,
    limits: SerialisationLimits | None = None,
) -> Any:
    """Serialise any supported convention object into a lossless Python dictionary."""
    lim = limits or SerialisationLimits()
    return _Encoder(lim, omit_unset=omit_unset).encode(obj)


def from_dict(
    data: Any,
    *,
    unknown_fields: UnknownFieldPolicy | str = UnknownFieldPolicy.REJECT,
    limits: SerialisationLimits | None = None,
    calendar_registry: Any = None,
    formula_registry: FormulaRegistry | None = None,
) -> Any:
    """Reconstruct a convention object losslessly from a Python dictionary."""
    lim = limits or SerialisationLimits()
    return _Decoder(
        lim,
        unknown_fields=UnknownFieldPolicy(unknown_fields),
        calendar_registry=calendar_registry,
        formula_registry=formula_registry,
    ).decode(data)


def canonicalise(
    obj: Any,
    *,
    limits: SerialisationLimits | None = None,
) -> str:
    """Produce deterministic canonical JSON for hashing, signing, and equality checks."""
    lim = limits or SerialisationLimits()
    encoded = (
        obj
        if isinstance(obj, Mapping)
        and "schema_version" in obj
        and "__type__" not in obj
        and all(isinstance(k, str) for k in obj)
        and False
        else _Encoder(lim, omit_unset=False).encode(obj)
    )
    text = json.dumps(encoded, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    _check_byte_limit(text.encode("utf-8"), lim)
    return text


to_canonical_json = canonicalise


def content_hash(
    obj: Any,
    *,
    limits: SerialisationLimits | None = None,
) -> str:
    """Return the 64-character lowercase SHA-256 hex digest of ``canonicalise(obj)``."""
    return hashlib.sha256(canonicalise(obj, limits=limits).encode("utf-8")).hexdigest()


convention_hash = content_hash


def fingerprint(
    obj: Any,
    *,
    limits: SerialisationLimits | None = None,
) -> str:
    """Return an algorithm-prefixed SHA-256 content fingerprint (``sha256:<hex>``)."""
    return f"sha256:{content_hash(obj, limits=limits)}"


def conventions_equal(a: Any, b: Any, *, limits: SerialisationLimits | None = None) -> bool:
    """Return True iff ``a`` and ``b`` have identical canonical representations."""
    return canonicalise(a, limits=limits) == canonicalise(b, limits=limits)


def to_json(
    obj: Any,
    *,
    indent: int | None = 2,
    omit_unset: bool = False,
    limits: SerialisationLimits | None = None,
) -> str:
    """Serialise a convention object to UTF-8 JSON text."""
    lim = limits or SerialisationLimits()
    encoded = _Encoder(lim, omit_unset=omit_unset).encode(obj)
    text = json.dumps(encoded, indent=indent, sort_keys=True, ensure_ascii=False)
    _check_byte_limit(text.encode("utf-8"), lim)
    return text


def from_json(
    text: str,
    *,
    unknown_fields: UnknownFieldPolicy | str = UnknownFieldPolicy.REJECT,
    limits: SerialisationLimits | None = None,
    calendar_registry: Any = None,
    formula_registry: FormulaRegistry | None = None,
) -> Any:
    """Reconstruct a convention object from JSON text."""
    if not isinstance(text, str):
        raise TypeError("text must be a str")
    lim = limits or SerialisationLimits()
    _check_byte_limit(text.encode("utf-8"), lim)
    try:
        data = json.loads(
            text,
            parse_constant=lambda c: (_ for _ in ()).throw(
                SerialisationError(f"Non-finite JSON constant {c!r} is forbidden")
            ),
        )
    except json.JSONDecodeError as exc:
        raise SerialisationError(f"Invalid JSON input: {exc}") from exc
    return from_dict(
        data,
        unknown_fields=unknown_fields,
        limits=lim,
        calendar_registry=calendar_registry,
        formula_registry=formula_registry,
    )


def save_json(obj: Any, path: Path | str, *, indent: int | None = 2) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(to_json(obj, indent=indent) + "\n", encoding="utf-8")
    return target


def load_json(
    path: Path | str,
    *,
    unknown_fields: UnknownFieldPolicy | str = UnknownFieldPolicy.REJECT,
    limits: SerialisationLimits | None = None,
    calendar_registry: Any = None,
    formula_registry: FormulaRegistry | None = None,
) -> Any:
    src = Path(path)
    if not src.is_file():
        raise SerialisationError(f"JSON file does not exist: {src}")
    return from_json(
        src.read_text(encoding="utf-8"),
        unknown_fields=unknown_fields,
        limits=limits,
        calendar_registry=calendar_registry,
        formula_registry=formula_registry,
    )


def to_json_lines(
    items: Iterable[Any],
    *,
    limits: SerialisationLimits | None = None,
) -> str:
    """Serialise bulk convention objects to JSON Lines (NDJSON)."""
    lim = limits or SerialisationLimits()
    lines = [canonicalise(item, limits=lim) for item in items]
    text = "\n".join(lines) + ("\n" if lines else "")
    _check_byte_limit(text.encode("utf-8"), lim)
    return text


to_jsonl = to_json_lines


def from_json_lines(
    text: str,
    *,
    unknown_fields: UnknownFieldPolicy | str = UnknownFieldPolicy.REJECT,
    limits: SerialisationLimits | None = None,
    calendar_registry: Any = None,
    formula_registry: FormulaRegistry | None = None,
) -> tuple[Any, ...]:
    """Reconstruct a tuple of convention objects from JSON Lines (NDJSON)."""
    if not isinstance(text, str):
        raise TypeError("text must be a str")
    lim = limits or SerialisationLimits()
    _check_byte_limit(text.encode("utf-8"), lim)
    results: list[Any] = []
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            results.append(
                from_json(
                    stripped,
                    unknown_fields=unknown_fields,
                    limits=lim,
                    calendar_registry=calendar_registry,
                    formula_registry=formula_registry,
                )
            )
        except SerialisationError as exc:
            raise SerialisationError(f"JSON Lines row {line_no}: {exc}") from exc
    return tuple(results)


from_jsonl = from_json_lines


def save_jsonl(items: Iterable[Any], path: Path | str) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(to_json_lines(items), encoding="utf-8")
    return target


def load_jsonl(
    path: Path | str,
    *,
    unknown_fields: UnknownFieldPolicy | str = UnknownFieldPolicy.REJECT,
    limits: SerialisationLimits | None = None,
    calendar_registry: Any = None,
    formula_registry: FormulaRegistry | None = None,
) -> tuple[Any, ...]:
    src = Path(path)
    if not src.is_file():
        raise SerialisationError(f"JSONL file does not exist: {src}")
    return from_json_lines(
        src.read_text(encoding="utf-8"),
        unknown_fields=unknown_fields,
        limits=limits,
        calendar_registry=calendar_registry,
        formula_registry=formula_registry,
    )


def to_bytes(
    obj: Any,
    *,
    compress: bool = False,
    limits: SerialisationLimits | None = None,
) -> bytes:
    """Serialise a convention object into portable UTF-8 canonical JSON bytes (never pickle)."""
    lim = limits or SerialisationLimits()
    raw = canonicalise(obj, limits=lim).encode("utf-8")
    if compress:
        return _COMPRESSED_MAGIC + zlib.compress(raw, level=6)
    return raw


def from_bytes(
    payload: bytes | bytearray | memoryview,
    *,
    unknown_fields: UnknownFieldPolicy | str = UnknownFieldPolicy.REJECT,
    limits: SerialisationLimits | None = None,
    calendar_registry: Any = None,
    formula_registry: FormulaRegistry | None = None,
) -> Any:
    """Reconstruct a convention object from UTF-8 or compressed bytes (rejects pickle)."""
    if not isinstance(payload, (bytes, bytearray, memoryview)):
        raise TypeError("payload must be bytes-like")
    lim = limits or SerialisationLimits()
    raw = bytes(payload)
    _check_byte_limit(raw, lim)
    if any(raw.startswith(magic) for magic in _PICKLE_PROTO_MAGICS):
        raise SerialisationError("Refusing to deserialise untrusted pickle payload")
    if raw.startswith(_COMPRESSED_MAGIC):
        try:
            raw = zlib.decompress(raw[len(_COMPRESSED_MAGIC) :])
        except zlib.error as exc:
            raise SerialisationError(f"Corrupt compressed bytes payload: {exc}") from exc
        _check_byte_limit(raw, lim)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SerialisationError(f"Payload is not valid UTF-8 JSON bytes: {exc}") from exc
    return from_json(
        text,
        unknown_fields=unknown_fields,
        limits=lim,
        calendar_registry=calendar_registry,
        formula_registry=formula_registry,
    )


def to_yaml(
    obj: Any,
    *,
    omit_unset: bool = False,
    limits: SerialisationLimits | None = None,
) -> str:
    """Serialise a convention object to safe YAML (requires optional PyYAML dependency)."""
    try:
        import yaml  # type: ignore[import-not-found]
    except ImportError as exc:
        raise OptionalDependencyError(
            "YAML serialisation requires optional dependency 'PyYAML' (pip install pyyaml)"
        ) from exc
    lim = limits or SerialisationLimits()
    encoded = _Encoder(lim, omit_unset=omit_unset).encode(obj)
    return str(yaml.safe_dump(encoded, sort_keys=True, allow_unicode=True))


def from_yaml(
    text: str,
    *,
    unknown_fields: UnknownFieldPolicy | str = UnknownFieldPolicy.REJECT,
    limits: SerialisationLimits | None = None,
    calendar_registry: Any = None,
    formula_registry: FormulaRegistry | None = None,
) -> Any:
    """Reconstruct a convention object from safe YAML (requires optional PyYAML dependency)."""
    if not isinstance(text, str):
        raise TypeError("text must be a str")
    try:
        import yaml  # type: ignore[import-not-found]
    except ImportError as exc:
        raise OptionalDependencyError(
            "YAML deserialisation requires optional dependency 'PyYAML' (pip install pyyaml)"
        ) from exc
    lim = limits or SerialisationLimits()
    _check_byte_limit(text.encode("utf-8"), lim)
    try:
        data = yaml.safe_load(text)
    except Exception as exc:  # pragma: no cover - PyYAML error
        raise SerialisationError(f"Invalid YAML input: {exc}") from exc
    return from_dict(
        data,
        unknown_fields=unknown_fields,
        limits=lim,
        calendar_registry=calendar_registry,
        formula_registry=formula_registry,
    )


# ---------------------------------------------------------------------------
# Flat CSV serialisation (flat ConventionSpec definitions only)
# ---------------------------------------------------------------------------

_FLAT_CSV_BASE_COLS: Final[tuple[str, ...]] = (
    "convention_id",
    "family",
    "version",
    "effective_from",
    "effective_to",
    "published_at",
    "required_context",
    "description",
)


def _encode_csv_scalar(value: Any, key: str) -> str:
    if value is None:
        return ""
    if type(value) is bool:
        return f"bool:{'true' if value else 'false'}"
    if type(value) is int:
        return f"int:{value}"
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise SerialisationError(f"Non-finite Decimal in parameter {key!r}")
        return f"decimal:{value}"
    if isinstance(value, str):
        return f"str:{value}"
    if type(value) is date:
        return f"date:{value.isoformat()}"
    raise SerialisationError(
        f"CSV serialisation supports flat scalar parameters only; "
        f"parameter {key!r} has nested/unsupported type {type(value).__name__}"
    )


def _decode_csv_scalar(raw: str) -> Any:
    if raw == "":
        return None
    if raw.startswith("bool:"):
        return raw[5:] == "true"
    if raw.startswith("int:"):
        return int(raw[4:])
    if raw.startswith("decimal:"):
        return Decimal(raw[8:])
    if raw.startswith("date:"):
        return date.fromisoformat(raw[5:])
    if raw.startswith("str:"):
        return raw[4:]
    return raw


def to_csv(specs: Iterable[ConventionSpec]) -> str:
    """Serialise flat :class:`ConventionSpec` definitions to CSV (rejects nested structures)."""
    spec_list = list(specs)
    param_keys: set[str] = set()
    for spec in spec_list:
        if not isinstance(spec, ConventionSpec):
            raise SerialisationError(
                f"CSV serialisation supports flat ConventionSpec definitions only, got {type(spec).__name__}"
            )
        for k, v in spec.parameters.items():
            _encode_csv_scalar(v, k)
            param_keys.add(k)

    sorted_params = sorted(param_keys)
    headers = [*_FLAT_CSV_BASE_COLS, *(f"param.{k}" for k in sorted_params)]

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=headers, lineterminator="\n")
    writer.writeheader()
    for spec in spec_list:
        row: dict[str, str] = {
            "convention_id": str(spec.convention_id),
            "family": spec.family.value,
            "version": str(spec.version),
            "effective_from": spec.effective_period.start.isoformat()
            if spec.effective_period.start is not None
            else "",
            "effective_to": spec.effective_period.end.isoformat()
            if spec.effective_period.end is not None
            else "",
            "published_at": spec.published_at.astimezone(UTC).isoformat().replace("+00:00", "Z")
            if spec.published_at is not None
            else "",
            "required_context": ";".join(sorted(spec.required_context)),
            "description": spec.metadata.description,
        }
        for k in sorted_params:
            row[f"param.{k}"] = (
                _encode_csv_scalar(spec.parameters[k], k) if k in spec.parameters else ""
            )
        writer.writerow(row)
    return buf.getvalue()


def from_csv(text: str) -> tuple[ConventionSpec, ...]:
    """Reconstruct flat :class:`ConventionSpec` records from typed CSV text."""
    if not isinstance(text, str):
        raise TypeError("text must be a str")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise SerialisationError("CSV input has no header row")

    specs: list[ConventionSpec] = []
    for row in reader:
        if not any((v or "").strip() for v in row.values()):
            continue
        params: dict[str, Any] = {}
        for col, raw_val in row.items():
            if col and col.startswith("param.") and raw_val not in (None, ""):
                params[col[len("param.") :]] = _decode_csv_scalar(raw_val)

        start = date.fromisoformat(row["effective_from"]) if row.get("effective_from") else None
        end = date.fromisoformat(row["effective_to"]) if row.get("effective_to") else None
        pub_raw = row.get("published_at") or ""
        pub_dt = (
            datetime.fromisoformat(pub_raw[:-1] + "+00:00" if pub_raw.endswith("Z") else pub_raw)
            if pub_raw
            else None
        )
        req_raw = row.get("required_context") or ""
        req_ctx = frozenset(p.strip() for p in req_raw.split(";") if p.strip())

        specs.append(
            ConventionSpec(
                convention_id=ConventionId(row["convention_id"]),
                family=ConventionFamily(row["family"]),
                version=ConventionVersion(row.get("version") or "1"),
                parameters=params,
                effective_period=EffectivePeriod(start=start, end=end),
                published_at=pub_dt,
                required_context=req_ctx,
                metadata=ConventionMetadata(description=row.get("description") or ""),
            )
        )
    return tuple(specs)


# ---------------------------------------------------------------------------
# Portable Convention Envelope (1.4), Registry, Profile, Validation & Bulk I/O (1.3 & 1.5)
# ---------------------------------------------------------------------------


def _infer_family(obj: Any) -> str:
    if hasattr(obj, "family"):
        fam = obj.family
        return fam.value if isinstance(fam, Enum) else str(fam)
    mod = type(obj).__module__
    for fam in ConventionFamily:
        if f".{fam.value}" in mod or (fam is ConventionFamily.BENCHMARK and ".benchmarks" in mod):
            return fam.value
    raise UnsupportedConventionTypeError(
        f"Cannot infer convention_family for {type(obj).__name__}"
    )


def serialise_convention(
    convention: Any,
    *,
    discriminator: str | None = None,
    references: Iterable[ConventionReference | CalendarReference] = (),
    source_type: SourceType | str | None = None,
    provider_id: str | None = None,
    limits: SerialisationLimits | None = None,
) -> dict[str, Any]:
    """Serialise a :class:`ConventionSpec` or typed convention into the portable Section 1.4 envelope."""
    lim = limits or SerialisationLimits()
    encoder = _Encoder(lim, omit_unset=False)

    if isinstance(convention, ConventionSpec):
        conv_id = str(convention.convention_id)
        conv_family = convention.family.value
        conv_version = str(convention.version)
        eff_from = (
            convention.effective_period.start.isoformat()
            if convention.effective_period.start is not None
            else None
        )
        eff_to = (
            convention.effective_period.end.isoformat()
            if convention.effective_period.end is not None
            else None
        )
        pub_at = (
            convention.published_at.astimezone(UTC).isoformat().replace("+00:00", "Z")
            if convention.published_at is not None
            else None
        )
        type_disc = discriminator or "convention_spec"
        params = encoder.encode(dict(convention.parameters))
        meta_dict: dict[str, Any] = {
            "description": convention.metadata.description,
            "sources": [
                {
                    "provider": s.provider,
                    "source_id": s.source_id,
                    "url": s.url,
                    "retrieved_at": s.retrieved_at.astimezone(UTC)
                    .isoformat()
                    .replace("+00:00", "Z")
                    if s.retrieved_at is not None
                    else None,
                }
                for s in convention.metadata.sources
            ],
        }
        if source_type is not None:
            meta_dict["source_type"] = SourceType(source_type).value
        if provider_id is not None:
            meta_dict["provider_id"] = _text(provider_id, "provider_id")
        elif convention.metadata.sources:
            meta_dict.setdefault("provider_id", convention.metadata.sources[0].provider)

        envelope: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "convention_id": conv_id,
            "convention_family": conv_family,
            "convention_version": conv_version,
            "type": type_disc,
            "effective_from": eff_from,
            "effective_to": eff_to,
            "published_at": pub_at,
            "required_context": sorted(convention.required_context),
            "parameters": params,
            "references": [encoder.encode(r) for r in references],
            "metadata": meta_dict,
        }
        return envelope

    if is_dataclass(convention) and not isinstance(convention, type):
        _, name_by_dc, _, _ = _ensure_allowlists()
        dc_name = name_by_dc.get(type(convention))
        if dc_name is None:
            raise UnsupportedConventionTypeError(
                f"Convention type {type(convention).__name__} is not in the serialisation allowlist"
            )
        conv_id = str(getattr(convention, "convention_id"))
        conv_version = str(getattr(convention, "version", "1"))
        conv_family = _infer_family(convention)
        eff_period = getattr(convention, "effective_period", EffectivePeriod())
        eff_from = eff_period.start.isoformat() if eff_period.start is not None else None
        eff_to = eff_period.end.isoformat() if eff_period.end is not None else None
        raw_meta = getattr(convention, "metadata", ConventionMetadata())
        meta_dict = {
            "description": raw_meta.description,
            "sources": [
                {
                    "provider": s.provider,
                    "source_id": s.source_id,
                    "url": s.url,
                    "retrieved_at": s.retrieved_at.astimezone(UTC)
                    .isoformat()
                    .replace("+00:00", "Z")
                    if s.retrieved_at is not None
                    else None,
                }
                for s in raw_meta.sources
            ],
        }
        if source_type is not None:
            meta_dict["source_type"] = SourceType(source_type).value
        if provider_id is not None:
            meta_dict["provider_id"] = _text(provider_id, "provider_id")

        return {
            "schema_version": SCHEMA_VERSION,
            "convention_id": conv_id,
            "convention_family": conv_family,
            "convention_version": conv_version,
            "type": discriminator or dc_name,
            "effective_from": eff_from,
            "effective_to": eff_to,
            "parameters": encoder.encode(dict(getattr(convention, "parameters", {}))),
            "references": [encoder.encode(r) for r in references],
            "metadata": meta_dict,
            "payload": encoder.encode(convention),
        }

    raise UnsupportedConventionTypeError(
        f"Expected ConventionSpec or registered convention dataclass, got {type(convention).__name__}"
    )


def deserialise_convention(
    payload: Mapping[str, Any] | str | bytes,
    *,
    unknown_fields: UnknownFieldPolicy | str = UnknownFieldPolicy.REJECT,
    migrate: bool = True,
    limits: SerialisationLimits | None = None,
    calendar_registry: Any = None,
    formula_registry: FormulaRegistry | None = None,
) -> Any:
    """Reconstruct a :class:`ConventionSpec` or typed domain convention from a Section 1.4 envelope."""
    lim = limits or SerialisationLimits()
    policy = UnknownFieldPolicy(unknown_fields)

    if isinstance(payload, (bytes, bytearray, memoryview)):
        data = from_bytes(payload, unknown_fields=policy, limits=lim)
    elif isinstance(payload, str):
        data = json.loads(
            payload,
            parse_constant=lambda c: (_ for _ in ()).throw(
                SerialisationError(f"Non-finite JSON constant {c!r} is forbidden")
            ),
        )
    elif isinstance(payload, Mapping):
        data = dict(payload)
    else:
        raise SerialisationError(f"Unsupported convention payload type: {type(payload).__name__}")

    if not isinstance(data, Mapping):
        raise SerialisationError("Convention envelope must be a JSON object / mapping")

    if migrate and data.get("schema_version") != SCHEMA_VERSION:
        data = migrate_payload(data, target_version=SCHEMA_VERSION)
    else:
        validate_schema_version(data.get("schema_version"))

    unknown = sorted(set(data.keys()) - _ENVELOPE_FIELDS)
    if unknown and policy is UnknownFieldPolicy.REJECT:
        raise UnknownFieldError(f"Unknown top-level convention envelope fields: {unknown}")

    decoder = _Decoder(
        lim,
        unknown_fields=policy,
        calendar_registry=calendar_registry,
        formula_registry=formula_registry,
    )

    # Polymorphic typed convention dataclass payload
    if "payload" in data and data["payload"] is not None:
        return decoder.decode(data["payload"])

    # Standard ConventionSpec envelope (including explicit discriminator such as "actual_fixed")
    for req in ("convention_id", "convention_family", "convention_version"):
        if req not in data or data[req] in (None, ""):
            raise SerialisationError(f"Missing required envelope field {req!r}")

    eff_from = date.fromisoformat(str(data["effective_from"])) if data.get("effective_from") else None
    eff_to = date.fromisoformat(str(data["effective_to"])) if data.get("effective_to") else None
    pub_raw = data.get("published_at")
    pub_dt: datetime | None = None
    if pub_raw is not None:
        s = str(pub_raw)
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        pub_dt = datetime.fromisoformat(s)

    params = decoder.decode(data.get("parameters") or {})
    if not isinstance(params, Mapping):
        raise SerialisationError("Envelope 'parameters' must be a mapping")
    params_dict = dict(params)
    if unknown and policy is UnknownFieldPolicy.PRESERVE:
        params_dict["__unknown_fields__"] = {k: decoder.decode(data[k]) for k in unknown}

    meta_raw = data.get("metadata") or {}
    if not isinstance(meta_raw, Mapping):
        raise SerialisationError("Envelope 'metadata' must be a mapping")
    sources: list[ConventionSource] = []
    for src in meta_raw.get("sources", ()):
        if isinstance(src, Mapping):
            ret_raw = src.get("retrieved_at")
            ret_dt = None
            if ret_raw is not None:
                rs = str(ret_raw)
                if rs.endswith("Z"):
                    rs = rs[:-1] + "+00:00"
                ret_dt = datetime.fromisoformat(rs)
            sources.append(
                ConventionSource(
                    provider=str(src["provider"]),
                    source_id=src.get("source_id"),
                    url=src.get("url"),
                    retrieved_at=ret_dt,
                )
            )
    if not sources and meta_raw.get("provider_id"):
        sources.append(
            ConventionSource(
                provider=str(meta_raw["provider_id"]),
                source_id=str(meta_raw["source_type"]) if meta_raw.get("source_type") else None,
            )
        )

    req_ctx = frozenset(str(k) for k in (data.get("required_context") or ()))

    return ConventionSpec(
        convention_id=ConventionId(str(data["convention_id"])),
        family=ConventionFamily(str(data["convention_family"])),
        version=ConventionVersion(str(data["convention_version"])),
        parameters=params_dict,
        effective_period=EffectivePeriod(start=eff_from, end=eff_to),
        published_at=pub_dt,
        required_context=req_ctx,
        metadata=ConventionMetadata(
            description=str(meta_raw.get("description", "")),
            sources=tuple(sources),
        ),
    )


def serialise_profile(
    profile: Any,
    *,
    limits: SerialisationLimits | None = None,
) -> dict[str, Any]:
    """Serialise a core or market-profile :class:`MarketConventionProfile`."""
    from .market_profiles.base import MarketConventionProfile as RichMarketProfile

    lim = limits or SerialisationLimits()
    if not isinstance(profile, (CoreMarketConventionProfile, RichMarketProfile)):
        raise UnsupportedConventionTypeError(
            f"Expected MarketConventionProfile, got {type(profile).__name__}"
        )
    encoder = _Encoder(lim, omit_unset=False)
    profile_id = (
        profile.profile_id if isinstance(profile, RichMarketProfile) else profile.market_id
    )
    body = {
        "schema_version": SCHEMA_VERSION,
        "type": _wire_name(type(profile)),
        "profile_id": profile_id,
        "payload": encoder.encode(profile),
    }
    return {**body, "content_hash": content_hash(body, limits=lim)}


def deserialise_profile(
    payload: Mapping[str, Any] | str | bytes,
    *,
    unknown_fields: UnknownFieldPolicy | str = UnknownFieldPolicy.REJECT,
    migrate: bool = True,
    limits: SerialisationLimits | None = None,
    calendar_registry: Any = None,
    formula_registry: FormulaRegistry | None = None,
) -> Any:
    """Reconstruct a :class:`MarketConventionProfile` from a serialised profile envelope."""
    lim = limits or SerialisationLimits()
    policy = UnknownFieldPolicy(unknown_fields)
    if isinstance(payload, (bytes, bytearray, memoryview)):
        data = from_bytes(payload, unknown_fields=policy, limits=lim)
    elif isinstance(payload, str):
        data = json.loads(payload)
    elif isinstance(payload, Mapping):
        data = dict(payload)
    else:
        raise SerialisationError(f"Unsupported profile payload type: {type(payload).__name__}")

    if migrate and data.get("schema_version") != SCHEMA_VERSION:
        data = migrate_payload(data, target_version=SCHEMA_VERSION)
    else:
        validate_schema_version(data.get("schema_version"))

    expected_hash = data.get("content_hash")
    if expected_hash is not None:
        body = {k: v for k, v in data.items() if k != "content_hash"}
        actual = content_hash(body, limits=lim)
        if actual != str(expected_hash):
            raise SerialisationError(
                f"Profile content_hash mismatch: expected {expected_hash!r}, computed {actual!r}"
            )

    decoder = _Decoder(
        lim,
        unknown_fields=policy,
        calendar_registry=calendar_registry,
        formula_registry=formula_registry,
    )
    return decoder.decode(data["payload"])


def serialise_registry(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    *,
    limits: SerialisationLimits | None = None,
) -> dict[str, Any]:
    """Serialise an entire :class:`ConventionRegistry` snapshot deterministically."""
    lim = limits or SerialisationLimits()
    if isinstance(registry, ConventionRegistry):
        snap = registry.snapshot()
    elif isinstance(registry, ConventionRegistrySnapshot):
        snap = registry
    else:
        raise TypeError("Expected ConventionRegistry or ConventionRegistrySnapshot")

    specs = snap.list_conventions()
    body = {
        "schema_version": SCHEMA_VERSION,
        "type": "convention_registry",
        "override_policy": snap.override_policy.value,
        "conventions": [serialise_convention(spec, limits=lim) for spec in specs],
        "aliases": {str(k): str(v) for k, v in sorted(snap.aliases.items())},
        "providers": sorted(snap.providers),
    }
    return {**body, "content_hash": content_hash(body, limits=lim)}


def deserialise_registry(
    payload: Mapping[str, Any] | str | bytes,
    *,
    unknown_fields: UnknownFieldPolicy | str = UnknownFieldPolicy.REJECT,
    migrate: bool = True,
    limits: SerialisationLimits | None = None,
    validator: ConventionValidatorProtocol | None = None,
) -> ConventionRegistry:
    """Reconstruct a validated :class:`ConventionRegistry` from a serialised registry envelope."""
    lim = limits or SerialisationLimits()
    policy = UnknownFieldPolicy(unknown_fields)
    if isinstance(payload, (bytes, bytearray, memoryview)):
        data = from_bytes(payload, unknown_fields=policy, limits=lim)
    elif isinstance(payload, str):
        data = json.loads(payload)
    elif isinstance(payload, Mapping):
        data = dict(payload)
    else:
        raise SerialisationError(f"Unsupported registry payload type: {type(payload).__name__}")

    if migrate and data.get("schema_version") != SCHEMA_VERSION:
        data = migrate_payload(data, target_version=SCHEMA_VERSION)
    else:
        validate_schema_version(data.get("schema_version"))

    expected_hash = data.get("content_hash")
    if expected_hash is not None:
        body = {k: v for k, v in data.items() if k != "content_hash"}
        actual = content_hash(body, limits=lim)
        if actual != str(expected_hash):
            raise SerialisationError(
                f"Registry content_hash mismatch: expected {expected_hash!r}, computed {actual!r}"
            )

    raw_convs = data.get("conventions")
    if not isinstance(raw_convs, list):
        raise SerialisationError("Registry payload 'conventions' must be a list")

    reg = ConventionRegistry(
        override_policy=OverridePolicy(data.get("override_policy", OverridePolicy.ALLOW.value))
    )
    import_conventions(
        raw_convs,
        registry=reg,
        fmt="dict",
        unknown_fields=policy,
        migrate=migrate,
        atomic=True,
        validator=validator,
        limits=lim,
    )

    aliases = data.get("aliases") or {}
    if not isinstance(aliases, Mapping):
        raise SerialisationError("Registry payload 'aliases' must be a mapping")
    for alias, target in sorted(aliases.items()):
        reg.register_alias(str(alias), str(target))

    return reg


def validate_payload(
    payload: Any,
    *,
    unknown_fields: UnknownFieldPolicy | str = UnknownFieldPolicy.REJECT,
    limits: SerialisationLimits | None = None,
    raise_on_error: bool = False,
) -> tuple[str, ...]:
    """Validate a serialised convention, registry, or profile payload before ingestion."""
    lim = limits or SerialisationLimits()
    policy = UnknownFieldPolicy(unknown_fields)
    issues: list[str] = []

    def _scan_numbers_and_depth(node: Any, depth: int = 0) -> None:
        if depth > lim.max_depth:
            raise PayloadLimitError(f"Payload exceeded max_depth ({lim.max_depth})")
        if type(node) is float and not math.isfinite(node):
            issues.append(f"Non-finite float value {node!r}")
        elif isinstance(node, Mapping):
            for v in node.values():
                _scan_numbers_and_depth(v, depth + 1)
        elif isinstance(node, list):
            for item in node:
                _scan_numbers_and_depth(item, depth + 1)

    try:
        if isinstance(payload, (bytes, bytearray, memoryview)):
            raw = bytes(payload)
            _check_byte_limit(raw, lim)
            if any(raw.startswith(m) for m in _PICKLE_PROTO_MAGICS):
                raise SerialisationError("Pickle payloads are forbidden")
            data = from_bytes(raw, unknown_fields=policy, limits=lim)
            if isinstance(data, ConventionSpec):
                validate_convention(data)
            return ()
        if isinstance(payload, str):
            _check_byte_limit(payload.encode("utf-8"), lim)
            data = json.loads(
                payload,
                parse_constant=lambda c: (_ for _ in ()).throw(
                    SerialisationError(f"Non-finite JSON constant {c!r}")
                ),
            )
        else:
            data = payload

        _scan_numbers_and_depth(data)

        if isinstance(data, Mapping):
            if "schema_version" in data:
                validate_schema_version(data["schema_version"], allow_migratable=True)
            if data.get("type") == "convention_registry":
                seen: set[tuple[str, str]] = set()
                for item in data.get("conventions", ()):
                    cid = str(item.get("convention_id", ""))
                    ver = str(item.get("convention_version", ""))
                    if (cid, ver) in seen:
                        issues.append(f"Duplicate convention identifier ({cid!r}, {ver!r})")
                    seen.add((cid, ver))
                    spec = deserialise_convention(item, unknown_fields=policy, limits=lim)
                    if isinstance(spec, ConventionSpec):
                        validate_convention(spec)
            elif "convention_id" in data and "convention_family" in data:
                unknown = sorted(set(data.keys()) - _ENVELOPE_FIELDS)
                if unknown and policy is UnknownFieldPolicy.REJECT:
                    issues.append(f"Unknown fields: {unknown}")
                else:
                    spec = deserialise_convention(data, unknown_fields=policy, limits=lim)
                    if isinstance(spec, ConventionSpec):
                        validate_convention(spec)
            elif "__type__" in data:
                obj = from_dict(data, unknown_fields=policy, limits=lim)
                if isinstance(obj, ConventionSpec):
                    validate_convention(obj)
        elif isinstance(data, list):
            seen_list: set[tuple[str, str]] = set()
            for item in data:
                if isinstance(item, Mapping) and "convention_id" in item:
                    cid = str(item.get("convention_id", ""))
                    ver = str(item.get("convention_version") or item.get("version") or "1")
                    if (cid, ver) in seen_list:
                        issues.append(f"Duplicate convention identifier ({cid!r}, {ver!r})")
                    seen_list.add((cid, ver))
                sub_issues = validate_payload(
                    item, unknown_fields=policy, limits=lim, raise_on_error=False
                )
                issues.extend(sub_issues)
    except Exception as exc:
        issues.append(str(exc))

    result = tuple(issues)
    if result and raise_on_error:
        raise SerialisationError("; ".join(result))
    return result


def export_conventions(
    source: ConventionRegistry | ConventionRegistrySnapshot | ConventionProviderProtocol | Iterable[Any],
    destination: Path | str | None = None,
    *,
    fmt: str = "json",
    compress: bool = False,
    limits: SerialisationLimits | None = None,
) -> Any:
    """Export conventions from a registry, provider, or iterable into any supported format."""
    lim = limits or SerialisationLimits()
    if isinstance(source, (ConventionRegistry, ConventionRegistrySnapshot)):
        items: tuple[Any, ...] = source.list_conventions()
    elif isinstance(source, ConventionProviderProtocol):
        items = source.list_conventions()
    else:
        items = tuple(source)

    norm_fmt = fmt.strip().lower()
    if norm_fmt == "csv":
        output: Any = to_csv(items)
    elif norm_fmt in ("jsonl", "json_lines"):
        envelopes = [serialise_convention(item, limits=lim) for item in items]
        output = "\n".join(
            json.dumps(env, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
            for env in envelopes
        ) + ("\n" if envelopes else "")
    elif norm_fmt == "dict":
        output = [serialise_convention(item, limits=lim) for item in items]
    elif norm_fmt == "canonical_json":
        envelopes = [serialise_convention(item, limits=lim) for item in items]
        output = json.dumps(envelopes, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    elif norm_fmt == "json":
        envelopes = [serialise_convention(item, limits=lim) for item in items]
        output = json.dumps(envelopes, indent=2, sort_keys=True, ensure_ascii=False)
    elif norm_fmt == "bytes":
        envelopes = [serialise_convention(item, limits=lim) for item in items]
        raw = json.dumps(
            envelopes, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode("utf-8")
        output = (_COMPRESSED_MAGIC + zlib.compress(raw, level=6)) if compress else raw
    elif norm_fmt == "yaml":
        try:
            import yaml  # type: ignore[import-not-found]
        except ImportError as exc:
            raise OptionalDependencyError(
                "YAML export requires optional dependency 'PyYAML'"
            ) from exc
        envelopes = [serialise_convention(item, limits=lim) for item in items]
        output = str(yaml.safe_dump(envelopes, sort_keys=True, allow_unicode=True))
    else:
        raise SerialisationError(f"Unsupported export format: {fmt!r}")

    if destination is not None:
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(output, bytes):
            target.write_bytes(output)
        elif isinstance(output, str):
            target.write_text(output, encoding="utf-8")
        else:
            target.write_text(
                json.dumps(output, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        return target
    return output


def import_conventions(
    source: Path | str | bytes | Iterable[Any] | Mapping[str, Any],
    *,
    registry: ConventionRegistry | None = None,
    fmt: str = "auto",
    unknown_fields: UnknownFieldPolicy | str = UnknownFieldPolicy.REJECT,
    migrate: bool = True,
    atomic: bool = True,
    validator: ConventionValidatorProtocol | None = None,
    limits: SerialisationLimits | None = None,
    calendar_registry: Any = None,
    formula_registry: FormulaRegistry | None = None,
) -> tuple[Any, ...]:
    """Import conventions with duplicate detection, strict pre-validation, and atomic bulk registration."""
    lim = limits or SerialisationLimits()
    policy = UnknownFieldPolicy(unknown_fields)
    norm_fmt = fmt.strip().lower()

    raw_items: list[Any]
    if isinstance(source, Path):
        if not source.is_file():
            raise SerialisationError(f"Import source file does not exist: {source}")
        suffix = source.suffix.lower()
        if norm_fmt == "auto":
            if suffix == ".csv":
                norm_fmt = "csv"
            elif suffix in (".jsonl", ".ndjson"):
                norm_fmt = "jsonl"
            elif suffix in (".yaml", ".yml"):
                norm_fmt = "yaml"
            elif suffix in (".bin", ".cdxz"):
                norm_fmt = "bytes"
            else:
                norm_fmt = "json"
        if norm_fmt == "bytes":
            source = source.read_bytes()
        else:
            source = source.read_text(encoding="utf-8")

    if isinstance(source, (bytes, bytearray, memoryview)):
        raw = bytes(source)
        _check_byte_limit(raw, lim)
        if any(raw.startswith(m) for m in _PICKLE_PROTO_MAGICS):
            raise SerialisationError("Refusing to import untrusted pickle payload")
        if raw.startswith(_COMPRESSED_MAGIC):
            raw = zlib.decompress(raw[len(_COMPRESSED_MAGIC) :])
        decoded = json.loads(raw.decode("utf-8"))
        raw_items = decoded if isinstance(decoded, list) else [decoded]
    elif isinstance(source, str):
        _check_byte_limit(source.encode("utf-8"), lim)
        if norm_fmt == "csv":
            raw_items = list(from_csv(source))
        elif norm_fmt in ("jsonl", "json_lines"):
            raw_items = [
                json.loads(line) for line in source.splitlines() if line.strip()
            ]
        elif norm_fmt == "yaml":
            try:
                import yaml  # type: ignore[import-not-found]
            except ImportError as exc:
                raise OptionalDependencyError(
                    "YAML import requires optional dependency 'PyYAML'"
                ) from exc
            loaded = yaml.safe_load(source)
            raw_items = loaded if isinstance(loaded, list) else [loaded]
        else:
            loaded = json.loads(
                source,
                parse_constant=lambda c: (_ for _ in ()).throw(
                    SerialisationError(f"Non-finite JSON constant {c!r}")
                ),
            )
            if isinstance(loaded, Mapping) and "conventions" in loaded:
                raw_items = list(loaded["conventions"])
            elif isinstance(loaded, list):
                raw_items = loaded
            else:
                raw_items = [loaded]
    elif isinstance(source, Mapping):
        if "conventions" in source and isinstance(source["conventions"], list):
            raw_items = list(source["conventions"])
        else:
            raw_items = [source]
    else:
        raw_items = list(source)

    # Stage 1: Reconstruct, detect duplicates, and validate every item BEFORE mutating registry!
    reconstructed: list[Any] = []
    seen_ids: set[tuple[str, str]] = set()

    for item in raw_items:
        if isinstance(item, ConventionSpec):
            obj: Any = item
        elif isinstance(item, Mapping):
            if "__type__" in item:
                obj = from_dict(
                    item,
                    unknown_fields=policy,
                    limits=lim,
                    calendar_registry=calendar_registry,
                    formula_registry=formula_registry,
                )
            else:
                obj = deserialise_convention(
                    item,
                    unknown_fields=policy,
                    migrate=migrate,
                    limits=lim,
                    calendar_registry=calendar_registry,
                    formula_registry=formula_registry,
                )
        else:
            obj = item

        if isinstance(obj, ConventionSpec):
            validate_convention(obj)
            if validator is not None:
                validator.validate(obj)
            key = (str(obj.convention_id), str(obj.version))
            if key in seen_ids:
                raise DuplicateConventionError(
                    f"Duplicate convention in import batch: {obj.reference}"
                )
            seen_ids.add(key)
        elif hasattr(obj, "convention_id"):
            key = (str(obj.convention_id), str(getattr(obj, "version", "1")))
            if key in seen_ids:
                raise DuplicateConventionError(
                    f"Duplicate convention in import batch: {key[0]}@{key[1]}"
                )
            seen_ids.add(key)
        reconstructed.append(obj)

    # Stage 2: Atomic registry insertion (pre-check conflicts against existing registry state)
    if registry is not None:
        if not isinstance(registry, ConventionRegistry):
            raise TypeError("registry must be a ConventionRegistry")
        specs_to_insert: list[ConventionSpec] = []
        for obj in reconstructed:
            if not isinstance(obj, ConventionSpec):
                raise SerialisationError(
                    f"Registry import requires ConventionSpec items, got {type(obj).__name__}"
                )
            if registry.contains(obj.convention_id, obj.version):
                raise DuplicateConventionError(
                    f"Convention {obj.reference} already exists in target registry"
                )
            specs_to_insert.append(obj)

        if atomic:
            # Verify all items register cleanly in an isolated staging clone first,
            # guaranteeing zero partial mutations on failure.
            staging = ConventionRegistry(override_policy=registry.snapshot().override_policy)
            for existing in registry.list_conventions():
                staging.register(existing)
            for spec in specs_to_insert:
                staging.register(spec, validator=validator)

        for spec in specs_to_insert:
            registry.register(spec, validator=validator)

    return tuple(reconstructed)

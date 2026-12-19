"""Canonical observable/observation identifiers, alias resolution, and collision detection (Section 5).

Supports both structured dot-delimited identifiers (e.g.
``PRICE.FUTURE.EXAMPLE.CRUDE.2027Z.SETTLEMENT``) and opaque canonical
identifiers paired with structured metadata.

Preserves the critical economic identity distinction:
- Multiple external data providers supplying the *same* economic observable
  map to the *same* canonical :class:`ObservableId` (provider identity belongs
  in source metadata and external-identifier mappings).
- Distinct benchmark methodologies remain distinct observable definitions even
  when observing closely related markets.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
import hashlib
import json
import re
import threading
from types import MappingProxyType
from typing import Any

from ..specifications.identifiers import _text
from .enums import ObservableType, ObservationPrecision
from .types import ObservableDefinition, ObservableId, ObservationId, ObservationKey

__all__ = (
    # Re-exported canonical ID types
    "ObservableId",
    "ObservationId",
    # Section 5.2 — Identity dimensions & structured records
    "IdentityDimension",
    "ParsedObservableId",
    "ExternalIdentifierMapping",
    "IdentifierValidationResult",
    "IdentifierCollision",
    "ObservableAliasRegistry",
    # Section 5.3 — Required public functions
    "create_observable_id",
    "create_observation_id",
    "parse_observable_id",
    "normalise_observable_id",
    "validate_observable_id",
    "validate_observation_key",
    "register_observable_alias",
    "resolve_observable_alias",
    "register_external_identifier",
    "resolve_external_identifier",
    "detect_identifier_collision",
)


class IdentityDimension(StrEnum):
    """Independent identity dimensions of a commodity observable (Section 5.2)."""

    COMMODITY = "commodity"
    INSTRUMENT = "instrument"
    PRODUCT = "product"
    LOCATION = "location"
    GRADE = "grade"
    PRICE_TYPE = "price_type"
    TENOR = "tenor"
    METHODOLOGY = "methodology"
    DELIVERY_PERIOD = "delivery_period"
    MEASUREMENT_BASIS = "measurement_basis"
    PROVIDER_NAMESPACE = "provider_namespace"
    OBSERVATION_INTERVAL = "observation_interval"
    REVISION = "revision"


# Canonical ordering when constructing structured dot-delimited observable IDs.
# Note: PROVIDER_NAMESPACE is intentionally excluded from economic observable IDs!
_ECONOMIC_DIMENSION_ORDER: tuple[IdentityDimension, ...] = (
    IdentityDimension.PRODUCT,
    IdentityDimension.INSTRUMENT,
    IdentityDimension.COMMODITY,
    IdentityDimension.GRADE,
    IdentityDimension.LOCATION,
    IdentityDimension.METHODOLOGY,
    IdentityDimension.DELIVERY_PERIOD,
    IdentityDimension.TENOR,
    IdentityDimension.PRICE_TYPE,
    IdentityDimension.MEASUREMENT_BASIS,
    IdentityDimension.OBSERVATION_INTERVAL,
)

_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$")
_SEGMENT_CLEAN_RE = re.compile(r"[^A-Za-z0-9_/-]+")


def _clean_segment(raw: str, name: str = "segment") -> str:
    txt = _text(str(raw), name)
    cleaned = _SEGMENT_CLEAN_RE.sub("_", txt).strip("_")
    if not cleaned:
        raise ValueError(f"Invalid empty {name} after normalisation: {raw!r}")
    return cleaned.upper()


@dataclass(frozen=True, slots=True, kw_only=True)
class ParsedObservableId:
    """Structured parse view of a structured or opaque :class:`ObservableId`."""

    canonical_id: ObservableId
    is_opaque: bool
    observable_type: ObservableType | None = None
    segments: tuple[str, ...] = ()
    dimensions: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "canonical_id", ObservableId(self.canonical_id))
        if not isinstance(self.is_opaque, bool):
            raise TypeError("is_opaque must be a bool")
        if self.observable_type is not None:
            object.__setattr__(self, "observable_type", ObservableType(self.observable_type))
        object.__setattr__(self, "segments", tuple(self.segments))
        object.__setattr__(
            self,
            "dimensions",
            MappingProxyType({str(k): str(v) for k, v in sorted(self.dimensions.items())}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ExternalIdentifierMapping:
    """Maps an external provider's symbol/code onto a canonical economic :class:`ObservableId`."""

    provider_namespace: str
    external_id: str
    canonical_id: ObservableId

    def __post_init__(self) -> None:
        object.__setattr__(self, "provider_namespace", _text(self.provider_namespace, "provider_namespace").upper())
        object.__setattr__(self, "external_id", _text(self.external_id, "external_id"))
        object.__setattr__(self, "canonical_id", ObservableId(self.canonical_id))


@dataclass(frozen=True, slots=True, kw_only=True)
class IdentifierValidationResult:
    """Validation result for observable IDs and observation keys."""

    is_valid: bool
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid


@dataclass(frozen=True, slots=True, kw_only=True)
class IdentifierCollision:
    """Describes an economic, methodology, alias, or normalisation identifier collision."""

    collision_type: str
    identifier: str
    conflicting_ids: tuple[str, ...]
    message: str


class ObservableAliasRegistry:
    """Thread-safe registry for observable aliases and external provider identifier mappings."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._aliases: dict[str, ObservableId] = {}
        self._external: dict[tuple[str, str], ObservableId] = {}

    def register_alias(
        self,
        alias: str,
        canonical_id: ObservableId | str,
        *,
        overwrite: bool = False,
    ) -> ObservableId:
        key = _text(alias, "alias")
        target = ObservableId(canonical_id)
        with self._lock:
            existing = self._aliases.get(key)
            if existing is not None and existing != target and not overwrite:
                raise ValueError(
                    f"Alias collision: {key!r} is already bound to {existing!r}, cannot rebind to {target!r}"
                )
            self._aliases[key] = target
            return target

    def resolve_alias(self, alias: str) -> ObservableId:
        key = _text(alias, "alias")
        with self._lock:
            if key in self._aliases:
                return self._aliases[key]
            # Try normalised form if exact match absent
            norm = str(normalise_observable_id(key))
            if norm in self._aliases:
                return self._aliases[norm]
        raise KeyError(f"Unknown observable alias: {alias!r}")

    def register_external(
        self,
        provider_namespace: str,
        external_id: str,
        canonical_id: ObservableId | str,
        *,
        overwrite: bool = False,
    ) -> ExternalIdentifierMapping:
        mapping = ExternalIdentifierMapping(
            provider_namespace=provider_namespace,
            external_id=external_id,
            canonical_id=ObservableId(canonical_id),
        )
        key = (mapping.provider_namespace, mapping.external_id)
        with self._lock:
            existing = self._external.get(key)
            if existing is not None and existing != mapping.canonical_id and not overwrite:
                raise ValueError(
                    f"External identifier collision for ({mapping.provider_namespace!r}, {mapping.external_id!r}): "
                    f"already mapped to {existing!r}, cannot remap to {mapping.canonical_id!r}"
                )
            self._external[key] = mapping.canonical_id
            return mapping

    def resolve_external(self, provider_namespace: str, external_id: str) -> ObservableId:
        ns = _text(provider_namespace, "provider_namespace").upper()
        eid = _text(external_id, "external_id")
        with self._lock:
            if (ns, eid) in self._external:
                return self._external[(ns, eid)]
        raise KeyError(f"Unknown external observable identifier: ({ns!r}, {eid!r})")

    def list_aliases(self) -> Mapping[str, ObservableId]:
        with self._lock:
            return MappingProxyType(dict(sorted(self._aliases.items())))

    def list_external_mappings(self) -> tuple[ExternalIdentifierMapping, ...]:
        with self._lock:
            return tuple(
                ExternalIdentifierMapping(provider_namespace=ns, external_id=eid, canonical_id=cid)
                for (ns, eid), cid in sorted(self._external.items())
            )

    def clear(self) -> None:
        with self._lock:
            self._aliases.clear()
            self._external.clear()


_DEFAULT_ALIAS_REGISTRY = ObservableAliasRegistry()


# ---------------------------------------------------------------------------
# Section 5.3 — Required Public Functions
# ---------------------------------------------------------------------------


def create_observable_id(
    *,
    observable_type: ObservableType | str | None = None,
    segments: Iterable[str] = (),
    dimensions: Mapping[IdentityDimension | str, str] | None = None,
    opaque_id: str | None = None,
    namespace: str | None = None,
) -> ObservableId:
    """Create a canonical :class:`ObservableId` — either structured dot-delimited or opaque.

    Provider namespace is never automatically embedded into the economic
    observable ID unless explicitly passed as a caller segment; benchmark
    methodology *is* preserved so distinct methodologies produce distinct IDs.
    """
    if opaque_id is not None:
        if observable_type is not None or tuple(segments) or dimensions:
            raise ValueError("Specify either opaque_id or structured observable_type/segments/dimensions, not both")
        cleaned = _text(opaque_id, "opaque_id")
        res = validate_observable_id(cleaned)
        if not res.is_valid:
            raise ValueError(f"Invalid opaque observable_id {opaque_id!r}: {'; '.join(res.errors)}")
        return ObservableId(cleaned)

    parts: list[str] = []
    if namespace is not None:
        parts.append(_clean_segment(namespace, "namespace"))
    if observable_type is not None:
        ot = ObservableType(observable_type)
        parts.append(ot.value.upper())

    if dimensions:
        norm_dims: dict[str, str] = {}
        for k, v in dimensions.items():
            dk = k.value if isinstance(k, IdentityDimension) else _text(str(k), "dimension key").lower()
            if dk == IdentityDimension.PROVIDER_NAMESPACE.value:
                # Provider identity belongs in source metadata / external mappings, not economic ID
                continue
            if dk == IdentityDimension.REVISION.value:
                # Data vintage belongs on ObservationId / revision_id, not ObservableId
                continue
            norm_dims[dk] = _clean_segment(v, f"dimension[{dk}]")
        for dim in _ECONOMIC_DIMENSION_ORDER:
            if dim.value in norm_dims:
                parts.append(norm_dims.pop(dim.value))
        for extra_k in sorted(norm_dims):
            parts.append(norm_dims[extra_k])

    for seg in segments:
        parts.append(_clean_segment(seg, "segment"))

    if not parts:
        raise ValueError("create_observable_id requires opaque_id or at least one structured segment/dimension")

    return ObservableId(".".join(parts))


def create_observation_id(
    observable_id: ObservableId | str,
    observation_key: ObservationKey,
    *,
    revision_id: str | None = None,
    provider_id: str | None = None,
    deterministic: bool = True,
) -> ObservationId:
    """Create a deterministic canonical :class:`ObservationId` for one supplied observation record.

    Uses SHA-256 over canonical JSON (never Python's non-deterministic built-in
    ``hash()``) so identical inputs always produce the exact same ID across runs.
    """
    obs_id = ObservableId(observable_id)
    if not isinstance(observation_key, ObservationKey):
        raise TypeError("observation_key must be an ObservationKey instance")

    key_payload: dict[str, Any] = {
        "observable_id": str(obs_id),
        "precision": observation_key.precision.value if observation_key.precision is not None else None,
        "dimensions": dict(observation_key.dimensions),
        "revision_id": _text(revision_id, "revision_id") if revision_id is not None else None,
        "provider_id": _text(provider_id, "provider_id") if provider_id is not None else None,
    }
    if observation_key.observation_date is not None:
        key_payload["date"] = observation_key.observation_date.isoformat()
    elif observation_key.instant is not None:
        key_payload["instant"] = observation_key.instant.isoformat()
    elif observation_key.window is not None:
        key_payload["window"] = [
            observation_key.window.start.isoformat(),
            observation_key.window.end.isoformat(),
        ]

    if not deterministic:
        raise ValueError("Non-deterministic observation IDs are not supported; supply explicit revision_id")

    canonical_json = json.dumps(key_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    digest = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()[:24]
    return ObservationId(f"OBS:{digest}")


def normalise_observable_id(
    observable_id: ObservableId | str,
    *,
    preserve_case: bool = False,
) -> ObservableId:
    """Normalise an observable identifier to canonical whitespace-trimmed form."""
    raw = _text(str(observable_id), "observable_id")
    if "." in raw:
        segs = [s.strip() for s in raw.split(".") if s.strip()]
        if not segs:
            raise ValueError(f"Observable ID contains no non-empty segments: {observable_id!r}")
        joined = ".".join(segs if preserve_case else [s.upper() for s in segs])
        return ObservableId(joined)
    return ObservableId(raw if preserve_case else raw.upper())


def parse_observable_id(
    observable_id: ObservableId | str,
    *,
    metadata: Mapping[str, Any] | None = None,
) -> ParsedObservableId:
    """Parse a structured dot-delimited or opaque :class:`ObservableId` without requiring full attribute encoding."""
    raw = _text(str(observable_id), "observable_id")
    dims: dict[str, str] = {}
    if metadata:
        for k, v in metadata.items():
            if v is not None:
                dims[str(k).strip().lower()] = str(v).strip()

    if "." not in raw:
        return ParsedObservableId(
            canonical_id=ObservableId(raw),
            is_opaque=True,
            observable_type=None,
            segments=(raw,),
            dimensions=dims,
        )

    segments = tuple(s.strip() for s in raw.split(".") if s.strip())
    obs_type: ObservableType | None = None
    if segments:
        try:
            obs_type = ObservableType(segments[0].lower())
        except ValueError:
            obs_type = None

    is_opaque = obs_type is None or len(segments) < 2
    return ParsedObservableId(
        canonical_id=ObservableId(".".join(segments)),
        is_opaque=is_opaque,
        observable_type=obs_type,
        segments=segments,
        dimensions=dims,
    )


def validate_observable_id(observable_id: ObservableId | str) -> IdentifierValidationResult:
    """Validate syntax and structural soundness of an observable identifier (supports opaque IDs)."""
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(observable_id, str):
        return IdentifierValidationResult(is_valid=False, errors=("observable_id must be a string",))

    stripped = observable_id.strip()
    if not stripped:
        errors.append("observable_id cannot be empty or blank")
    else:
        if stripped != observable_id:
            warnings.append("observable_id contains leading or trailing whitespace")
        if any(ch.isspace() for ch in stripped):
            errors.append("observable_id cannot contain internal whitespace")
        if ".." in stripped or stripped.startswith(".") or stripped.endswith("."):
            errors.append("observable_id cannot contain empty dot-delimited segments")
        if not _SAFE_TOKEN_RE.match(stripped):
            errors.append(
                f"observable_id {stripped!r} contains disallowed characters; expected alphanumeric and . _ : / -"
            )
        if len(stripped) > 256:
            errors.append("observable_id exceeds maximum length of 256 characters")

    return IdentifierValidationResult(
        is_valid=not errors,
        errors=tuple(errors),
        warnings=tuple(warnings),
    )


def validate_observation_key(
    key: ObservationKey,
    *,
    expected_precision: ObservationPrecision | str | None = None,
    required_dimensions: Iterable[str] = (),
) -> IdentifierValidationResult:
    """Validate an :class:`ObservationKey` against optional precision and required-dimension constraints."""
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(key, ObservationKey):
        return IdentifierValidationResult(is_valid=False, errors=("key must be an ObservationKey instance",))

    if expected_precision is not None:
        exp = ObservationPrecision(expected_precision)
        if key.precision is not exp:
            errors.append(
                f"ObservationKey precision {key.precision.value if key.precision else None!r} "
                f"does not match expected precision {exp.value!r}"
            )

    for req_dim in required_dimensions:
        dim_name = _text(str(req_dim), "required_dimension")
        if dim_name not in key.dimensions:
            errors.append(f"ObservationKey is missing required dimension {dim_name!r}")

    return IdentifierValidationResult(
        is_valid=not errors,
        errors=tuple(errors),
        warnings=tuple(warnings),
    )


def register_observable_alias(
    alias: str,
    canonical_id: ObservableId | str,
    *,
    registry: ObservableAliasRegistry | None = None,
    provider_namespace: str | None = None,
    overwrite: bool = False,
) -> ObservableId:
    """Register a canonical alias (or provider-scoped external identifier when ``provider_namespace`` is supplied)."""
    reg = registry if registry is not None else _DEFAULT_ALIAS_REGISTRY
    if provider_namespace is not None:
        mapping = reg.register_external(provider_namespace, alias, canonical_id, overwrite=overwrite)
        return mapping.canonical_id
    return reg.register_alias(alias, canonical_id, overwrite=overwrite)


def resolve_observable_alias(
    alias: str,
    *,
    registry: ObservableAliasRegistry | None = None,
    provider_namespace: str | None = None,
) -> ObservableId:
    """Resolve an observable alias (or provider-scoped external identifier) to its canonical :class:`ObservableId`."""
    reg = registry if registry is not None else _DEFAULT_ALIAS_REGISTRY
    if provider_namespace is not None:
        return reg.resolve_external(provider_namespace, alias)
    return reg.resolve_alias(alias)


def register_external_identifier(
    provider_namespace: str,
    external_id: str,
    canonical_id: ObservableId | str,
    *,
    registry: ObservableAliasRegistry | None = None,
    overwrite: bool = False,
) -> ExternalIdentifierMapping:
    """Map an external provider's identifier onto a canonical economic :class:`ObservableId`."""
    reg = registry if registry is not None else _DEFAULT_ALIAS_REGISTRY
    return reg.register_external(provider_namespace, external_id, canonical_id, overwrite=overwrite)


def resolve_external_identifier(
    provider_namespace: str,
    external_id: str,
    *,
    registry: ObservableAliasRegistry | None = None,
) -> ObservableId:
    """Resolve a provider-scoped external identifier to its canonical economic :class:`ObservableId`."""
    reg = registry if registry is not None else _DEFAULT_ALIAS_REGISTRY
    return reg.resolve_external(provider_namespace, external_id)


def _economic_signature(defn: ObservableDefinition) -> tuple[Any, ...]:
    """Economic identity tuple excluding provider/source metadata (includes methodology!)."""
    return (
        defn.observable_type.value,
        defn.value_type.value,
        str(defn.commodity_reference.commodity_id) if defn.commodity_reference is not None else None,
        str(defn.instrument_reference.instrument_id) if defn.instrument_reference is not None else None,
        str(defn.location_reference.location_id) if defn.location_reference is not None else None,
        str(defn.grade_reference.grade_id) if defn.grade_reference is not None else None,
        defn.methodology_reference,
        defn.unit,
        defn.currency,
        defn.observation_frequency.value if defn.observation_frequency is not None else None,
    )


def detect_identifier_collision(
    definitions: Iterable[ObservableDefinition | ObservableId | str],
    *,
    alias_registry: ObservableAliasRegistry | None = None,
) -> tuple[IdentifierCollision, ...]:
    """Detect economic, methodology, normalisation, and alias identifier collisions.

    Key rule (Section 5.3):
    - Two records with the same ``observable_id`` differing *only* in provider/source
      metadata are NOT a collision (multiple providers may supply the same observable).
    - Two definitions with the same ``observable_id`` (or same normalised ID) that
      differ in ``methodology_reference`` or other economic attributes ARE collisions.
    """
    collisions: list[IdentifierCollision] = []
    by_exact_id: dict[str, list[ObservableDefinition]] = {}
    by_norm_id: dict[str, set[str]] = {}

    for item in definitions:
        if isinstance(item, ObservableDefinition):
            exact = str(item.observable_id)
            by_exact_id.setdefault(exact, []).append(item)
            norm = str(normalise_observable_id(exact))
            by_norm_id.setdefault(norm, set()).add(exact)
        else:
            exact = _text(str(item), "observable_id")
            norm = str(normalise_observable_id(exact))
            by_norm_id.setdefault(norm, set()).add(exact)

    # 1. Exact-ID economic / methodology conflicts
    for exact_id, defs in sorted(by_exact_id.items()):
        if len(defs) < 2:
            continue
        methodologies = {d.methodology_reference for d in defs}
        signatures = {_economic_signature(d) for d in defs}
        if len(methodologies) > 1:
            collisions.append(
                IdentifierCollision(
                    collision_type="methodology_collision",
                    identifier=exact_id,
                    conflicting_ids=(exact_id,),
                    message=(
                        f"Observable ID {exact_id!r} is shared by distinct benchmark methodologies: "
                        f"{sorted(str(m) for m in methodologies)}"
                    ),
                )
            )
        elif len(signatures) > 1:
            collisions.append(
                IdentifierCollision(
                    collision_type="economic_definition_collision",
                    identifier=exact_id,
                    conflicting_ids=(exact_id,),
                    message=(
                        f"Observable ID {exact_id!r} is assigned to {len(signatures)} economically "
                        "distinct observable definitions"
                    ),
                )
            )

    # 2. Normalisation collisions (distinct raw IDs collapsing to the same canonical form)
    for norm_id, raw_ids in sorted(by_norm_id.items()):
        if len(raw_ids) > 1:
            ordered = tuple(sorted(raw_ids))
            collisions.append(
                IdentifierCollision(
                    collision_type="normalisation_collision",
                    identifier=norm_id,
                    conflicting_ids=ordered,
                    message=f"Distinct observable IDs {list(ordered)} collapse to normalised ID {norm_id!r}",
                )
            )

    # 3. Alias shadowing an existing distinct canonical ID
    if alias_registry is not None:
        known_ids = set(by_exact_id.keys()) | {rid for rids in by_norm_id.values() for rid in rids}
        for alias, target in alias_registry.list_aliases().items():
            if alias in known_ids and alias != str(target):
                collisions.append(
                    IdentifierCollision(
                        collision_type="alias_shadows_canonical_id",
                        identifier=alias,
                        conflicting_ids=(alias, str(target)),
                        message=f"Alias {alias!r} points to {str(target)!r} but collides with canonical ID {alias!r}",
                    )
                )

    return tuple(collisions)

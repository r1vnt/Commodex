"""Explicit instrument dependency modelling, graph analysis, and resolution (Section 19).

Captures every upstream dependency of a commodity instrument or contract across
all 11 Section 19.1 categories (instrument, specification, calendar, convention,
benchmark, FX, quality, location, observation, payoff, lifecycle), builds
deterministic dependency graphs across nested composites, detects circular
instrument compositions, performs deterministic topological sorting, computes
SHA-256 dependency fingerprints, and resolves effective-dated / historical
references against arbitrary external providers without recursively loading
unrelated reference data.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, fields
from datetime import date, datetime
import hashlib
import heapq
from inspect import signature
import json
from types import MappingProxyType
from typing import Any

from ...core.calendar.types import UTCTimestamp
from ..specifications.identifiers import InstrumentId, _text
from .base import BaseInstrument, CompositeInstrument
from .context import (
    InstrumentContext,
    InstrumentHistoricalContext,
    InstrumentResolutionContext,
    _coerce_date,
    _coerce_utc,
    _opt_text,
)
from .contract import InstrumentContract
from .enums import DependencyType, ValidationMode, ValidationSeverity
from .exceptions import (
    CircularInstrumentDependencyError, InstrumentDependencyError,
    InstrumentProviderError, MissingInstrumentDependencyError, _chain_errors,
)
from .types import (
    InstrumentDependency,
    InstrumentValidationIssue,
    InstrumentValidationResult,
    _encode_value,
    _freeze_mapping,
)

__all__ = (
    "resolve_dependency_batch",
    # Section 19.1 & 19.2 — Enums & Graph Models
    "DependencyType",
    "DependencyStatus",
    "DependencyNode",
    "DependencyEdge",
    "DependencyGraph",
    "ResolvedDependency",
    "DependencyResolutionReport",
    # Section 19.3 — All 12 required public functions
    "get_dependencies",
    "get_direct_dependencies",
    "get_transitive_dependencies",
    "build_dependency_graph",
    "resolve_dependencies",
    "validate_dependencies",
    "get_missing_dependencies",
    "get_incompatible_dependencies",
    "get_dependants",
    "detect_dependency_cycles",
    "topological_sort",
    "get_dependency_fingerprints",
)


# ---------------------------------------------------------------------------
# Section 19.1 & 19.2 — Status & Graph Structures
# ---------------------------------------------------------------------------


class DependencyStatus(str):
    """Resolution/compatibility status of a declared instrument dependency."""

    RESOLVED = "resolved"
    UNRESOLVED = "unresolved"
    MISSING = "missing"
    INCOMPATIBLE = "incompatible"
    CIRCULAR = "circular"


_VALID_STATUSES: frozenset[str] = frozenset(
    {
        DependencyStatus.RESOLVED,
        DependencyStatus.UNRESOLVED,
        DependencyStatus.MISSING,
        DependencyStatus.INCOMPATIBLE,
        DependencyStatus.CIRCULAR,
    }
)


def _normalise_dep_type(value: DependencyType | str) -> DependencyType:
    if isinstance(value, DependencyType):
        return value
    raw = str(value).strip().lower()
    if raw == "grade":
        return DependencyType.QUALITY
    if raw == "fx_rate":
        return DependencyType.FX
    return DependencyType(raw)


def _node_key(dep_type: DependencyType | str, target_id: str) -> str:
    norm = _normalise_dep_type(dep_type)
    # Treat COMPONENT_INSTRUMENT and INSTRUMENT as the same canonical instrument node key
    prefix = DependencyType.INSTRUMENT.value if norm is DependencyType.COMPONENT_INSTRUMENT else norm.value
    return f"{prefix}:{_text(target_id, 'target_id')}"


def _instrument_node_key(target: BaseInstrument | InstrumentContract) -> str:
    if isinstance(target, InstrumentContract):
        return f"contract:{target.contract_id}"
    return f"{DependencyType.INSTRUMENT.value}:{target.instrument_id}"


def _canonical_sha256(payload: Any) -> str:
    encoded = _encode_value(payload)
    canonical = json.dumps(encoded, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _fingerprint_object(obj: Any, fallback_dep: InstrumentDependency) -> str:
    fp_fn = getattr(obj, "fingerprint", None)
    if callable(fp_fn):
        try:
            fp = fp_fn()
            if isinstance(fp, str) and fp.strip():
                return fp.strip()
        except Exception:
            pass
    to_dict_fn = getattr(obj, "to_dict", None)
    if callable(to_dict_fn):
        try:
            return _canonical_sha256(to_dict_fn())
        except Exception:
            pass
    if isinstance(obj, Mapping):
        return _canonical_sha256(obj)
    if obj is not None:
        return _canonical_sha256(
            {
                "dependency_type": fallback_dep.dependency_type,
                "target_id": fallback_dep.target_id,
                "version": _extract_object_version(obj) or fallback_dep.version,
                "repr": repr(obj),
            }
        )
    return _canonical_sha256(fallback_dep.to_dict())


def _extract_object_version(obj: Any) -> str | None:
    if obj is None:
        return None
    if isinstance(obj, Mapping):
        v = obj.get("version") or obj.get("version_id")
        return str(v) if v is not None else None
    for attr in ("version", "version_id", "specification_version"):
        v = getattr(obj, attr, None)
        if v is not None:
            return str(v)
    return None


def _extract_effective_bounds(obj: Any) -> tuple[date | None, date | None]:
    if obj is None:
        return None, None
    if isinstance(obj, Mapping):
        ef = obj.get("effective_from") or obj.get("valid_from")
        et = obj.get("effective_to") or obj.get("valid_to")
    else:
        ef = getattr(obj, "effective_from", None) or getattr(obj, "valid_from", None)
        et = getattr(obj, "effective_to", None) or getattr(obj, "valid_to", None)
    try:
        ef_d = _coerce_date(ef, "effective_from") if ef is not None else None
    except Exception:
        ef_d = None
    try:
        et_d = _coerce_date(et, "effective_to") if et is not None else None
    except Exception:
        et_d = None
    return ef_d, et_d


@dataclass(frozen=True, slots=True, kw_only=True)
class DependencyNode:
    """Node in an immutable instrument dependency graph."""

    node_id: str
    dependency_type: DependencyType
    target_id: str
    version: str | None = None
    required: bool = True
    status: str = DependencyStatus.UNRESOLVED
    fingerprint: str | None = None
    effective_date: date | None = None
    as_of: UTCTimestamp | None = None
    provider_id: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "node_id", _text(self.node_id, "node_id"))
        object.__setattr__(self, "dependency_type", _normalise_dep_type(self.dependency_type))
        object.__setattr__(self, "target_id", _text(self.target_id, "target_id"))
        object.__setattr__(self, "version", _opt_text(self.version, "version"))
        if not isinstance(self.required, bool):
            raise TypeError("required must be a bool")
        st = _text(self.status, "status").lower()
        if st not in _VALID_STATUSES:
            raise ValueError(f"Invalid dependency status: {self.status!r}")
        object.__setattr__(self, "status", st)
        object.__setattr__(self, "fingerprint", _opt_text(self.fingerprint, "fingerprint"))
        object.__setattr__(self, "effective_date", _coerce_date(self.effective_date, "effective_date"))
        object.__setattr__(self, "as_of", _coerce_utc(self.as_of, "as_of"))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata, "metadata"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "dependency_type": self.dependency_type.value,
            "target_id": self.target_id,
            "version": self.version,
            "required": self.required,
            "status": self.status,
            "fingerprint": self.fingerprint,
            "effective_date": self.effective_date.isoformat() if self.effective_date is not None else None,
            "as_of": self.as_of.isoformat() if self.as_of is not None else None,
            "provider_id": self.provider_id,
            "metadata": _encode_value(self.metadata),
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class DependencyEdge:
    """Directed edge from a dependant node to an upstream dependency node."""

    source_node_id: str
    target_node_id: str
    dependency: InstrumentDependency
    required: bool = True
    is_direct: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "source_node_id", _text(self.source_node_id, "source_node_id"))
        object.__setattr__(self, "target_node_id", _text(self.target_node_id, "target_node_id"))
        if not isinstance(self.dependency, InstrumentDependency):
            raise TypeError("dependency must be an InstrumentDependency instance")
        if not isinstance(self.required, bool):
            raise TypeError("required must be a bool")
        if not isinstance(self.is_direct, bool):
            raise TypeError("is_direct must be a bool")

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_node_id": self.source_node_id,
            "target_node_id": self.target_node_id,
            "dependency": self.dependency.to_dict(),
            "required": self.required,
            "is_direct": self.is_direct,
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class DependencyGraph:
    """Immutable, deterministically ordered directed dependency graph (Section 19.2)."""

    root_id: str
    nodes: Mapping[str, DependencyNode]
    edges: tuple[DependencyEdge, ...] = ()
    cycles: tuple[tuple[str, ...], ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "root_id", _text(self.root_id, "root_id"))
        ordered = MappingProxyType({k: self.nodes[k] for k in sorted(self.nodes)})
        object.__setattr__(self, "nodes", ordered)
        edge_tuple = tuple(
            sorted(
                self.edges,
                key=lambda e: (e.source_node_id, e.target_node_id, e.dependency.dependency_id),
            )
        )
        object.__setattr__(self, "edges", edge_tuple)
        object.__setattr__(self, "cycles", tuple(tuple(c) for c in self.cycles))

    @property
    def has_cycles(self) -> bool:
        return bool(self.cycles)

    @property
    def node_ids(self) -> tuple[str, ...]:
        return tuple(self.nodes.keys())

    def to_dict(self) -> dict[str, Any]:
        return {
            "root_id": self.root_id,
            "nodes": {k: v.to_dict() for k, v in self.nodes.items()},
            "edges": [e.to_dict() for e in self.edges],
            "cycles": [list(c) for c in self.cycles],
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedDependency:
    """Resolution record with explicit diagnostics and SHA-256 fingerprint."""

    dependency: InstrumentDependency
    status: str
    resolved_object: Any = None
    resolved_version: str | None = None
    fingerprint: str | None = None
    effective_date: date | None = None
    as_of: UTCTimestamp | None = None
    provider_id: str | None = None
    diagnostic: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.dependency, InstrumentDependency):
            raise TypeError("dependency must be an InstrumentDependency instance")
        st = _text(self.status, "status").lower()
        if st not in _VALID_STATUSES:
            raise ValueError(f"Invalid dependency status: {self.status!r}")
        object.__setattr__(self, "status", st)
        object.__setattr__(self, "resolved_version", _opt_text(self.resolved_version, "resolved_version"))
        object.__setattr__(self, "fingerprint", _opt_text(self.fingerprint, "fingerprint"))
        object.__setattr__(self, "effective_date", _coerce_date(self.effective_date, "effective_date"))
        object.__setattr__(self, "as_of", _coerce_utc(self.as_of, "as_of"))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        if not isinstance(self.diagnostic, str):
            raise TypeError("diagnostic must be a string")

    def to_dict(self) -> dict[str, Any]:
        return {
            "dependency": self.dependency.to_dict(),
            "status": self.status,
            "resolved_version": self.resolved_version,
            "fingerprint": self.fingerprint,
            "effective_date": self.effective_date.isoformat() if self.effective_date is not None else None,
            "as_of": self.as_of.isoformat() if self.as_of is not None else None,
            "provider_id": self.provider_id,
            "diagnostic": self.diagnostic,
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class DependencyResolutionReport:
    """Aggregated result of resolving an instrument's declared dependencies."""

    root_id: str
    resolved: tuple[ResolvedDependency, ...] = ()
    missing: tuple[ResolvedDependency, ...] = ()
    incompatible: tuple[ResolvedDependency, ...] = ()
    effective_date: date | None = None
    as_of: UTCTimestamp | None = None
    fingerprints: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "root_id", _text(self.root_id, "root_id"))
        object.__setattr__(self, "resolved", tuple(self.resolved))
        object.__setattr__(self, "missing", tuple(self.missing))
        object.__setattr__(self, "incompatible", tuple(self.incompatible))
        object.__setattr__(self, "effective_date", _coerce_date(self.effective_date, "effective_date"))
        object.__setattr__(self, "as_of", _coerce_utc(self.as_of, "as_of"))
        object.__setattr__(
            self,
            "fingerprints",
            MappingProxyType({str(k): str(v) for k, v in sorted(self.fingerprints.items())}),
        )

    @property
    def is_complete(self) -> bool:
        return not any(m.dependency.required for m in self.missing) and not self.incompatible

    def to_dict(self) -> dict[str, Any]:
        return {
            "root_id": self.root_id,
            "is_complete": self.is_complete,
            "resolved": [r.to_dict() for r in self.resolved],
            "missing": [m.to_dict() for m in self.missing],
            "incompatible": [i.to_dict() for i in self.incompatible],
            "effective_date": self.effective_date.isoformat() if self.effective_date is not None else None,
            "as_of": self.as_of.isoformat() if self.as_of is not None else None,
            "fingerprints": dict(self.fingerprints),
        }


# ---------------------------------------------------------------------------
# Provider lookup helpers (lazy, targeted, arbitrary provider implementations)
# ---------------------------------------------------------------------------


def _extract_context_dates(
    context: InstrumentContext | InstrumentResolutionContext | InstrumentHistoricalContext | None,
) -> tuple[date | None, UTCTimestamp | None]:
    if context is None:
        return None, None
    eff = getattr(context, "effective_date", None)
    as_of = getattr(context, "as_of", None)
    if eff is None and as_of is not None:
        eff = as_of.value.date()
    return eff, as_of


def _candidate_providers(
    dep_type: DependencyType,
    context: InstrumentContext | InstrumentResolutionContext | InstrumentHistoricalContext | None,
    providers: Mapping[Any, Any] | Iterable[Any] | Any | None,
) -> list[Any]:
    out: list[Any] = []
    if providers is not None:
        if isinstance(providers, Mapping):
            # DependencyType is a StrEnum. Enum and string keys address the same entry.
            if providers.get(dep_type.value) is not None:
                out.append(providers[dep_type.value])
            if dep_type is DependencyType.COMPONENT_INSTRUMENT:
                fallback = providers.get(DependencyType.INSTRUMENT.value)
                if fallback is not None:
                    out.append(fallback)
            if "*" in providers and providers["*"] is not None:
                out.append(providers["*"])
        elif isinstance(providers, (list, tuple, set)):
            out.extend(p for p in providers if p is not None)
        else:
            out.append(providers)

    if context is not None:
        ctx_attr_map = {
            DependencyType.SPECIFICATION: ("specification_resolver",),
            DependencyType.CALENDAR: ("calendar_resolver",),
            DependencyType.CONVENTION: ("convention_resolver",),
            DependencyType.INSTRUMENT: ("instrument_resolver",),
            DependencyType.COMPONENT_INSTRUMENT: ("instrument_resolver",),
            DependencyType.OBSERVATION: ("observation_resolver", "benchmark_resolver"),
            DependencyType.BENCHMARK: ("benchmark_resolver", "observation_resolver", "convention_resolver"),
            DependencyType.FX: ("fx_resolver", "observation_resolver"),
            DependencyType.QUALITY: ("quality_resolver", "specification_resolver"),
            DependencyType.LOCATION: ("location_resolver", "specification_resolver"),
            DependencyType.PAYOFF: ("payoff_resolver",),
            DependencyType.LIFECYCLE: ("lifecycle_resolver",),
            DependencyType.UNDERLYING: ("instrument_resolver", "specification_resolver"),
        }
        for attr in ctx_attr_map.get(dep_type, ()):
            res = getattr(context, attr, None)
            if res is not None and res not in out:
                out.append(res)
    return out


def _provider_context(context: InstrumentContext | None) -> InstrumentResolutionContext | None:
    if context is None or isinstance(context, InstrumentResolutionContext):
        return context
    if isinstance(context, InstrumentHistoricalContext):
        return context.to_resolution_context()
    return InstrumentResolutionContext(**{
        item.name: getattr(context, item.name)
        for item in fields(InstrumentResolutionContext) if hasattr(context, item.name)
    })


@_chain_errors(InstrumentProviderError)
def _invoke_provider(
    provider: Any,
    dep: InstrumentDependency,
    dep_type: DependencyType,
    *,
    context: InstrumentContext | None,
    effective_date: date | None,
    as_of: UTCTimestamp | None,
) -> tuple[bool, Any, str | None]:
    """Query a single provider strictly for ``dep.target_id`` without loading unrelated data."""
    pid = getattr(provider, "provider_id", None)
    provider_id = str(pid) if pid is not None else type(provider).__name__

    # Plain mapping provider (e.g. dict of id -> obj or (type, id) -> obj)
    if isinstance(provider, Mapping):
        for k in (
            (dep_type.value, dep.target_id, dep.version),
            (dep_type.value, dep.target_id),
            f"{dep_type.value}:{dep.target_id}",
            dep.target_id,
        ):
            if k in provider and provider[k] is not None:
                return True, provider[k], provider_id
        return False, None, provider_id

    # Dedicated typed methods first, then generic resolve/get
    method_names = (
        f"get_{dep_type.value}",
        f"resolve_{dep_type.value}",
        "resolve_dependency",
        "resolve",
        "get",
    )
    if dep_type is DependencyType.COMPONENT_INSTRUMENT:
        method_names = ("get_instrument", "resolve_instrument") + method_names

    kwargs_variants = (
        {"version": dep.version, "effective_date": effective_date, "as_of": as_of, "dependency_type": dep_type.value},
        {"version": dep.version, "effective_date": effective_date, "as_of": as_of},
        {"effective_date": effective_date, "as_of": as_of},
        {"version": dep.version},
        {},
    )
    for m in method_names:
        fn = getattr(provider, m, None)
        if not callable(fn):
            continue
        if m == "get_instrument":
            # Preserve the context for structural providers. Older adapters
            # accept individual date/version keywords instead.
            try:
                accepts_context = "context" in signature(fn).parameters
            except (TypeError, ValueError):
                accepts_context = False
            if accepts_context:
                try:
                    res = fn(InstrumentId(dep.target_id), context=_provider_context(context))
                except KeyError:
                    continue
                if res is not None:
                    return True, res, provider_id
                continue
        for kw in kwargs_variants:
            try:
                res = fn(dep.target_id, **kw)
                if res is not None:
                    return True, res, provider_id
                # Valid signature returned None -> target not found in this provider
                break
            except TypeError:
                continue
            except KeyError:
                break

    if callable(provider):
        for kw in kwargs_variants:
            try:
                res = provider(dep.target_id, **kw)
                if res is not None:
                    return True, res, provider_id
                break
            except TypeError:
                continue
            except KeyError:
                break

    return False, None, provider_id


# ---------------------------------------------------------------------------
# Direct dependency extraction across all 11 categories (Section 19.1)
# ---------------------------------------------------------------------------


def _merge_deps(items: Iterable[InstrumentDependency]) -> tuple[InstrumentDependency, ...]:
    """Deduplicate deterministically while preserving required=True precedence if any edge is required."""
    by_key: dict[tuple[str, str, str | None], InstrumentDependency] = {}
    order: list[tuple[str, str, str | None]] = []
    for dep in items:
        norm_type = _normalise_dep_type(dep.dependency_type).value
        key = (norm_type, dep.target_id, dep.version)
        if key not in by_key:
            by_key[key] = InstrumentDependency(
                dependency_id=dep.dependency_id,
                dependency_type=norm_type,
                target_id=dep.target_id,
                version=dep.version,
                required=dep.required,
                description=dep.description,
            )
            order.append(key)
        else:
            existing = by_key[key]
            if dep.required and not existing.required:
                by_key[key] = InstrumentDependency(
                    dependency_id=existing.dependency_id,
                    dependency_type=existing.dependency_type,
                    target_id=existing.target_id,
                    version=existing.version,
                    required=True,
                    description=existing.description or dep.description,
                )
    return tuple(by_key[k] for k in order)


def get_direct_dependencies(
    target: BaseInstrument | InstrumentContract,
) -> tuple[InstrumentDependency, ...]:
    """Return all explicit direct upstream dependencies declared on an instrument or contract (Section 19.3)."""
    collected: list[InstrumentDependency] = []

    if isinstance(target, InstrumentContract):
        collected.append(
            InstrumentDependency(
                dependency_id=f"INST:{target.instrument_reference.instrument_id}",
                dependency_type=DependencyType.INSTRUMENT.value,
                target_id=str(target.instrument_reference.instrument_id),
                version=str(target.instrument_reference.version) if target.instrument_reference.version else None,
                required=True,
                description="Underlying instrument referenced by contractual instance",
            )
        )
        if target.instrument_reference.specification_reference is not None:
            sr = target.instrument_reference.specification_reference
            collected.append(
                InstrumentDependency(
                    dependency_id=f"SPEC:{sr.specification_id}",
                    dependency_type=DependencyType.SPECIFICATION.value,
                    target_id=str(sr.specification_id),
                    version=sr.version,
                    required=True,
                )
            )
        _collect_terms_deps(target.terms, collected)
        if target.instrument is not None:
            collected.extend(get_direct_dependencies(target.instrument))
        return _merge_deps(collected)

    if not isinstance(target, BaseInstrument):
        raise TypeError(f"Unsupported target for get_direct_dependencies: {type(target).__name__}")

    # 1. Specification
    sr = target.specification_reference
    collected.append(
        InstrumentDependency(
            dependency_id=f"SPEC:{sr.specification_id}",
            dependency_type=DependencyType.SPECIFICATION.value,
            target_id=str(sr.specification_id),
            version=sr.version,
            required=True,
            description="Product/instrument specification",
        )
    )

    # 2. Calendars
    for cal_ref in target.get_calendar_references():
        collected.append(
            InstrumentDependency(
                dependency_id=f"CAL:{cal_ref.calendar_id}",
                dependency_type=DependencyType.CALENDAR.value,
                target_id=cal_ref.calendar_id,
                version=cal_ref.version,
                required=True,
                description=f"Calendar ({cal_ref.role or 'general'})",
            )
        )

    # 3. Conventions
    for conv_ref in target.get_convention_references():
        collected.append(
            InstrumentDependency(
                dependency_id=f"CONV:{conv_ref.convention_id}",
                dependency_type=DependencyType.CONVENTION.value,
                target_id=str(conv_ref.convention_id),
                version=str(conv_ref.version) if conv_ref.version is not None else None,
                required=True,
                description="Market convention",
            )
        )

    # 4. Lifecycle
    if target.lifecycle_reference is not None:
        lr = target.lifecycle_reference
        collected.append(
            InstrumentDependency(
                dependency_id=f"LC:{lr.lifecycle_id}",
                dependency_type=DependencyType.LIFECYCLE.value,
                target_id=str(lr.lifecycle_id),
                version=lr.version,
                required=True,
                description="Instrument lifecycle definition",
            )
        )

    # 5. Underlyings (instruments, benchmarks, specifications, quality grades, locations, calendars)
    def iter_legs(legs):
        for leg in legs:
            yield leg
            yield from iter_legs(leg.child_legs)

    legs = tuple(iter_legs((*getattr(target, "legs", ()), *target.terms.legs)))
    nested = getattr(target.terms.underlying, "underlying_references", ())
    leg_refs = (ref for leg in legs for ref in leg.underlying_references)
    for u in (*target.underlying_references, *nested, *leg_refs):
        if u.instrument_id is not None:
            collected.append(
                InstrumentDependency(
                    dependency_id=f"INST:{u.instrument_id}",
                    dependency_type=DependencyType.INSTRUMENT.value,
                    target_id=str(u.instrument_id),
                    version=u.version,
                    required=True,
                    description=f"Underlying instrument ({u.underlying_type.value})",
                )
            )
        if u.benchmark_id is not None:
            collected.append(
                InstrumentDependency(
                    dependency_id=f"BM:{u.benchmark_id}",
                    dependency_type=DependencyType.BENCHMARK.value,
                    target_id=u.benchmark_id,
                    version=u.version,
                    required=True,
                    description="Underlying benchmark reference",
                )
            )
        if u.specification_reference is not None:
            collected.append(
                InstrumentDependency(
                    dependency_id=f"SPEC:{u.specification_reference.specification_id}",
                    dependency_type=DependencyType.SPECIFICATION.value,
                    target_id=str(u.specification_reference.specification_id),
                    version=u.specification_reference.version,
                    required=True,
                )
            )
        meta = u.metadata
        if meta.get("grade_id"):
            collected.append(
                InstrumentDependency(
                    dependency_id=f"QUAL:{meta['grade_id']}",
                    dependency_type=DependencyType.QUALITY.value,
                    target_id=str(meta["grade_id"]),
                    required=True,
                )
            )
        if meta.get("location_id"):
            collected.append(
                InstrumentDependency(
                    dependency_id=f"LOC:{meta['location_id']}",
                    dependency_type=DependencyType.LOCATION.value,
                    target_id=str(meta["location_id"]),
                    required=True,
                )
            )
        if meta.get("calendar_id"):
            collected.append(
                InstrumentDependency(
                    dependency_id=f"CAL:{meta['calendar_id']}",
                    dependency_type=DependencyType.CALENDAR.value,
                    target_id=str(meta["calendar_id"]),
                    required=True,
                )
            )
        if meta.get("observation_id"):
            collected.append(
                InstrumentDependency(
                    dependency_id=f"OBS:{meta['observation_id']}",
                    dependency_type=DependencyType.OBSERVATION.value,
                    target_id=str(meta["observation_id"]),
                    required=True,
                )
            )

    # 6. Observations declared via BaseInstrument.get_required_observations()
    for obs in target.get_required_observations():
        collected.append(
            InstrumentDependency(
                dependency_id=f"OBS:{obs.reference_id}",
                dependency_type=DependencyType.OBSERVATION.value,
                target_id=obs.reference_id,
                version=obs.observation_reference.version if obs.observation_reference else None,
                required=obs.required,
                description=obs.description or f"Observation ({obs.observation_type})",
            )
        )
        # get_calendar_references() above already includes observation calendars
        # and preserves any explicit version pinned by the terms.

    # 7. Legs (MultiLegInstrument / legs attribute)
    for leg in legs:
        if getattr(leg, "instrument_reference", None) is not None:
            ir = leg.instrument_reference
            collected.append(
                InstrumentDependency(
                    dependency_id=f"INST:{ir.instrument_id}",
                    dependency_type=DependencyType.INSTRUMENT.value,
                    target_id=str(ir.instrument_id),
                    version=str(ir.version) if ir.version else None,
                    required=True,
                    description=f"Leg {leg.leg_id} instrument reference",
                )
            )
        if getattr(leg, "payoff_reference", None) is not None:
            pr = leg.payoff_reference
            collected.append(
                InstrumentDependency(
                    dependency_id=f"PAYOFF:{pr.payoff_id}",
                    dependency_type=DependencyType.PAYOFF.value,
                    target_id=pr.payoff_id,
                    version=pr.version,
                    required=True,
                )
            )

    # 8. CompositeInstrument direct components
    if isinstance(target, CompositeInstrument):
        for comp in target.components:
            collected.append(
                InstrumentDependency(
                    dependency_id=f"INST:{comp.instrument_id}",
                    dependency_type=DependencyType.INSTRUMENT.value,
                    target_id=str(comp.instrument_id),
                    version=str(comp.version),
                    required=True,
                    description="Direct child component of composite instrument",
                )
            )

    # 9. Terms (FX, quality, location, payoff, extra explicit dependencies)
    _collect_terms_deps(target.terms, collected)

    # 10. Explicit dependencies declared directly on BaseInstrument.dependencies
    for dep in target.dependencies:
        collected.append(dep)

    return _merge_deps(collected)


def _collect_terms_deps(terms: Any, collected: list[InstrumentDependency]) -> None:
    if terms is None:
        return
    params = getattr(terms, "parameters", {}) or {}
    if not isinstance(params, Mapping):
        return

    for ref in getattr(terms.lifecycle, "calendar_references", ()):
        collected.append(InstrumentDependency(
            dependency_id=f"CAL:{ref.calendar_id}", dependency_type=DependencyType.CALENDAR.value,
            target_id=ref.calendar_id, version=ref.version,
        ))
    for section in (terms.pricing, terms.delivery, terms.settlement, terms.settlement_definition,
                    terms.payment, terms.lifecycle, *terms.obligations):
        for field in ("averaging_convention_id", "payment_convention_id", "nomination_convention_id"):
            convention_id = getattr(section, field, None)
            if convention_id:
                collected.append(InstrumentDependency(
                    dependency_id=f"CONV:{convention_id}", dependency_type=DependencyType.CONVENTION.value,
                    target_id=convention_id,
                ))
        for attr, key, kind in (
            ("benchmark_reference", "benchmark_id", DependencyType.BENCHMARK),
            ("location_reference", "location_id", DependencyType.LOCATION),
            ("grade_reference", "grade_id", DependencyType.QUALITY),
            ("calendar_reference", "calendar_id", DependencyType.CALENDAR),
            ("convention_reference", "convention_id", DependencyType.CONVENTION),
            ("lifecycle_reference", "lifecycle_id", DependencyType.LIFECYCLE),
        ):
            ref = getattr(section, attr, None)
            if ref is not None:
                target = str(getattr(ref, key))
                collected.append(InstrumentDependency(
                    dependency_id=f"{kind.value}:{target}", dependency_type=kind.value,
                    target_id=target, version=getattr(ref, "version", None),
                ))
    fx_ref = params.get("fx_reference") or getattr(terms.currency_terms, "fx_reference_id", None)
    if fx_ref:
        collected.append(
            InstrumentDependency(
                dependency_id=f"FX:{fx_ref}",
                dependency_type=DependencyType.FX.value,
                target_id=str(fx_ref),
                required=bool(params.get("fx_required", True)),
                description="Currency conversion FX reference",
            )
        )
    qual_ref = params.get("quality_reference") or params.get("grade_id")
    if qual_ref:
        collected.append(
            InstrumentDependency(
                dependency_id=f"QUAL:{qual_ref}",
                dependency_type=DependencyType.QUALITY.value,
                target_id=str(qual_ref),
                required=bool(params.get("quality_required", True)),
                description="Contractual commodity quality grade",
            )
        )
    loc_ref = params.get("location_reference") or params.get("delivery_location")
    if loc_ref:
        collected.append(
            InstrumentDependency(
                dependency_id=f"LOC:{loc_ref}",
                dependency_type=DependencyType.LOCATION.value,
                target_id=str(loc_ref),
                required=bool(params.get("location_required", True)),
                description="Approved delivery/pricing location",
            )
        )
    payoff_ref = params.get("payoff_reference")
    if payoff_ref:
        if isinstance(payoff_ref, Mapping):
            pid = str(payoff_ref["payoff_id"])
            pver = payoff_ref.get("version")
        else:
            pid = payoff_ref.payoff_id if hasattr(payoff_ref, "payoff_id") else str(payoff_ref)
            pver = getattr(payoff_ref, "version", None)
        collected.append(
            InstrumentDependency(
                dependency_id=f"PAYOFF:{pid}",
                dependency_type=DependencyType.PAYOFF.value,
                target_id=pid,
                version=str(pver) if pver is not None else None,
                required=True,
                description="Registered payoff expression",
            )
        )
    bm_ref = params.get("benchmark_reference") or params.get("benchmark_id")
    if bm_ref:
        bid = bm_ref.benchmark_id if hasattr(bm_ref, "benchmark_id") else str(bm_ref)
        collected.append(
            InstrumentDependency(
                dependency_id=f"BM:{bid}",
                dependency_type=DependencyType.BENCHMARK.value,
                target_id=bid,
                required=True,
            )
        )
    extra_deps = params.get("dependencies")
    if isinstance(extra_deps, (list, tuple)):
        for item in extra_deps:
            if isinstance(item, InstrumentDependency):
                collected.append(item)
            elif isinstance(item, Mapping):
                collected.append(InstrumentDependency.from_dict(item))


# ---------------------------------------------------------------------------
# Section 19.3 — All 12 Required Public Functions
# ---------------------------------------------------------------------------


def get_transitive_dependencies(
    target: BaseInstrument | InstrumentContract,
    *,
    context: InstrumentContext | InstrumentResolutionContext | InstrumentHistoricalContext | None = None,
    providers: Mapping[Any, Any] | Iterable[Any] | Any | None = None,
    max_depth: int = 32,
) -> tuple[InstrumentDependency, ...]:
    """Return direct and transitive upstream dependencies across nested composites and linked instruments."""
    if max_depth < 0:
        raise ValueError("max_depth must be >= 0")
    eff_date, as_of = _extract_context_dates(context)
    all_deps: list[InstrumentDependency] = []
    visited_instruments: set[str] = set()

    def _walk(obj: BaseInstrument | InstrumentContract, depth: int) -> None:
        key = _instrument_node_key(obj)
        if key in visited_instruments or depth > max_depth:
            return
        visited_instruments.add(key)

        direct = get_direct_dependencies(obj)
        all_deps.extend(direct)

        if depth == max_depth:
            return

        # 1. Nested embedded CompositeInstrument components
        if isinstance(obj, CompositeInstrument):
            for child in obj.components:
                _walk(child, depth + 1)

        # 2. InstrumentContract embedded instrument
        if isinstance(obj, InstrumentContract) and obj.instrument is not None:
            _walk(obj.instrument, depth + 1)

        # 3. Linked instrument dependencies resolved lazily via context / providers
        for dep in direct:
            dtype = _normalise_dep_type(dep.dependency_type)
            if dtype in {DependencyType.INSTRUMENT, DependencyType.COMPONENT_INSTRUMENT}:
                child_key = _node_key(DependencyType.INSTRUMENT, dep.target_id)
                if child_key in visited_instruments:
                    continue
                for prov in _candidate_providers(DependencyType.INSTRUMENT, context, providers):
                    found, resolved_obj, _ = _invoke_provider(
                        prov, dep, DependencyType.INSTRUMENT, context=context, effective_date=eff_date, as_of=as_of
                    )
                    if found and isinstance(resolved_obj, (BaseInstrument, InstrumentContract)):
                        _walk(resolved_obj, depth + 1)
                        break

    _walk(target, 0)
    return _merge_deps(all_deps)


def get_dependencies(
    target: BaseInstrument | InstrumentContract,
    *,
    transitive: bool = True,
    required_only: bool = False,
    dependency_types: Iterable[DependencyType | str] | None = None,
    context: InstrumentContext | InstrumentResolutionContext | InstrumentHistoricalContext | None = None,
    providers: Mapping[Any, Any] | Iterable[Any] | Any | None = None,
) -> tuple[InstrumentDependency, ...]:
    """Return declared dependencies (direct or transitive), optionally filtered by requirement or category."""
    deps = (
        get_transitive_dependencies(target, context=context, providers=providers)
        if transitive
        else get_direct_dependencies(target)
    )
    if required_only:
        deps = tuple(d for d in deps if d.required)
    if dependency_types is not None:
        allowed = {_normalise_dep_type(t).value for t in dependency_types}
        deps = tuple(d for d in deps if _normalise_dep_type(d.dependency_type).value in allowed)
    return deps


def build_dependency_graph(
    target: BaseInstrument | InstrumentContract | Iterable[BaseInstrument | InstrumentContract],
    *,
    context: InstrumentContext | InstrumentResolutionContext | InstrumentHistoricalContext | None = None,
    providers: Mapping[Any, Any] | Iterable[Any] | Any | None = None,
    include_transitive: bool = True,
) -> DependencyGraph:
    """Build an immutable directed dependency graph covering nested composites and cycle detection."""
    eff_date, as_of = _extract_context_dates(context)
    roots: list[BaseInstrument | InstrumentContract] = (
        [target] if isinstance(target, (BaseInstrument, InstrumentContract)) else list(target)
    )
    if not roots:
        raise ValueError("build_dependency_graph requires at least one instrument or contract")

    root_id = _instrument_node_key(roots[0]) if len(roots) == 1 else "FOREST"
    nodes: dict[str, DependencyNode] = {}
    edges: list[DependencyEdge] = []
    seen_edges: set[tuple[str, str, str]] = set()
    visited_expanded: set[str] = set()

    # Pre-index all explicitly passed instruments so cross-references between them connect directly
    local_instruments: dict[str, BaseInstrument | InstrumentContract] = {}
    for r in roots:
        local_instruments[_instrument_node_key(r)] = r
        if isinstance(r, BaseInstrument):
            local_instruments[str(r.instrument_id)] = r

    def _ensure_root_node(obj: BaseInstrument | InstrumentContract) -> str:
        nk = _instrument_node_key(obj)
        if nk not in nodes:
            if isinstance(obj, InstrumentContract):
                nodes[nk] = DependencyNode(
                    node_id=nk,
                    dependency_type=DependencyType.INSTRUMENT,
                    target_id=str(obj.contract_id),
                    version=str(obj.version),
                    required=True,
                    status=DependencyStatus.RESOLVED,
                    fingerprint=_fingerprint_object(
                        obj,
                        InstrumentDependency(
                            dependency_id=f"CONTRACT:{obj.contract_id}",
                            dependency_type=DependencyType.INSTRUMENT.value,
                            target_id=str(obj.contract_id),
                            version=str(obj.version),
                        ),
                    ),
                    effective_date=eff_date,
                    as_of=as_of,
                )
            else:
                nodes[nk] = DependencyNode(
                    node_id=nk,
                    dependency_type=DependencyType.INSTRUMENT,
                    target_id=str(obj.instrument_id),
                    version=str(obj.version),
                    required=True,
                    status=DependencyStatus.RESOLVED,
                    fingerprint=obj.fingerprint(),
                    effective_date=eff_date,
                    as_of=as_of,
                )
        return nk

    def _expand(obj: BaseInstrument | InstrumentContract, is_root: bool) -> None:
        src_key = _ensure_root_node(obj)
        if src_key in visited_expanded:
            return
        visited_expanded.add(src_key)

        direct = get_direct_dependencies(obj)
        for dep in direct:
            dtype = _normalise_dep_type(dep.dependency_type)
            tgt_key = _node_key(dtype, dep.target_id)
            if tgt_key not in nodes:
                nodes[tgt_key] = DependencyNode(
                    node_id=tgt_key,
                    dependency_type=dtype,
                    target_id=dep.target_id,
                    version=dep.version,
                    required=dep.required,
                    status=DependencyStatus.UNRESOLVED,
                    effective_date=eff_date,
                    as_of=as_of,
                )
            elif dep.required and not nodes[tgt_key].required:
                existing = nodes[tgt_key]
                nodes[tgt_key] = DependencyNode(
                    node_id=existing.node_id,
                    dependency_type=existing.dependency_type,
                    target_id=existing.target_id,
                    version=existing.version or dep.version,
                    required=True,
                    status=existing.status,
                    fingerprint=existing.fingerprint,
                    effective_date=existing.effective_date,
                    as_of=existing.as_of,
                    provider_id=existing.provider_id,
                    metadata=existing.metadata,
                )

            edge_sig = (src_key, tgt_key, dep.dependency_id)
            if edge_sig not in seen_edges:
                seen_edges.add(edge_sig)
                edges.append(
                    DependencyEdge(
                        source_node_id=src_key,
                        target_node_id=tgt_key,
                        dependency=dep,
                        required=dep.required,
                        is_direct=is_root,
                    )
                )

            if include_transitive and dtype in {DependencyType.INSTRUMENT, DependencyType.COMPONENT_INSTRUMENT}:
                next_obj: BaseInstrument | InstrumentContract | None = (
                    local_instruments.get(tgt_key) or local_instruments.get(dep.target_id)
                )
                if next_obj is None:
                    for prov in _candidate_providers(DependencyType.INSTRUMENT, context, providers):
                        found, resolved_obj, _ = _invoke_provider(
                            prov, dep, DependencyType.INSTRUMENT, context=context, effective_date=eff_date, as_of=as_of
                        )
                        if found and isinstance(resolved_obj, (BaseInstrument, InstrumentContract)):
                            next_obj = resolved_obj
                            break
                if next_obj is not None:
                    _expand(next_obj, is_root=False)

        if include_transitive and isinstance(obj, CompositeInstrument):
            for comp in obj.components:
                _expand(comp, is_root=False)

    for r in roots:
        _expand(r, is_root=True)

    prelim = DependencyGraph(root_id=root_id, nodes=nodes, edges=tuple(edges), cycles=())
    cycles = detect_dependency_cycles(prelim)
    if not cycles:
        return prelim

    cycle_nodes = {nid for cyc in cycles for nid in cyc}
    updated_nodes = dict(nodes)
    for nid in cycle_nodes:
        if nid in updated_nodes:
            n = updated_nodes[nid]
            updated_nodes[nid] = DependencyNode(
                node_id=n.node_id,
                dependency_type=n.dependency_type,
                target_id=n.target_id,
                version=n.version,
                required=n.required,
                status=DependencyStatus.CIRCULAR,
                fingerprint=n.fingerprint,
                effective_date=n.effective_date,
                as_of=n.as_of,
                provider_id=n.provider_id,
                metadata=n.metadata,
            )
    return DependencyGraph(root_id=root_id, nodes=updated_nodes, edges=tuple(edges), cycles=cycles)


def detect_dependency_cycles(
    graph_or_target: DependencyGraph | BaseInstrument | InstrumentContract | Iterable[BaseInstrument | InstrumentContract],
    *,
    context: InstrumentContext | InstrumentResolutionContext | InstrumentHistoricalContext | None = None,
    providers: Mapping[Any, Any] | Iterable[Any] | Any | None = None,
) -> tuple[tuple[str, ...], ...]:
    """Deterministically detect all directed cycles in an instrument dependency graph."""
    graph = (
        graph_or_target
        if isinstance(graph_or_target, DependencyGraph)
        else build_dependency_graph(graph_or_target, context=context, providers=providers, include_transitive=True)
    )
    adj: dict[str, list[str]] = {nid: [] for nid in graph.nodes}
    for edge in graph.edges:
        adj.setdefault(edge.source_node_id, []).append(edge.target_node_id)
    for nid in adj:
        adj[nid] = sorted(set(adj[nid]))

    found_cycles: set[tuple[str, ...]] = set()
    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done
    stack: list[str] = []

    def _canonical_cycle(cyc: list[str]) -> tuple[str, ...]:
        # Rotate so the lexicographically smallest node starts the cycle, then close loop
        min_idx = min(range(len(cyc)), key=lambda i: cyc[i])
        rotated = cyc[min_idx:] + cyc[:min_idx]
        return tuple(rotated + [rotated[0]])

    def _dfs(u: str) -> None:
        state[u] = 1
        stack.append(u)
        for v in adj.get(u, ()):
            st = state.get(v, 0)
            if st == 1:
                idx = stack.index(v)
                found_cycles.add(_canonical_cycle(stack[idx:]))
            elif st == 0:
                _dfs(v)
        stack.pop()
        state[u] = 2

    for nid in sorted(adj):
        if state.get(nid, 0) == 0:
            _dfs(nid)

    return tuple(sorted(found_cycles))


def topological_sort(
    graph_or_target: DependencyGraph | BaseInstrument | InstrumentContract | Iterable[BaseInstrument | InstrumentContract],
    *,
    context: InstrumentContext | InstrumentResolutionContext | InstrumentHistoricalContext | None = None,
    providers: Mapping[Any, Any] | Iterable[Any] | Any | None = None,
) -> tuple[str, ...]:
    """Return deterministic topological order (upstream dependencies before dependants).

    Raises ``ValueError`` with the exact cycle path if the graph contains a cycle.
    """
    graph = (
        graph_or_target
        if isinstance(graph_or_target, DependencyGraph)
        else build_dependency_graph(graph_or_target, context=context, providers=providers, include_transitive=True)
    )
    cycles = graph.cycles or detect_dependency_cycles(graph)
    if cycles:
        formatted = " -> ".join(cycles[0])
        raise CircularInstrumentDependencyError(f"Cannot topologically sort cyclic dependency graph: {formatted}")

    # Edge (source -> target) means source depends on target, so target must precede source
    dependants_map: dict[str, set[str]] = {nid: set() for nid in graph.nodes}
    in_degree: dict[str, int] = {nid: 0 for nid in graph.nodes}
    seen_pairs: set[tuple[str, str]] = set()
    for edge in graph.edges:
        pair = (edge.target_node_id, edge.source_node_id)
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        dependants_map.setdefault(edge.target_node_id, set()).add(edge.source_node_id)
        in_degree[edge.source_node_id] = in_degree.get(edge.source_node_id, 0) + 1

    heap: list[str] = [nid for nid, deg in in_degree.items() if deg == 0]
    heapq.heapify(heap)
    order: list[str] = []

    while heap:
        curr = heapq.heappop(heap)
        order.append(curr)
        for dep_node in sorted(dependants_map.get(curr, ())):
            in_degree[dep_node] -= 1
            if in_degree[dep_node] == 0:
                heapq.heappush(heap, dep_node)

    if len(order) != len(graph.nodes):
        raise CircularInstrumentDependencyError("Cannot topologically sort cyclic dependency graph")
    return tuple(order)


def resolve_dependencies(
    target: BaseInstrument | InstrumentContract,
    *,
    context: InstrumentContext | InstrumentResolutionContext | InstrumentHistoricalContext | None = None,
    providers: Mapping[Any, Any] | Iterable[Any] | Any | None = None,
    include_transitive: bool = True,
    allow_unresolved: bool = True,
) -> DependencyResolutionReport:
    """Resolve declared dependencies lazily against context/providers, preserving effective dates and historical versions."""
    eff_date, as_of = _extract_context_dates(context)
    deps = get_dependencies(
        target,
        transitive=include_transitive,
        context=context,
        providers=providers,
    )
    root_id = _instrument_node_key(target)

    resolved: list[ResolvedDependency] = []
    missing: list[ResolvedDependency] = []
    incompatible: list[ResolvedDependency] = []
    fingerprints: dict[str, str] = {}

    for dep in deps:
        dtype = _normalise_dep_type(dep.dependency_type)
        node_key = _node_key(dtype, dep.target_id)
        cands = _candidate_providers(dtype, context, providers)

        found_obj: Any = None
        found = False
        used_provider: str | None = None
        for prov in cands:
            ok, obj, pid = _invoke_provider(prov, dep, dtype, context=context, effective_date=eff_date, as_of=as_of)
            if dtype is DependencyType.OBSERVATION:
                value = obj.get("value", obj) if isinstance(obj, Mapping) else getattr(obj, "value", obj)
                if value is None:
                    continue
            if ok and obj is not None:
                found = True
                found_obj = obj
                used_provider = pid
                break

        if not found:
            status = DependencyStatus.MISSING if dep.required else DependencyStatus.UNRESOLVED
            diag = (
                f"Missing {'required' if dep.required else 'optional'} {dtype.value} dependency "
                f"{dep.target_id!r}"
                + (f" (version={dep.version!r})" if dep.version else "")
                + (f" effective_date={eff_date.isoformat()}" if eff_date else "")
                + (f" as_of={as_of.isoformat()}" if as_of else "")
            )
            missing.append(
                ResolvedDependency(
                    dependency=dep,
                    status=status,
                    effective_date=eff_date,
                    as_of=as_of,
                    diagnostic=diag,
                )
            )
            continue

        resolved_ver = _extract_object_version(found_obj)
        fp = _fingerprint_object(found_obj, dep)

        # Compatibility checks: pinned version mismatch & effective-date bounds
        incompat_reasons: list[str] = []
        pinned = getattr(context, "pinned_versions", {}).get(dep.target_id)
        if pinned is not None and resolved_ver != pinned:
            incompat_reasons.append(f"Context requires version {pinned!r} for {dep.target_id!r}")
        root_spec = getattr(target, "specification_reference", None)
        expected = getattr(context, "specification_version", None)
        if (dtype is DependencyType.SPECIFICATION and expected is not None
                and dep.target_id == getattr(root_spec, "specification_id", None)
                and resolved_ver != expected):
            incompat_reasons.append(f"Context requires specification version {expected!r}")
        if dtype is DependencyType.SPECIFICATION and dep.version is not None and resolved_ver is None:
            incompat_reasons.append(f"Cannot verify pinned specification version {dep.version!r}")
        if dep.version is not None and resolved_ver is not None and str(resolved_ver) != str(dep.version):
            incompat_reasons.append(
                f"Pinned version mismatch for {dep.target_id!r}: expected {dep.version!r}, got {resolved_ver!r}"
            )
        ef_from, ef_to = _extract_effective_bounds(found_obj)
        if eff_date is not None:
            if ef_from is not None and eff_date < ef_from:
                incompat_reasons.append(
                    f"Resolved {dtype.value} {dep.target_id!r} is not yet effective on {eff_date.isoformat()} "
                    f"(effective_from={ef_from.isoformat()})"
                )
            if ef_to is not None and eff_date > ef_to:
                incompat_reasons.append(
                    f"Resolved {dtype.value} {dep.target_id!r} expired before {eff_date.isoformat()} "
                    f"(effective_to={ef_to.isoformat()})"
                )

        if incompat_reasons:
            incompatible.append(
                ResolvedDependency(
                    dependency=dep,
                    status=DependencyStatus.INCOMPATIBLE,
                    resolved_object=found_obj,
                    resolved_version=resolved_ver,
                    fingerprint=fp,
                    effective_date=eff_date,
                    as_of=as_of,
                    provider_id=used_provider,
                    diagnostic="; ".join(incompat_reasons),
                )
            )
        else:
            fingerprints[node_key] = fp
            resolved.append(
                ResolvedDependency(
                    dependency=dep,
                    status=DependencyStatus.RESOLVED,
                    resolved_object=found_obj,
                    resolved_version=resolved_ver or dep.version,
                    fingerprint=fp,
                    effective_date=eff_date,
                    as_of=as_of,
                    provider_id=used_provider,
                    diagnostic=f"Resolved {dtype.value} {dep.target_id!r} via {used_provider}",
                )
            )

    report = DependencyResolutionReport(
        root_id=root_id,
        resolved=tuple(resolved),
        missing=tuple(missing),
        incompatible=tuple(incompatible),
        effective_date=eff_date,
        as_of=as_of,
        fingerprints=fingerprints,
    )
    if not allow_unresolved and not report.is_complete:
        details = "; ".join(
            [m.diagnostic for m in report.missing if m.dependency.required]
            + [i.diagnostic for i in report.incompatible]
        )
        missing = [m.dependency.target_id for m in report.missing if m.dependency.required]
        error = MissingInstrumentDependencyError if missing else InstrumentDependencyError
        raise error(
            f"Unresolved or incompatible mandatory dependencies for {root_id}: {details}",
            instrument_id=getattr(target, "instrument_id", None),
            context={"missing": missing, "incompatible": [i.dependency.target_id for i in report.incompatible]},
        )
    return report


def resolve_dependency_batch(
    targets: Iterable[BaseInstrument], *, snapshot_id: str | None = None,
    context: InstrumentContext | None = None, providers=None,
    include_transitive: bool = True,
) -> tuple[DependencyResolutionReport, ...]:
    """Resolve in input order. Supply a snapshot ID only for stable, pinned providers.

    Cache identical definitions within this call only. Live sources bypass the
    cache and separate calls never share provider results or temporal contexts.
    """
    if snapshot_id is not None:
        snapshot_id = _text(snapshot_id, "snapshot_id")
    cache: dict[tuple[str, str], DependencyResolutionReport] = {}
    results = []
    for target in targets:
        key = (snapshot_id, target.fingerprint()) if snapshot_id else None
        if key is not None and key in cache:
            results.append(cache[key])
            continue
        report = resolve_dependencies(
            target, context=context, providers=providers, include_transitive=include_transitive,
        )
        results.append(report)
        if key is not None and not report.missing and not report.incompatible:
            cache[key] = report
    return tuple(results)


def get_missing_dependencies(
    target: BaseInstrument | InstrumentContract,
    *,
    context: InstrumentContext | InstrumentResolutionContext | InstrumentHistoricalContext | None = None,
    providers: Mapping[Any, Any] | Iterable[Any] | Any | None = None,
    required_only: bool = False,
    include_transitive: bool = True,
) -> tuple[ResolvedDependency, ...]:
    """Return all missing or unresolved dependencies with explicit diagnostics."""
    report = resolve_dependencies(
        target,
        context=context,
        providers=providers,
        include_transitive=include_transitive,
        allow_unresolved=True,
    )
    if required_only:
        return tuple(m for m in report.missing if m.dependency.required)
    return report.missing


def get_incompatible_dependencies(
    target: BaseInstrument | InstrumentContract,
    *,
    context: InstrumentContext | InstrumentResolutionContext | InstrumentHistoricalContext | None = None,
    providers: Mapping[Any, Any] | Iterable[Any] | Any | None = None,
    include_transitive: bool = True,
) -> tuple[ResolvedDependency, ...]:
    """Return dependencies whose resolved objects violate version pinning or effective-date compatibility."""
    report = resolve_dependencies(
        target,
        context=context,
        providers=providers,
        include_transitive=include_transitive,
        allow_unresolved=True,
    )
    return report.incompatible


def validate_dependencies(
    target: BaseInstrument | InstrumentContract,
    *,
    mode: ValidationMode | str = ValidationMode.STRUCTURAL,
    context: InstrumentContext | InstrumentResolutionContext | InstrumentHistoricalContext | None = None,
    providers: Mapping[Any, Any] | Iterable[Any] | Any | None = None,
    include_transitive: bool = True,
) -> InstrumentValidationResult:
    """Validate dependencies respecting draft/structural vs complete validation semantics (Section 19.4).

    - ``STRUCTURAL`` (draft construction): permits unresolved external dependencies
      (emitting informational diagnostics), while rejecting circular compositions
      and conflicting pinned versions.
    - ``CONTEXTUAL`` / ``COMPLETE``: rejects any unresolved mandatory (``required=True``)
      dependency and any incompatible dependency as ``ERROR``, while flagging missing
      optional (``required=False``) dependencies as ``WARNING``.
    """
    val_mode = mode if isinstance(mode, ValidationMode) else ValidationMode(str(mode).strip().lower())
    issues: list[InstrumentValidationIssue] = []

    graph = build_dependency_graph(
        target,
        context=context,
        providers=providers,
        include_transitive=include_transitive,
    )

    # 1. Circular instrument/dependency compositions are ALWAYS errors
    for cyc in graph.cycles:
        issues.append(
            InstrumentValidationIssue(
                code="CIRCULAR_DEPENDENCY",
                message=f"Circular dependency detected: {' -> '.join(cyc)}",
                severity=ValidationSeverity.ERROR,
                field_path="dependencies",
            )
        )

    # 2. Conflicting pinned versions for the same (dependency_type, target_id)
    deps = get_dependencies(
        target,
        transitive=include_transitive,
        context=context,
        providers=providers,
    )
    versions_by_target: dict[tuple[str, str], set[str]] = {}
    for dep in deps:
        if dep.version is not None:
            k = (_normalise_dep_type(dep.dependency_type).value, dep.target_id)
            versions_by_target.setdefault(k, set()).add(dep.version)
    for (dtype, tid), vers in sorted(versions_by_target.items()):
        if len(vers) > 1:
            issues.append(
                InstrumentValidationIssue(
                    code="CONFLICTING_DEPENDENCY_VERSIONS",
                    message=f"Conflicting pinned versions for {dtype} {tid!r}: {sorted(vers)}",
                    severity=ValidationSeverity.ERROR,
                    field_path="dependencies",
                )
            )

    # 3. External resolution checks
    report = resolve_dependencies(
        target,
        context=context,
        providers=providers,
        include_transitive=include_transitive,
        allow_unresolved=True,
    )

    for incompat in report.incompatible:
        issues.append(
            InstrumentValidationIssue(
                code="INCOMPATIBLE_DEPENDENCY",
                message=incompat.diagnostic,
                severity=ValidationSeverity.ERROR,
                field_path=f"dependencies.{incompat.dependency.dependency_id}",
            )
        )

    for miss in report.missing:
        if val_mode is ValidationMode.STRUCTURAL:
            # Draft mode supports unresolved dependencies without failing validation
            issues.append(
                InstrumentValidationIssue(
                    code="UNRESOLVED_DRAFT_DEPENDENCY",
                    message=miss.diagnostic,
                    severity=ValidationSeverity.INFO,
                    field_path=f"dependencies.{miss.dependency.dependency_id}",
                )
            )
        elif miss.dependency.required:
            # Complete / contextual validation rejects unresolved mandatory dependencies
            issues.append(
                InstrumentValidationIssue(
                    code="MISSING_REQUIRED_DEPENDENCY",
                    message=miss.diagnostic,
                    severity=ValidationSeverity.ERROR,
                    field_path=f"dependencies.{miss.dependency.dependency_id}",
                )
            )
        else:
            issues.append(
                InstrumentValidationIssue(
                    code="MISSING_OPTIONAL_DEPENDENCY",
                    message=miss.diagnostic,
                    severity=ValidationSeverity.WARNING,
                    field_path=f"dependencies.{miss.dependency.dependency_id}",
                )
            )

    return InstrumentValidationResult(
        is_valid=not any(i.severity is ValidationSeverity.ERROR for i in issues),
        issues=tuple(issues),
        unresolved_dependencies=tuple(item.dependency for item in report.missing),
        validation_level=val_mode.value,
    )


def get_dependants(
    target_id: str,
    graph_or_instruments: DependencyGraph | Iterable[BaseInstrument | InstrumentContract],
    *,
    dependency_type: DependencyType | str | None = None,
    transitive: bool = False,
) -> tuple[str, ...]:
    """Return node IDs that depend on ``target_id`` (directly or transitively) in deterministic order."""
    tid = _text(target_id, "target_id")
    graph = (
        graph_or_instruments
        if isinstance(graph_or_instruments, DependencyGraph)
        else build_dependency_graph(graph_or_instruments, include_transitive=True)
    )

    # Identify matching target node(s)
    if dependency_type is not None:
        seed_nodes = {_node_key(dependency_type, tid)}
    elif tid in graph.nodes:
        seed_nodes = {tid}
    else:
        seed_nodes = {nid for nid, node in graph.nodes.items() if node.target_id == tid}

    rev_adj: dict[str, set[str]] = {}
    for edge in graph.edges:
        rev_adj.setdefault(edge.target_node_id, set()).add(edge.source_node_id)

    direct = set()
    for s in seed_nodes:
        direct.update(rev_adj.get(s, ()))

    if not transitive:
        return tuple(sorted(direct))

    visited: set[str] = set()
    frontier = list(direct)
    while frontier:
        curr = frontier.pop()
        if curr in visited:
            continue
        visited.add(curr)
        for parent in rev_adj.get(curr, ()):
            if parent not in visited:
                frontier.append(parent)
    return tuple(sorted(visited))


def get_dependency_fingerprints(
    target: BaseInstrument | InstrumentContract,
    *,
    context: InstrumentContext | InstrumentResolutionContext | InstrumentHistoricalContext | None = None,
    providers: Mapping[Any, Any] | Iterable[Any] | Any | None = None,
    include_transitive: bool = True,
) -> Mapping[str, str]:
    """Return deterministic SHA-256 fingerprints for all declared/resolved dependencies."""
    report = resolve_dependencies(
        target,
        context=context,
        providers=providers,
        include_transitive=include_transitive,
        allow_unresolved=True,
    )
    fps: dict[str, str] = dict(report.fingerprints)
    for item in (*report.missing, *report.incompatible):
        nk = _node_key(item.dependency.dependency_type, item.dependency.target_id)
        if nk not in fps:
            fps[nk] = item.fingerprint or _canonical_sha256(item.dependency.to_dict())
    return MappingProxyType({k: fps[k] for k in sorted(fps)})

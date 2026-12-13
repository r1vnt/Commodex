"""Controlled, auditable, non-mutating overrides for Commodex convention definitions.

Overrides produce new immutable :class:`ConventionSpec` instances without mutating
underlying registered conventions. Temporary overrides use :mod:`contextvars` for strict
isolation across concurrent threads and asynchronous tasks.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Final, cast

from ..calendar.provenance import freeze_audit_value
from ..calendar.types import UTCTimestamp
from .enums import ConventionScope, SourceType
from .resolution import ResolutionCache
from .serialisation import fingerprint as compute_fingerprint
from .types import (
    ConventionContext,
    ConventionId,
    ConventionSpec,
    ConventionVersion,
)
from .validation import validate_convention

__all__ = [
    "ConventionDiffEntry",
    "ConventionOverride",
    "FrozenOverrideSet",
    "OverrideApplicationError",
    "OverrideApplicationResult",
    "OverrideChangeRecord",
    "OverrideConflict",
    "OverrideConflictError",
    "OverrideControlPolicy",
    "OverrideError",
    "OverrideOperation",
    "OverridePolicyConfig",
    "OverridePolicyViolationError",
    "OverridePreview",
    "OverrideScope",
    "PROTECTED_CONVENTION_FIELDS",
    "active_temporary_overrides",
    "apply_override",
    "apply_overrides",
    "compose_overrides",
    "create_override",
    "detect_override_conflicts",
    "diff_conventions",
    "freeze_override_set",
    "get_override_history",
    "merge_overrides",
    "preview_override",
    "remove_override",
    "resolve_override_priority",
    "revert_override",
    "temporary_override",
    "validate_override",
]

PROTECTED_CONVENTION_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "convention_id",
        "family",
        "version",
        "mandatory",
    }
)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


from .exceptions import (
    ConflictingOverrideError as _ExcConflictingOverrideError,
    ConventionOverrideError as _ExcConventionOverrideError,
    InvalidOverrideError as _ExcInvalidOverrideError,
    OverrideNotPermittedError as _ExcOverrideNotPermittedError,
)


class OverrideError(_ExcConventionOverrideError):
    """Base error for convention override validation, policy, or application failures."""


class OverridePolicyViolationError(OverrideError, _ExcOverrideNotPermittedError):
    """Raised when an override violates the active :class:`OverridePolicyConfig`."""


class OverrideConflictError(OverrideError, _ExcConflictingOverrideError):
    """Raised when two or more overrides conflict at the same scope and priority."""

    def __init__(self, conflicts: tuple[OverrideConflict, ...]) -> None:
        self.conflicts = conflicts
        super().__init__("; ".join(c.message for c in conflicts))


class OverrideApplicationError(OverrideError, _ExcInvalidOverrideError):
    """Raised when an override operation cannot be applied cleanly to a target field."""


# ---------------------------------------------------------------------------
# Scopes, operations, and policies (Sections 3.1, 3.2, 3.5)
# ---------------------------------------------------------------------------


class OverrideScope(StrEnum):
    """14 supported override scopes ordered from broadest to most specific."""

    GLOBAL = "global"
    PROVIDER = "provider"
    EXCHANGE = "exchange"
    MARKET = "market"
    COMMODITY = "commodity"
    PRODUCT_GROUP = "product_group"
    PRODUCT = "product"
    INSTRUMENT = "instrument"
    CONTRACT = "contract"
    COUNTERPARTY = "counterparty"
    PORTFOLIO = "portfolio"
    TRANSACTION = "transaction"
    SESSION = "session"
    SCENARIO = "scenario"

    @property
    def convention_scope(self) -> ConventionScope:
        """Map to the closest core :class:`ConventionScope`."""
        return _OVERRIDE_TO_CORE_SCOPE[self]

    @property
    def specificity_rank(self) -> int:
        """Higher rank = more specific scope (applied later in override layering)."""
        return _SCOPE_SPECIFICITY[self]


_OVERRIDE_TO_CORE_SCOPE: Final[dict[OverrideScope, ConventionScope]] = {
    OverrideScope.GLOBAL: ConventionScope.GLOBAL,
    OverrideScope.PROVIDER: ConventionScope.GLOBAL,
    OverrideScope.EXCHANGE: ConventionScope.EXCHANGE,
    OverrideScope.MARKET: ConventionScope.MARKET,
    OverrideScope.COMMODITY: ConventionScope.MARKET,
    OverrideScope.PRODUCT_GROUP: ConventionScope.PRODUCT,
    OverrideScope.PRODUCT: ConventionScope.PRODUCT,
    OverrideScope.INSTRUMENT: ConventionScope.PRODUCT,
    OverrideScope.CONTRACT: ConventionScope.CONTRACT,
    OverrideScope.COUNTERPARTY: ConventionScope.CONTRACT,
    OverrideScope.PORTFOLIO: ConventionScope.CONTRACT,
    OverrideScope.TRANSACTION: ConventionScope.CONTRACT,
    OverrideScope.SESSION: ConventionScope.CONTRACT,
    OverrideScope.SCENARIO: ConventionScope.CONTRACT,
}

_SCOPE_SPECIFICITY: Final[dict[OverrideScope, int]] = {
    scope: idx for idx, scope in enumerate(OverrideScope)
}


class OverrideOperation(StrEnum):
    """Controlled modification operation semantics (Section 3.2)."""

    REPLACE = "replace"
    ADD = "add"
    REMOVE = "remove"
    MERGE = "merge"
    RESET = "reset"
    DISABLE = "disable"


class OverrideControlPolicy(StrEnum):
    """Override governance policies (Section 3.5)."""

    ALLOW = "allow"
    DENY = "deny"
    ALLOWLIST = "allowlist"
    DENYLIST = "denylist"
    EXPLICIT_ONLY = "explicit_only"
    STRICT = "strict"
    RESEARCH_ONLY = "research_only"


@dataclass(frozen=True, slots=True)
class OverridePolicyConfig:
    """Configuration governing which overrides are permitted and which fields are protected."""

    policy: OverrideControlPolicy = OverrideControlPolicy.ALLOW
    allowed_fields: frozenset[tuple[str, ...]] = frozenset()
    denied_fields: frozenset[tuple[str, ...]] = frozenset()
    protected_fields: frozenset[str] = PROTECTED_CONVENTION_FIELDS
    explicit_override_ids: frozenset[str] = frozenset()
    is_research_context: bool = False
    allow_override_of_mandatory: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "policy", OverrideControlPolicy(self.policy))
        object.__setattr__(
            self,
            "allowed_fields",
            frozenset(_normalize_field_path(p) for p in self.allowed_fields),
        )
        object.__setattr__(
            self,
            "denied_fields",
            frozenset(_normalize_field_path(p) for p in self.denied_fields),
        )
        object.__setattr__(
            self,
            "protected_fields",
            frozenset(str(f).strip() for f in self.protected_fields if str(f).strip()),
        )
        object.__setattr__(
            self,
            "explicit_override_ids",
            frozenset(str(i).strip() for i in self.explicit_override_ids if str(i).strip()),
        )
        if type(self.is_research_context) is not bool:
            raise TypeError("is_research_context must be bool")
        if type(self.allow_override_of_mandatory) is not bool:
            raise TypeError("allow_override_of_mandatory must be bool")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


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


def _normalize_field_path(path: str | Sequence[str]) -> tuple[str, ...]:
    if isinstance(path, str):
        parts = tuple(p.strip() for p in path.split(".") if p.strip())
    elif isinstance(path, Sequence):
        parts = tuple(_text(p, "field_path[]") for p in path)
    else:
        raise TypeError("field_path must be a dot-separated str or tuple[str, ...]")
    if not parts:
        raise ValueError("field_path cannot be empty")
    return parts


def _coerce_scope(scope: OverrideScope | ConventionScope | str) -> OverrideScope:
    if isinstance(scope, OverrideScope):
        return scope
    if isinstance(scope, ConventionScope):
        return OverrideScope(scope.value)
    if isinstance(scope, str):
        return OverrideScope(scope.strip().lower())
    raise TypeError(f"scope must be OverrideScope, ConventionScope, or str, got {type(scope).__name__}")


def _freeze_value(value: Any) -> Any:
    if isinstance(value, (Mapping, list, set)):
        return freeze_audit_value(value)
    return value


def _thaw_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: _thaw_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_thaw_value(v) for v in value]
    return value


# ---------------------------------------------------------------------------
# Override specification, records, diffs, and frozen sets (Section 3.3)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ConventionOverride:
    """Immutable specification of a controlled convention modification (Section 3.3)."""

    override_id: str
    target_convention_id: str
    target_version: str | None
    scope: OverrideScope | ConventionScope
    operation: OverrideOperation
    field_path: tuple[str, ...]
    value: object = None
    priority: int = 0
    effective_from: date | None = None
    effective_to: date | None = None
    known_from: datetime | None = None
    reason: str | None = None
    source_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "override_id", _text(self.override_id, "override_id"))
        object.__setattr__(
            self,
            "target_convention_id",
            str(ConventionId(self.target_convention_id)),
        )
        if self.target_version is not None:
            object.__setattr__(
                self, "target_version", str(ConventionVersion(self.target_version))
            )
        object.__setattr__(self, "scope", _coerce_scope(self.scope))
        object.__setattr__(self, "operation", OverrideOperation(self.operation))
        object.__setattr__(self, "field_path", _normalize_field_path(self.field_path))
        object.__setattr__(self, "value", _freeze_value(self.value))
        if isinstance(self.priority, bool) or not isinstance(self.priority, int):
            raise TypeError("priority must be an int")
        if self.effective_from is not None and type(self.effective_from) is not date:
            raise TypeError("effective_from must be an exact date")
        if self.effective_to is not None and type(self.effective_to) is not date:
            raise TypeError("effective_to must be an exact date")
        if (
            self.effective_from is not None
            and self.effective_to is not None
            and self.effective_from > self.effective_to
        ):
            raise ValueError("effective_from must be <= effective_to")
        if self.known_from is not None:
            if isinstance(self.known_from, UTCTimestamp):
                object.__setattr__(self, "known_from", self.known_from.value)
            elif type(self.known_from) is datetime:
                object.__setattr__(self, "known_from", UTCTimestamp(self.known_from).value)
            else:
                raise TypeError("known_from must be a timezone-aware datetime or UTCTimestamp")
        object.__setattr__(self, "reason", _opt_text(self.reason, "reason"))
        object.__setattr__(self, "source_id", _opt_text(self.source_id, "source_id"))

    def is_effective_on(self, effective_date: date | None) -> bool:
        if effective_date is None:
            return self.effective_from is None and self.effective_to is None
        if type(effective_date) is not date:
            raise TypeError("effective_date must be an exact date")
        if self.effective_from is not None and effective_date < self.effective_from:
            return False
        if self.effective_to is not None and effective_date > self.effective_to:
            return False
        return True

    def is_known_at(self, as_of: datetime | UTCTimestamp | None) -> bool:
        if as_of is None or self.known_from is None:
            return True
        cutoff = as_of.value if isinstance(as_of, UTCTimestamp) else UTCTimestamp(as_of).value
        return self.known_from <= cutoff

    def matches_target(self, spec: ConventionSpec) -> bool:
        if str(spec.convention_id) != self.target_convention_id:
            return False
        if self.target_version is not None and str(spec.version) != self.target_version:
            return False
        return True


@dataclass(frozen=True, slots=True)
class OverrideConflict:
    """Explicit description of conflicting overrides targeting the same field."""

    override_ids: tuple[str, ...]
    target_convention_id: str
    field_path: tuple[str, ...]
    message: str


@dataclass(frozen=True, slots=True)
class OverrideChangeRecord:
    """Audit trail entry recording exact before-and-after values for one applied override."""

    override_id: str
    target_convention_id: str
    field_path: tuple[str, ...]
    operation: OverrideOperation
    before_value: object
    after_value: object
    scope: OverrideScope
    reason: str | None = None
    source_id: str | None = None


@dataclass(frozen=True, slots=True)
class ConventionDiffEntry:
    """Single field difference between an original and modified convention."""

    field_path: tuple[str, ...]
    change_type: str  # "added" | "removed" | "modified"
    before_value: object
    after_value: object


@dataclass(frozen=True, slots=True)
class OverrideApplicationResult:
    """Immutable outcome of applying one or more overrides to a :class:`ConventionSpec`."""

    original_convention: ConventionSpec
    resolved_convention: ConventionSpec
    applied_overrides: tuple[ConventionOverride, ...]
    skipped_overrides: tuple[ConventionOverride, ...]
    changes: tuple[OverrideChangeRecord, ...]
    overridden_paths: frozenset[tuple[str, ...]]
    inherited_paths: frozenset[tuple[str, ...]]
    fingerprint: str

    def is_field_overridden(self, field_path: str | Sequence[str]) -> bool:
        """Distinguish explicitly overridden parameter paths from inherited ones."""
        norm = _normalize_field_path(field_path)
        return any(
            norm == path or norm[: len(path)] == path or path[: len(norm)] == norm
            for path in self.overridden_paths
        )


@dataclass(frozen=True, slots=True)
class OverridePreview:
    """Dry-run preview of applying overrides without mutating state or caches."""

    original_convention: ConventionSpec
    preview_convention: ConventionSpec | None
    diff: tuple[ConventionDiffEntry, ...]
    validation_issues: tuple[str, ...]
    conflicts: tuple[OverrideConflict, ...]
    fingerprint: str | None

    @property
    def is_valid(self) -> bool:
        return not self.validation_issues and not self.conflicts and self.preview_convention is not None


@dataclass(frozen=True, slots=True)
class FrozenOverrideSet:
    """Immutable, deterministically ordered, hash-fingerprinted collection of overrides."""

    set_id: str
    overrides: tuple[ConventionOverride, ...]
    fingerprint: str
    notes: str = ""

    def __len__(self) -> int:
        return len(self.overrides)

    def __iter__(self) -> Iterator[ConventionOverride]:
        return iter(self.overrides)


# ---------------------------------------------------------------------------
# Concurrent-safe temporary override context (ContextVar isolation)
# ---------------------------------------------------------------------------

_ACTIVE_TEMP_OVERRIDES: ContextVar[tuple[ConventionOverride, ...]] = ContextVar(
    "commodex_active_temporary_overrides",
    default=(),
)


def active_temporary_overrides() -> tuple[ConventionOverride, ...]:
    """Return active temporary overrides isolated to the current execution context."""
    return _ACTIVE_TEMP_OVERRIDES.get()


@contextmanager
def temporary_override(
    *overrides: ConventionOverride,
    cache: ResolutionCache | None = None,
) -> Iterator[tuple[ConventionOverride, ...]]:
    """Temporarily activate overrides isolated to the current thread/task context.

    Restores the prior override stack and invalidates ``cache`` on both entry and exit.
    """
    validated = tuple(overrides)
    if any(not isinstance(ov, ConventionOverride) for ov in validated):
        raise TypeError("temporary_override expects ConventionOverride instances")
    conflicts = detect_override_conflicts(validated)
    if conflicts:
        raise OverrideConflictError(conflicts)

    current = _ACTIVE_TEMP_OVERRIDES.get()
    merged = resolve_override_priority((*current, *validated))
    token = _ACTIVE_TEMP_OVERRIDES.set(merged)
    if cache is not None:
        cache.invalidate()
    try:
        yield merged
    finally:
        _ACTIVE_TEMP_OVERRIDES.reset(token)
        if cache is not None:
            cache.invalidate()


# ---------------------------------------------------------------------------
# Core 15 required functions (Section 3.4)
# ---------------------------------------------------------------------------


def create_override(
    *,
    override_id: str,
    target_convention_id: str,
    field_path: str | Sequence[str],
    operation: OverrideOperation | str = OverrideOperation.REPLACE,
    value: object = None,
    target_version: str | None = None,
    scope: OverrideScope | ConventionScope | str = OverrideScope.CONTRACT,
    priority: int = 0,
    effective_from: date | None = None,
    effective_to: date | None = None,
    known_from: datetime | None = None,
    reason: str | None = None,
    source_id: str | None = None,
) -> ConventionOverride:
    """Create and validate an immutable :class:`ConventionOverride`."""
    return ConventionOverride(
        override_id=override_id,
        target_convention_id=target_convention_id,
        target_version=target_version,
        scope=_coerce_scope(scope),
        operation=OverrideOperation(operation),
        field_path=_normalize_field_path(field_path),
        value=value,
        priority=priority,
        effective_from=effective_from,
        effective_to=effective_to,
        known_from=known_from,
        reason=reason,
        source_id=source_id,
    )


def validate_override(
    override: ConventionOverride,
    target_spec: ConventionSpec | None = None,
    *,
    policy: OverridePolicyConfig | None = None,
    raise_on_error: bool = False,
) -> tuple[str, ...]:
    """Validate an override against protected fields, mandatory flags, and governance policy."""
    if not isinstance(override, ConventionOverride):
        raise TypeError("override must be a ConventionOverride")
    cfg = policy or OverridePolicyConfig()
    issues: list[str] = []

    # 1. Governance policy checks
    if cfg.policy is OverrideControlPolicy.DENY:
        issues.append("Overrides are disabled by policy=DENY")
    elif cfg.policy is OverrideControlPolicy.ALLOWLIST:
        if override.field_path not in cfg.allowed_fields:
            issues.append(
                f"field_path={override.field_path!r} is not in policy allowed_fields"
            )
    elif cfg.policy is OverrideControlPolicy.DENYLIST:
        if override.field_path in cfg.denied_fields:
            issues.append(
                f"field_path={override.field_path!r} is protected by policy denied_fields"
            )
    elif cfg.policy is OverrideControlPolicy.EXPLICIT_ONLY:
        if override.override_id not in cfg.explicit_override_ids:
            issues.append(
                f"override_id={override.override_id!r} is not authorised under EXPLICIT_ONLY policy"
            )
    elif cfg.policy is OverrideControlPolicy.RESEARCH_ONLY:
        if (
            not cfg.is_research_context
            and override.scope not in (OverrideScope.SCENARIO, OverrideScope.SESSION)
        ):
            issues.append(
                f"override {override.override_id!r} (scope={override.scope.value}) "
                "is prohibited outside research/scenario/session context under RESEARCH_ONLY"
            )

    # 2. Protected & immutable fields
    root_field = override.field_path[0]
    leaf_field = override.field_path[-1]
    if root_field in cfg.protected_fields or leaf_field in cfg.protected_fields:
        issues.append(
            f"Protected/immutable field in field_path={override.field_path!r} cannot be overridden"
        )

    # 3. Target spec checks
    if target_spec is not None:
        if not isinstance(target_spec, ConventionSpec):
            raise TypeError("target_spec must be a ConventionSpec")
        if not override.matches_target(target_spec):
            issues.append(
                f"override target ({override.target_convention_id}@{override.target_version}) "
                f"does not match convention {target_spec.reference}"
            )
        if (
            target_spec.parameters.get("mandatory") is True
            and not cfg.allow_override_of_mandatory
        ):
            issues.append(
                f"Mandatory convention {target_spec.convention_id!r} cannot be overridden"
            )

    # 4. Operation-specific payload sanity
    if override.operation is OverrideOperation.MERGE and not isinstance(override.value, Mapping):
        issues.append("MERGE operation requires a Mapping value")

    result = tuple(issues)
    if result and raise_on_error:
        raise OverridePolicyViolationError("; ".join(result))
    return result


def resolve_override_priority(
    overrides: Iterable[ConventionOverride],
) -> tuple[ConventionOverride, ...]:
    """Deterministically order overrides from lowest precedence (applied first) to highest (applied last).

    Ordering key: ``(scope.specificity_rank, priority, override_id)``.
    """
    items = tuple(overrides)
    if any(not isinstance(ov, ConventionOverride) for ov in items):
        raise TypeError("overrides must contain ConventionOverride instances")
    return tuple(
        sorted(
            items,
            key=lambda ov: (ov.scope.specificity_rank, ov.priority, ov.override_id),
        )
    )


def _effective_periods_overlap(a: ConventionOverride, b: ConventionOverride) -> bool:
    """Return True if two overrides' effective date ranges can both be active on some date."""
    if a.effective_to is not None and b.effective_from is not None and a.effective_to < b.effective_from:
        return False
    if b.effective_to is not None and a.effective_from is not None and b.effective_to < a.effective_from:
        return False
    return True


def detect_override_conflicts(
    overrides: Iterable[ConventionOverride],
) -> tuple[OverrideConflict, ...]:
    """Detect conflicting overrides on overlapping effective periods at identical scope & priority."""
    groups: dict[tuple[str, str | None, tuple[str, ...], OverrideScope, int], list[ConventionOverride]] = {}
    for ov in overrides:
        if not isinstance(ov, ConventionOverride):
            raise TypeError("overrides must contain ConventionOverride instances")
        key = (
            ov.target_convention_id,
            ov.target_version,
            ov.field_path,
            ov.scope,
            ov.priority,
        )
        groups.setdefault(key, []).append(ov)

    conflicts: list[OverrideConflict] = []
    for (target_id, _, fpath, scope, prio), members in sorted(groups.items()):
        if len(members) <= 1:
            continue
        conflicting_ids: set[str] = set()
        for i, left in enumerate(members):
            for right in members[i + 1 :]:
                if not _effective_periods_overlap(left, right):
                    continue
                if (left.operation, compute_fingerprint(left.value)) != (
                    right.operation,
                    compute_fingerprint(right.value),
                ):
                    conflicting_ids.add(left.override_id)
                    conflicting_ids.add(right.override_id)
        if conflicting_ids:
            ids = tuple(sorted(conflicting_ids))
            conflicts.append(
                OverrideConflict(
                    override_ids=ids,
                    target_convention_id=target_id,
                    field_path=fpath,
                    message=(
                        f"Conflicting overrides {ids} on {target_id}.{'.'.join(fpath)} "
                        f"at scope={scope.value}, priority={prio}"
                    ),
                )
            )
    return tuple(conflicts)


def _deep_merge(base: Mapping[str, Any], patch: Mapping[str, Any]) -> dict[str, Any]:
    out = {k: _thaw_value(v) for k, v in base.items()}
    for k, v in patch.items():
        if k in out and isinstance(out[k], Mapping) and isinstance(v, Mapping):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = _thaw_value(v)
    return out


_MISSING_SENTINEL: Final[object] = object()


def _get_path(container: Mapping[str, Any], path: tuple[str, ...]) -> object:
    curr: Any = container
    for seg in path:
        if isinstance(curr, Mapping) and seg in curr:
            curr = curr[seg]
        else:
            return _MISSING_SENTINEL
    return curr


def _apply_path_operation(
    params: dict[str, Any],
    baseline_params: Mapping[str, Any],
    override: ConventionOverride,
) -> tuple[dict[str, Any], object, object]:
    """Apply one :class:`OverrideOperation` to a deep copy of ``params``."""
    # Strip optional leading "parameters" prefix so ("parameters", "lag_days") and ("lag_days",) work uniformly
    path = (
        override.field_path[1:]
        if len(override.field_path) > 1 and override.field_path[0] == "parameters"
        else override.field_path
    )
    if not path:
        raise OverrideApplicationError("field_path cannot target the bare 'parameters' root")

    root = _thaw_value(params)
    parent: Any = root
    for seg in path[:-1]:
        if seg not in parent:
            if override.operation in (OverrideOperation.ADD, OverrideOperation.REPLACE, OverrideOperation.MERGE):
                parent[seg] = {}
            else:
                raise OverrideApplicationError(
                    f"Intermediate path segment {seg!r} does not exist for {override.operation.value}"
                )
        if not isinstance(parent[seg], dict):
            raise OverrideApplicationError(
                f"Intermediate path segment {seg!r} is not a mapping"
            )
        parent = parent[seg]

    leaf = path[-1]
    before = parent.get(leaf, _MISSING_SENTINEL)
    op = override.operation
    val = _thaw_value(override.value)

    if op is OverrideOperation.REPLACE:
        parent[leaf] = val
        after: object = val

    elif op is OverrideOperation.ADD:
        if before is _MISSING_SENTINEL:
            parent[leaf] = val
            after = val
        elif isinstance(before, dict):
            if not isinstance(val, Mapping):
                raise OverrideApplicationError("ADD on a mapping target requires a mapping value")
            for k, v in val.items():
                if k in before:
                    raise OverrideApplicationError(
                        f"ADD cannot overwrite existing key {k!r}; use REPLACE or MERGE"
                    )
                before[k] = v
            after = dict(before)
        elif isinstance(before, (tuple, list)):
            items = list(before)
            if isinstance(val, (tuple, list)):
                items.extend(val)
            else:
                items.append(val)
            parent[leaf] = tuple(items)
            after = parent[leaf]
        elif isinstance(before, frozenset):
            extra = frozenset(val) if isinstance(val, (set, frozenset, tuple, list)) else frozenset({val})
            parent[leaf] = before | extra
            after = parent[leaf]
        else:
            raise OverrideApplicationError(
                f"ADD cannot modify existing scalar at {'.'.join(path)!r}; use REPLACE"
            )

    elif op is OverrideOperation.REMOVE:
        if before is _MISSING_SENTINEL:
            raise OverrideApplicationError(f"REMOVE target {'.'.join(path)!r} does not exist")
        if val is None:
            del parent[leaf]
            after = None
        elif isinstance(before, dict):
            keys_to_remove = val if isinstance(val, (tuple, list, set, frozenset)) else (val,)
            for k in keys_to_remove:
                if k not in before:
                    raise OverrideApplicationError(f"REMOVE key {k!r} not found in {'.'.join(path)!r}")
                del before[k]
            after = dict(before)
        elif isinstance(before, (tuple, list)):
            items = list(before)
            if val not in items:
                raise OverrideApplicationError(f"REMOVE value {val!r} not found in sequence")
            items = [x for x in items if x != val]
            parent[leaf] = tuple(items)
            after = parent[leaf]
        elif isinstance(before, frozenset):
            if val not in before:
                raise OverrideApplicationError(f"REMOVE value {val!r} not found in frozenset")
            parent[leaf] = before - frozenset({val})
            after = parent[leaf]
        else:
            del parent[leaf]
            after = None

    elif op is OverrideOperation.MERGE:
        if not isinstance(val, Mapping):
            raise OverrideApplicationError("MERGE operation requires a mapping value")
        if before is _MISSING_SENTINEL:
            parent[leaf] = dict(val)
        elif isinstance(before, Mapping):
            parent[leaf] = _deep_merge(before, val)
        else:
            raise OverrideApplicationError(
                f"MERGE target {'.'.join(path)!r} must be a mapping, got {type(before).__name__}"
            )
        after = parent[leaf]

    elif op is OverrideOperation.RESET:
        base_val = _get_path(baseline_params, path)
        if base_val is _MISSING_SENTINEL:
            parent.pop(leaf, None)
            after = None
        else:
            parent[leaf] = _thaw_value(base_val)
            after = parent[leaf]

    elif op is OverrideOperation.DISABLE:
        if before is _MISSING_SENTINEL or isinstance(before, bool):
            parent[leaf] = False
            after = False
        elif isinstance(before, dict):
            before["enabled"] = False
            after = dict(before)
        else:
            parent[leaf] = None
            after = None
    else:
        raise OverrideApplicationError(f"Unsupported override operation: {op!r}")

    before_out = None if before is _MISSING_SENTINEL else _freeze_value(before)
    after_out = _freeze_value(after)
    return (root, before_out, after_out)


def _collect_leaf_paths(mapping: Mapping[str, Any], prefix: tuple[str, ...] = ()) -> set[tuple[str, ...]]:
    paths: set[tuple[str, ...]] = set()
    for k, v in mapping.items():
        curr = (*prefix, str(k))
        if isinstance(v, Mapping) and v:
            paths.update(_collect_leaf_paths(v, curr))
        else:
            paths.add(curr)
    return paths


def apply_overrides(
    spec: ConventionSpec,
    overrides: Iterable[ConventionOverride],
    *,
    policy: OverridePolicyConfig | None = None,
    effective_date: date | None = None,
    as_of: datetime | UTCTimestamp | None = None,
    context: ConventionContext | None = None,
    include_temporary: bool = False,
    cache: ResolutionCache | None = None,
) -> OverrideApplicationResult:
    """Apply a sequence of overrides non-destructively, revalidating the final specification."""
    if not isinstance(spec, ConventionSpec):
        raise TypeError("spec must be a ConventionSpec")
    cfg = policy or OverridePolicyConfig()

    combined = list(overrides)
    if include_temporary:
        combined.extend(active_temporary_overrides())

    applicable: list[ConventionOverride] = []
    skipped: list[ConventionOverride] = []
    for ov in combined:
        if not isinstance(ov, ConventionOverride):
            raise TypeError("overrides must contain ConventionOverride instances")
        if not ov.matches_target(spec):
            skipped.append(ov)
            continue
        if not ov.is_effective_on(effective_date) or not ov.is_known_at(as_of):
            skipped.append(ov)
            continue
        applicable.append(ov)

    # Validate every applicable override against policy & target
    for ov in applicable:
        validate_override(ov, spec, policy=cfg, raise_on_error=True)

    # Conflict detection
    conflicts = detect_override_conflicts(applicable)
    if conflicts:
        raise OverrideConflictError(conflicts)

    ordered = resolve_override_priority(applicable)
    working_params: dict[str, Any] = _thaw_value(dict(spec.parameters))
    changes: list[OverrideChangeRecord] = []
    overridden_paths: set[tuple[str, ...]] = set()

    for ov in ordered:
        working_params, before_val, after_val = _apply_path_operation(
            working_params, spec.parameters, ov
        )
        norm_path = (
            ov.field_path[1:]
            if len(ov.field_path) > 1 and ov.field_path[0] == "parameters"
            else ov.field_path
        )
        if ov.operation is OverrideOperation.RESET:
            overridden_paths.discard(norm_path)
        else:
            overridden_paths.add(norm_path)
        changes.append(
            OverrideChangeRecord(
                override_id=ov.override_id,
                target_convention_id=ov.target_convention_id,
                field_path=norm_path,
                operation=ov.operation,
                before_value=before_val,
                after_value=after_val,
                scope=ov.scope,
                reason=ov.reason,
                source_id=ov.source_id,
            )
        )

    resolved_spec = replace(spec, parameters=working_params)
    # Revalidate the entire resulting specification!
    validate_convention(resolved_spec, context=context)

    if cache is not None and ordered:
        cache.invalidate()

    all_paths = _collect_leaf_paths(resolved_spec.parameters)
    inherited = frozenset(p for p in all_paths if p not in overridden_paths)

    fp = compute_fingerprint(
        {
            "convention_id": str(resolved_spec.convention_id),
            "convention_version": str(resolved_spec.version),
            "parameters": dict(resolved_spec.parameters),
            "applied_override_ids": [ov.override_id for ov in ordered],
        }
    )

    return OverrideApplicationResult(
        original_convention=spec,
        resolved_convention=resolved_spec,
        applied_overrides=ordered,
        skipped_overrides=tuple(skipped),
        changes=tuple(changes),
        overridden_paths=frozenset(overridden_paths),
        inherited_paths=inherited,
        fingerprint=fp,
    )


def apply_override(
    spec: ConventionSpec,
    override: ConventionOverride,
    *,
    policy: OverridePolicyConfig | None = None,
    effective_date: date | None = None,
    as_of: datetime | UTCTimestamp | None = None,
    context: ConventionContext | None = None,
    cache: ResolutionCache | None = None,
) -> OverrideApplicationResult:
    """Apply a single :class:`ConventionOverride` cleanly to ``spec``."""
    return apply_overrides(
        spec,
        (override,),
        policy=policy,
        effective_date=effective_date,
        as_of=as_of,
        context=context,
        cache=cache,
    )


def remove_override(
    overrides: Iterable[ConventionOverride],
    override_id: str,
    *,
    missing_ok: bool = False,
) -> tuple[ConventionOverride, ...]:
    """Return a new immutable tuple with ``override_id`` removed."""
    target = _text(override_id, "override_id")
    items = tuple(overrides)
    kept = tuple(ov for ov in items if ov.override_id != target)
    if not missing_ok and len(kept) == len(items):
        raise KeyError(f"Override {target!r} not found")
    return kept


def revert_override(
    result: OverrideApplicationResult,
    override_id: str,
    *,
    policy: OverridePolicyConfig | None = None,
    effective_date: date | None = None,
    as_of: datetime | UTCTimestamp | None = None,
    context: ConventionContext | None = None,
    cache: ResolutionCache | None = None,
) -> OverrideApplicationResult:
    """Revert one applied override by re-applying the remaining overrides cleanly to the original spec."""
    if not isinstance(result, OverrideApplicationResult):
        raise TypeError("result must be an OverrideApplicationResult")
    remaining = remove_override(result.applied_overrides, override_id)
    reverted = apply_overrides(
        result.original_convention,
        remaining,
        policy=policy,
        effective_date=effective_date,
        as_of=as_of,
        context=context,
        cache=cache,
    )
    if cache is not None:
        cache.invalidate()
    return reverted


def merge_overrides(
    base_overrides: Iterable[ConventionOverride],
    additional_overrides: Iterable[ConventionOverride],
    *,
    overwrite_same_id: bool = False,
) -> tuple[ConventionOverride, ...]:
    """Merge two override collections deterministically with duplicate-ID and conflict checks."""
    by_id: dict[str, ConventionOverride] = {}
    for ov in base_overrides:
        if not isinstance(ov, ConventionOverride):
            raise TypeError("base_overrides must contain ConventionOverride instances")
        if ov.override_id in by_id:
            raise OverrideError(f"Duplicate override_id {ov.override_id!r} in base_overrides")
        by_id[ov.override_id] = ov
    for ov in additional_overrides:
        if not isinstance(ov, ConventionOverride):
            raise TypeError("additional_overrides must contain ConventionOverride instances")
        if ov.override_id in by_id and not overwrite_same_id:
            raise OverrideError(f"Duplicate override_id {ov.override_id!r} while merging overrides")
        by_id[ov.override_id] = ov

    merged = resolve_override_priority(by_id.values())
    conflicts = detect_override_conflicts(merged)
    if conflicts:
        raise OverrideConflictError(conflicts)
    return merged


def compose_overrides(
    *override_sets: Iterable[ConventionOverride],
    set_id: str = "composed_overrides",
    notes: str = "",
) -> FrozenOverrideSet:
    """Compose multiple override collections into one validated :class:`FrozenOverrideSet`."""
    current: tuple[ConventionOverride, ...] = ()
    for group in override_sets:
        current = merge_overrides(current, group)
    return freeze_override_set(current, set_id=set_id, notes=notes)


def freeze_override_set(
    overrides: Iterable[ConventionOverride],
    *,
    set_id: str = "frozen_override_set",
    notes: str = "",
) -> FrozenOverrideSet:
    """Freeze and cryptographically fingerprint an ordered override collection."""
    ordered = resolve_override_priority(overrides)
    conflicts = detect_override_conflicts(ordered)
    if conflicts:
        raise OverrideConflictError(conflicts)
    fp = compute_fingerprint(
        [
            {
                "override_id": ov.override_id,
                "target": ov.target_convention_id,
                "version": ov.target_version,
                "scope": ov.scope.value,
                "operation": ov.operation.value,
                "field_path": list(ov.field_path),
                "value": ov.value,
                "priority": ov.priority,
            }
            for ov in ordered
        ]
    )
    return FrozenOverrideSet(
        set_id=_text(set_id, "set_id"),
        overrides=ordered,
        fingerprint=fp,
        notes=notes,
    )


def diff_conventions(
    original: ConventionSpec,
    modified: ConventionSpec,
) -> tuple[ConventionDiffEntry, ...]:
    """Compute exact recursive field-level differences between two :class:`ConventionSpec` objects."""
    if not isinstance(original, ConventionSpec) or not isinstance(modified, ConventionSpec):
        raise TypeError("diff_conventions expects ConventionSpec instances")

    diffs: list[ConventionDiffEntry] = []

    def _walk(
        left: Mapping[str, Any],
        right: Mapping[str, Any],
        prefix: tuple[str, ...],
    ) -> None:
        all_keys = sorted(set(left.keys()) | set(right.keys()))
        for key in all_keys:
            path = (*prefix, str(key))
            in_left = key in left
            in_right = key in right
            if in_left and not in_right:
                diffs.append(ConventionDiffEntry(path, "removed", left[key], None))
            elif in_right and not in_left:
                diffs.append(ConventionDiffEntry(path, "added", None, right[key]))
            else:
                lv, rv = left[key], right[key]
                if isinstance(lv, Mapping) and isinstance(rv, Mapping):
                    _walk(lv, rv, path)
                elif lv != rv:
                    diffs.append(ConventionDiffEntry(path, "modified", lv, rv))

    _walk(original.parameters, modified.parameters, ())
    return tuple(diffs)


def preview_override(
    spec: ConventionSpec,
    overrides: ConventionOverride | Iterable[ConventionOverride],
    *,
    policy: OverridePolicyConfig | None = None,
    effective_date: date | None = None,
    as_of: datetime | UTCTimestamp | None = None,
    context: ConventionContext | None = None,
) -> OverridePreview:
    """Dry-run override application without mutating registries or invalidating caches."""
    ov_tuple = (
        (overrides,)
        if isinstance(overrides, ConventionOverride)
        else tuple(overrides)
    )
    issues: list[str] = []
    for ov in ov_tuple:
        issues.extend(validate_override(ov, spec, policy=policy, raise_on_error=False))
    conflicts = detect_override_conflicts(ov_tuple)
    if issues or conflicts:
        return OverridePreview(
            original_convention=spec,
            preview_convention=None,
            diff=(),
            validation_issues=tuple(issues),
            conflicts=conflicts,
            fingerprint=None,
        )
    try:
        res = apply_overrides(
            spec,
            ov_tuple,
            policy=policy,
            effective_date=effective_date,
            as_of=as_of,
            context=context,
            cache=None,
        )
    except Exception as exc:
        return OverridePreview(
            original_convention=spec,
            preview_convention=None,
            diff=(),
            validation_issues=(str(exc),),
            conflicts=(),
            fingerprint=None,
        )
    return OverridePreview(
        original_convention=spec,
        preview_convention=res.resolved_convention,
        diff=diff_conventions(spec, res.resolved_convention),
        validation_issues=(),
        conflicts=(),
        fingerprint=res.fingerprint,
    )


def get_override_history(
    result_or_results: OverrideApplicationResult | Iterable[OverrideApplicationResult],
    *,
    convention_id: str | None = None,
    field_path: str | Sequence[str] | None = None,
) -> tuple[OverrideChangeRecord, ...]:
    """Extract ordered before-and-after override audit history with optional filtering."""
    results = (
        (result_or_results,)
        if isinstance(result_or_results, OverrideApplicationResult)
        else tuple(result_or_results)
    )
    target_path = _normalize_field_path(field_path) if field_path is not None else None
    records: list[OverrideChangeRecord] = []
    for res in results:
        for ch in res.changes:
            if convention_id is not None and ch.target_convention_id != convention_id:
                continue
            if target_path is not None and ch.field_path != target_path:
                continue
            records.append(ch)
    return tuple(records)

"""Bitemporal convention versioning, lifecycle management, and reproducible snapshots.

Reuses Commodex Calendar's temporal primitives (:class:`UTCTimestamp`, ``UTC_TZ``,
and :func:`freeze_audit_value`) while preserving strict separation across software,
schema, convention, provider, registry, snapshot, override, methodology, calendar,
and units version categories.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from enum import StrEnum
import re
from threading import RLock
from types import MappingProxyType
from typing import Any

import commodex
from ..calendar.constants import UTC_TZ
from ..calendar.provenance import freeze_audit_value
from ..calendar.types import UTCTimestamp
from .enums import ConventionStatus
from .exceptions import (
    CircularConventionReferenceError,
    ConventionAliasError,
    ConventionNotFoundError,
    ConventionSupersessionError,
    ConventionVersionError,
    ConventionVersionNotFoundError,
    DuplicateConventionError,
    HistoricalConventionUnavailableError,
    IncompatibleConventionVersionError,
    InvalidConventionVersionError,
    OverlappingEffectivePeriodError,
)
from .serialisation import (
    SCHEMA_VERSION as CURRENT_SCHEMA_VERSION,
    fingerprint as _compute_fingerprint,
    from_dict as _deserialise_dict,
    migrate_payload,
    to_dict as _serialise_dict,
)
from .types import (
    ConventionId,
    ConventionSpec,
    ConventionVersion as ConventionVersionLabel,
    EffectivePeriod,
)

__all__ = (
    "AliasRecord",
    "ConventionSnapshot",
    "ConventionVersion",
    "ParsedVersion",
    "SnapshotDiff",
    "UnknownPublicationPolicy",
    "VersionCategory",
    "VersionChangeEvent",
    "VersionConflict",
    "VersionDiff",
    "VersionManifest",
    "VersionStore",
    "VersionedConventionRecord",
    "compare_snapshots",
    "compare_versions",
    "create_snapshot",
    "deprecate_version",
    "detect_version_conflicts",
    "diff_versions",
    "fingerprint_version",
    "get_change_log",
    "get_effective_version",
    "get_latest_version",
    "get_version",
    "get_version_as_of",
    "get_version_history",
    "list_versions",
    "migrate_version",
    "parse_version",
    "pin_version",
    "register_alias",
    "register_version",
    "resolve_historical_alias",
    "restore_snapshot",
    "rollback_version",
    "supersede_version",
    "unpin_version",
    "validate_compatibility",
    "validate_effective_periods",
    "validate_version",
    "withdraw_version",
)

_SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_REVISION_RE = re.compile(r"^(?:r|rev|v)[-_]?(\d+)$", re.IGNORECASE)


def _coerce_utc(value: datetime | UTCTimestamp | str | None, label: str) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, str):
        return UTCTimestamp.from_iso(value).value
    if type(value) is datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise InvalidConventionVersionError(
                f"{label} must be timezone-aware (naive datetimes are rejected)",
                field=label,
            )
        return value.astimezone(UTC_TZ)
    raise TypeError(f"{label} must be a timezone-aware datetime, UTCTimestamp, or ISO string")


def _coerce_date(value: date | None, label: str) -> date | None:
    if value is None:
        return None
    if type(value) is not date:
        raise TypeError(f"{label} must be an exact date")
    return value


def _periods_overlap(
    start_a: date | None,
    end_a: date | None,
    start_b: date | None,
    end_b: date | None,
) -> bool:
    """Overlap test for half-open effective periods ``[start, end)``."""
    if end_a is not None and start_b is not None and end_a <= start_b:
        return False
    if end_b is not None and start_a is not None and end_b <= start_a:
        return False
    return True


def _effective_contains(start: date | None, end: date | None, day: date) -> bool:
    if start is not None and day < start:
        return False
    if end is not None and day >= end:
        return False
    return True


def _now_utc() -> datetime:
    return datetime.now(UTC_TZ)


# ---------------------------------------------------------------------------
# 6.1 Version Categories & Independent Version Manifest
# ---------------------------------------------------------------------------


class VersionCategory(StrEnum):
    """Independent version categories preserved across Commodex conventions."""

    PACKAGE = "package"
    SCHEMA = "schema"
    CONVENTION = "convention"
    PROVIDER = "provider"
    REGISTRY = "registry"
    SNAPSHOT = "snapshot"
    OVERRIDE = "override"
    METHODOLOGY = "methodology"
    CALENDAR = "calendar"
    UNITS = "units"


class UnknownPublicationPolicy(StrEnum):
    """Explicit policy for conventions with unknown ``published_at`` during historical queries."""

    RAISE = "raise"
    EXCLUDE = "exclude"
    INCLUDE_UNPUBLISHED = "include_unpublished"


@dataclass(frozen=True, slots=True)
class VersionManifest:
    """Independently identifiable version vector across all Commodex version categories."""

    package_version: str = commodex.__version__
    schema_version: str = CURRENT_SCHEMA_VERSION
    convention_version: str | None = None
    provider_version: str | None = None
    registry_version: str | None = None
    snapshot_version: str | None = None
    override_version: str | None = None
    methodology_version: str | None = None
    calendar_version: str | None = None
    units_version: str | None = None

    def as_category_map(self) -> dict[VersionCategory, str | None]:
        return {
            VersionCategory.PACKAGE: self.package_version,
            VersionCategory.SCHEMA: self.schema_version,
            VersionCategory.CONVENTION: self.convention_version,
            VersionCategory.PROVIDER: self.provider_version,
            VersionCategory.REGISTRY: self.registry_version,
            VersionCategory.SNAPSHOT: self.snapshot_version,
            VersionCategory.OVERRIDE: self.override_version,
            VersionCategory.METHODOLOGY: self.methodology_version,
            VersionCategory.CALENDAR: self.calendar_version,
            VersionCategory.UNITS: self.units_version,
        }


# ---------------------------------------------------------------------------
# 6.2 Semantic & External Version Parsing / Comparison
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ParsedVersion:
    """Structured interpretation of either a SemVer 2.0.0 or arbitrary external version label."""

    raw: str
    is_semver: bool
    major: int | None = None
    minor: int | None = None
    patch: int | None = None
    prerelease: tuple[str, ...] = ()
    build_metadata: str | None = None
    scheme: str = "external"


def parse_version(version: str, *, strict_semver: bool = False) -> ParsedVersion:
    """Parse a semantic version or external provider identifier into :class:`ParsedVersion`."""
    if not isinstance(version, str) or not version.strip():
        raise InvalidConventionVersionError("Version must be a non-empty string", field="version")
    raw = version.strip()
    match = _SEMVER_RE.match(raw)
    if match:
        pre_raw = match.group(4)
        pre = tuple(pre_raw.split(".")) if pre_raw else ()
        return ParsedVersion(
            raw=raw,
            is_semver=True,
            major=int(match.group(1)),
            minor=int(match.group(2)),
            patch=int(match.group(3)),
            prerelease=pre,
            build_metadata=match.group(5),
            scheme="semver",
        )
    if strict_semver:
        raise InvalidConventionVersionError(
            f"Version {raw!r} does not conform to Semantic Versioning 2.0.0",
            field="version",
            requested_version=raw,
        )
    if _ISO_DATE_RE.match(raw):
        try:
            date.fromisoformat(raw)
            return ParsedVersion(raw=raw, is_semver=False, scheme="date")
        except ValueError:
            pass
    if _REVISION_RE.match(raw):
        return ParsedVersion(raw=raw, is_semver=False, scheme="revision")
    return ParsedVersion(raw=raw, is_semver=False, scheme="external")


def validate_version(version: str, *, strict_semver: bool = False) -> ParsedVersion:
    """Validate a version string and return its :class:`ParsedVersion`."""
    ConventionVersionLabel(version)
    return parse_version(version, strict_semver=strict_semver)


def _compare_prerelease(a: tuple[str, ...], b: tuple[str, ...]) -> int:
    if not a and not b:
        return 0
    if not a:
        return 1
    if not b:
        return -1
    for x, y in zip(a, b):
        if x == y:
            continue
        x_num = x.isdigit()
        y_num = y.isdigit()
        if x_num and y_num:
            return -1 if int(x) < int(y) else 1
        if x_num and not y_num:
            return -1
        if not x_num and y_num:
            return 1
        return -1 if x < y else 1
    if len(a) == len(b):
        return 0
    return -1 if len(a) < len(b) else 1


def compare_versions(a: str, b: str, *, require_semver: bool = False) -> int:
    """Compare two version labels, returning ``-1``, ``0``, or ``+1``."""
    pa = parse_version(a, strict_semver=require_semver)
    pb = parse_version(b, strict_semver=require_semver)
    if pa.is_semver and pb.is_semver:
        ta = (pa.major, pa.minor, pa.patch)
        tb = (pb.major, pb.minor, pb.patch)
        if ta != tb:
            return -1 if ta < tb else 1
        return _compare_prerelease(pa.prerelease, pb.prerelease)
    if pa.scheme == "date" and pb.scheme == "date":
        da, db = date.fromisoformat(pa.raw), date.fromisoformat(pb.raw)
        return -1 if da < db else (1 if da > db else 0)
    if pa.scheme == "revision" and pb.scheme == "revision":
        ma = _REVISION_RE.match(pa.raw)
        mb = _REVISION_RE.match(pb.raw)
        assert ma is not None and mb is not None
        na, nb = int(ma.group(1)), int(mb.group(1))
        return -1 if na < nb else (1 if na > nb else 0)
    if pa.raw == pb.raw:
        return 0
    return -1 if pa.raw < pb.raw else 1


# ---------------------------------------------------------------------------
# 6.4 Version Metadata, Records, Aliases & Audit Events
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ConventionVersion:
    """Immutable bitemporal and provenance metadata envelope for a convention revision."""

    convention_id: str
    version: str
    effective_from: date | None = None
    effective_to: date | None = None
    published_at: datetime | None = None
    recorded_at: datetime | None = None
    supersedes: str | None = None
    schema_version: str = CURRENT_SCHEMA_VERSION
    provider_id: str | None = None
    provider_version: str | None = None
    content_hash: str = ""
    change_reason: str | None = None
    status: ConventionStatus = ConventionStatus.ACTIVE
    retrieved_at: datetime | None = None
    superseded_at: datetime | None = None
    scope_key: str = "global"
    methodology_version: str | None = None
    package_version: str = commodex.__version__

    def __post_init__(self) -> None:
        cid = str(ConventionId(self.convention_id))
        ver = str(ConventionVersionLabel(self.version))
        ef = _coerce_date(self.effective_from, "effective_from")
        et = _coerce_date(self.effective_to, "effective_to")
        if ef is not None and et is not None and ef >= et:
            raise InvalidConventionVersionError(
                "Half-open effective period [effective_from, effective_to) requires effective_from < effective_to",
                convention_id=cid,
                requested_version=ver,
            )
        pub = _coerce_utc(self.published_at, "published_at")
        rec = _coerce_utc(self.recorded_at, "recorded_at")
        ret = _coerce_utc(self.retrieved_at, "retrieved_at")
        sup_at = _coerce_utc(self.superseded_at, "superseded_at")
        sup = str(ConventionVersionLabel(self.supersedes)) if self.supersedes is not None else None
        if sup == ver:
            raise ConventionSupersessionError(
                f"Version {ver!r} of {cid!r} cannot supersede itself",
                convention_id=cid,
                requested_version=ver,
            )
        status = ConventionStatus(self.status)
        if not isinstance(self.schema_version, str) or not self.schema_version.strip():
            raise InvalidConventionVersionError("schema_version must be non-empty", field="schema_version")
        object.__setattr__(self, "convention_id", cid)
        object.__setattr__(self, "version", ver)
        object.__setattr__(self, "effective_from", ef)
        object.__setattr__(self, "effective_to", et)
        object.__setattr__(self, "published_at", pub)
        object.__setattr__(self, "recorded_at", rec)
        object.__setattr__(self, "retrieved_at", ret)
        object.__setattr__(self, "superseded_at", sup_at)
        object.__setattr__(self, "supersedes", sup)
        object.__setattr__(self, "schema_version", self.schema_version.strip())
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "scope_key", (self.scope_key or "global").strip() or "global")


@dataclass(frozen=True, slots=True)
class VersionedConventionRecord:
    """Immutable pairing of a :class:`ConventionSpec` and its :class:`ConventionVersion` metadata."""

    spec: ConventionSpec
    meta: ConventionVersion

    def __post_init__(self) -> None:
        if not isinstance(self.spec, ConventionSpec):
            raise TypeError("spec must be a ConventionSpec")
        if not isinstance(self.meta, ConventionVersion):
            raise TypeError("meta must be a ConventionVersion")
        if self.spec.convention_id != self.meta.convention_id:
            raise IncompatibleConventionVersionError(
                f"Spec convention_id {self.spec.convention_id!r} disagrees with metadata {self.meta.convention_id!r}",
                convention_id=self.spec.convention_id,
            )
        if self.spec.version != self.meta.version:
            raise IncompatibleConventionVersionError(
                f"Spec version {self.spec.version!r} disagrees with metadata {self.meta.version!r}",
                convention_id=self.spec.convention_id,
                requested_version=self.meta.version,
            )
        expected_hash = fingerprint_version(self.spec)
        if not self.meta.content_hash:
            object.__setattr__(self, "meta", replace(self.meta, content_hash=expected_hash))
        elif self.meta.content_hash != expected_hash:
            raise IncompatibleConventionVersionError(
                f"Content hash mismatch for {self.spec.convention_id}@{self.spec.version}",
                convention_id=self.spec.convention_id,
                requested_version=self.spec.version,
            )


@dataclass(frozen=True, slots=True)
class AliasRecord:
    """Effective-dated historical alias mapping ``alias_id -> target_convention_id``."""

    alias_id: str
    target_convention_id: str
    effective_from: date | None = None
    effective_to: date | None = None
    recorded_at: datetime | None = None

    def __post_init__(self) -> None:
        aid = str(ConventionId(self.alias_id))
        tid = str(ConventionId(self.target_convention_id))
        if aid == tid:
            raise ConventionAliasError(f"Alias {aid!r} cannot target itself", convention_id=aid)
        ef = _coerce_date(self.effective_from, "effective_from")
        et = _coerce_date(self.effective_to, "effective_to")
        if ef is not None and et is not None and ef >= et:
            raise ConventionAliasError("Alias effective_from must precede effective_to", convention_id=aid)
        rec = _coerce_utc(self.recorded_at, "recorded_at")
        object.__setattr__(self, "alias_id", aid)
        object.__setattr__(self, "target_convention_id", tid)
        object.__setattr__(self, "effective_from", ef)
        object.__setattr__(self, "effective_to", et)
        object.__setattr__(self, "recorded_at", rec)


@dataclass(frozen=True, slots=True)
class VersionConflict:
    """Diagnostic record describing a version conflict or effective-period overlap."""

    convention_id: str
    conflict_type: str
    versions: tuple[str, ...]
    description: str


@dataclass(frozen=True, slots=True)
class VersionChangeEvent:
    """Append-only revision log entry for version registration, lifecycle transitions, or rollbacks."""

    sequence: int
    event_type: str
    convention_id: str
    version: str
    timestamp: datetime
    previous_version: str | None = None
    status_before: ConventionStatus | None = None
    status_after: ConventionStatus | None = None
    reason: str | None = None
    details: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        ts = _coerce_utc(self.timestamp, "timestamp")
        assert ts is not None
        object.__setattr__(self, "timestamp", ts)
        object.__setattr__(self, "details", freeze_audit_value(dict(self.details)))


@dataclass(frozen=True, slots=True)
class VersionDiff:
    """Structured diff between two versions of a convention."""

    convention_id: str
    from_version: str
    to_version: str
    added_parameters: Mapping[str, object]
    removed_parameters: Mapping[str, object]
    changed_parameters: Mapping[str, tuple[object, object]]
    effective_period_changed: bool
    status_changed: bool
    content_hash_changed: bool


@dataclass(frozen=True, slots=True)
class SnapshotDiff:
    """Structured diff between two :class:`ConventionSnapshot` instances."""

    from_snapshot_id: str
    to_snapshot_id: str
    added_versions: tuple[tuple[str, str], ...]
    removed_versions: tuple[tuple[str, str], ...]
    modified_versions: tuple[tuple[str, str], ...]
    changed_pins: Mapping[str, tuple[str | None, str | None]]
    changed_providers: Mapping[str, tuple[str | None, str | None]]
    changed_calendars: Mapping[str, tuple[str | None, str | None]]
    changed_units: Mapping[str, tuple[str | None, str | None]]
    package_version_changed: bool
    fingerprint_changed: bool


# ---------------------------------------------------------------------------
# 6.7 Immutable Reproducible Snapshot
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ConventionSnapshot:
    """Immutable point-in-time snapshot capturing the full convention environment."""

    snapshot_id: str
    snapshot_version: str
    created_at: datetime
    conventions: tuple[VersionedConventionRecord, ...]
    registry_version: str
    registry_config: Mapping[str, object]
    providers: Mapping[str, str | None]
    overrides: tuple[object, ...]
    aliases: tuple[AliasRecord, ...]
    pins: Mapping[str, str]
    calendar_references: Mapping[str, str | None]
    units_references: Mapping[str, str | None]
    resolution_policies: Mapping[str, object]
    schema_versions: Mapping[str, str]
    calculation_implementations: tuple[str, ...]
    package_version: str
    content_hashes: Mapping[str, str]
    fingerprint: str

    def __post_init__(self) -> None:
        ts = _coerce_utc(self.created_at, "created_at")
        assert ts is not None
        object.__setattr__(self, "created_at", ts)
        object.__setattr__(self, "conventions", tuple(self.conventions))
        object.__setattr__(self, "registry_config", MappingProxyType(dict(self.registry_config)))
        object.__setattr__(self, "providers", MappingProxyType(dict(sorted(self.providers.items()))))
        object.__setattr__(self, "overrides", tuple(self.overrides))
        object.__setattr__(self, "aliases", tuple(self.aliases))
        object.__setattr__(self, "pins", MappingProxyType(dict(sorted(self.pins.items()))))
        object.__setattr__(
            self,
            "calendar_references",
            MappingProxyType(dict(sorted(self.calendar_references.items()))),
        )
        object.__setattr__(
            self,
            "units_references",
            MappingProxyType(dict(sorted(self.units_references.items()))),
        )
        object.__setattr__(
            self,
            "resolution_policies",
            MappingProxyType(dict(sorted(self.resolution_policies.items()))),
        )
        object.__setattr__(
            self,
            "schema_versions",
            MappingProxyType(dict(sorted(self.schema_versions.items()))),
        )
        object.__setattr__(
            self,
            "calculation_implementations",
            tuple(sorted(set(self.calculation_implementations))),
        )
        object.__setattr__(
            self,
            "content_hashes",
            MappingProxyType(dict(sorted(self.content_hashes.items()))),
        )


# ---------------------------------------------------------------------------
# Thread-Safe Append-Only Version Store
# ---------------------------------------------------------------------------


class VersionStore:
    """Thread-safe, append-only bitemporal store for convention versions and snapshots."""

    def __init__(
        self,
        *,
        registry_version: str = "1.0.0",
        registry_config: Mapping[str, object] | None = None,
        providers: Mapping[str, str | None] | None = None,
        calendar_references: Mapping[str, str | None] | None = None,
        units_references: Mapping[str, str | None] | None = None,
        resolution_policies: Mapping[str, object] | None = None,
        calculation_implementations: Iterable[str] = (),
        overrides: Iterable[object] = (),
    ) -> None:
        self._lock = RLock()
        self._records: dict[str, list[VersionedConventionRecord]] = {}
        self._changelog: list[VersionChangeEvent] = []
        self._aliases: list[AliasRecord] = []
        self._pins: dict[str, str] = {}
        self._invalidation_hooks: list[Callable[[], None]] = []
        self._registry_version: str = registry_version
        self._registry_config: dict[str, object] = dict(registry_config or {})
        self._providers: dict[str, str | None] = dict(providers or {})
        self._calendar_references: dict[str, str | None] = dict(calendar_references or {})
        self._units_references: dict[str, str | None] = dict(units_references or {})
        self._resolution_policies: dict[str, object] = dict(resolution_policies or {})
        self._calculation_implementations: set[str] = set(calculation_implementations)
        self._overrides: list[object] = list(overrides)
        self._revision_counter: int = 0

    @property
    def revision_counter(self) -> int:
        with self._lock:
            return self._revision_counter

    def add_invalidation_hook(self, callback: Callable[[], None]) -> None:
        """Register a callback (e.g. ``ResolutionCache.invalidate``) invoked on version mutations."""
        if not callable(callback):
            raise TypeError("Invalidation hook must be callable")
        with self._lock:
            self._invalidation_hooks.append(callback)

    def _notify_invalidation(self) -> None:
        self._revision_counter += 1
        hooks = tuple(self._invalidation_hooks)
        for hook in hooks:
            hook()

    def _append_event(
        self,
        *,
        event_type: str,
        convention_id: str,
        version: str,
        timestamp: datetime | None = None,
        previous_version: str | None = None,
        status_before: ConventionStatus | None = None,
        status_after: ConventionStatus | None = None,
        reason: str | None = None,
        details: Mapping[str, object] | None = None,
    ) -> VersionChangeEvent:
        ev = VersionChangeEvent(
            sequence=len(self._changelog) + 1,
            event_type=event_type,
            convention_id=convention_id,
            version=version,
            timestamp=timestamp or _now_utc(),
            previous_version=previous_version,
            status_before=status_before,
            status_after=status_after,
            reason=reason,
            details=details or {},
        )
        self._changelog.append(ev)
        return ev

    def _get_records_locked(self, convention_id: str) -> list[VersionedConventionRecord]:
        cid = str(ConventionId(convention_id))
        return self._records.get(cid, [])

    def _detect_supersession_cycle_locked(
        self,
        convention_id: str,
        new_version: str,
        supersedes: str | None,
    ) -> None:
        if supersedes is None:
            return
        by_ver = {rec.meta.version: rec.meta.supersedes for rec in self._records.get(convention_id, ())}
        by_ver[new_version] = supersedes
        visited: set[str] = {new_version}
        cursor: str | None = supersedes
        while cursor is not None:
            if cursor in visited:
                raise ConventionSupersessionError(
                    f"Supersession cycle detected for {convention_id!r} involving version {cursor!r}",
                    convention_id=convention_id,
                    requested_version=new_version,
                )
            visited.add(cursor)
            cursor = by_ver.get(cursor)

    def register_version(
        self,
        spec: ConventionSpec,
        *,
        effective_from: date | None = None,
        effective_to: date | None = None,
        published_at: datetime | UTCTimestamp | str | None = None,
        recorded_at: datetime | UTCTimestamp | str | None = None,
        retrieved_at: datetime | UTCTimestamp | str | None = None,
        supersedes: str | None = None,
        schema_version: str = CURRENT_SCHEMA_VERSION,
        provider_id: str | None = None,
        provider_version: str | None = None,
        change_reason: str | None = None,
        status: ConventionStatus = ConventionStatus.ACTIVE,
        scope_key: str = "global",
        methodology_version: str | None = None,
        strict_semver: bool = False,
        allow_overlap: bool = False,
    ) -> VersionedConventionRecord:
        if not isinstance(spec, ConventionSpec):
            raise TypeError("spec must be a ConventionSpec")
        validate_version(spec.version, strict_semver=strict_semver)
        ef = effective_from if effective_from is not None else spec.effective_period.start
        et = effective_to if effective_to is not None else spec.effective_period.end
        rec_ts = _coerce_utc(recorded_at, "recorded_at") if recorded_at is not None else _now_utc()
        pub_ts = _coerce_utc(published_at, "published_at")
        ret_ts = _coerce_utc(retrieved_at, "retrieved_at")
        meta = ConventionVersion(
            convention_id=spec.convention_id,
            version=spec.version,
            effective_from=ef,
            effective_to=et,
            published_at=pub_ts,
            recorded_at=rec_ts,
            retrieved_at=ret_ts,
            supersedes=supersedes,
            schema_version=schema_version,
            provider_id=provider_id,
            provider_version=provider_version,
            content_hash=fingerprint_version(spec),
            change_reason=change_reason,
            status=status,
            scope_key=scope_key,
            methodology_version=methodology_version,
        )
        record = VersionedConventionRecord(spec=spec, meta=meta)

        with self._lock:
            existing = self._records.setdefault(spec.convention_id, [])
            if any(r.meta.version == spec.version for r in existing):
                raise DuplicateConventionError(
                    f"Version {spec.version!r} of {spec.convention_id!r} already exists; historical versions are immutable",
                    convention_id=spec.convention_id,
                    requested_version=spec.version,
                )
            if supersedes is not None and not any(r.meta.version == supersedes for r in existing):
                raise ConventionSupersessionError(
                    f"Superseded target version {supersedes!r} not found for {spec.convention_id!r}",
                    convention_id=spec.convention_id,
                    requested_version=supersedes,
                    available_versions=[r.meta.version for r in existing],
                )
            self._detect_supersession_cycle_locked(spec.convention_id, spec.version, supersedes)

            # Close superseded target if explicit supersession supplied
            updated_existing: list[VersionedConventionRecord] = []
            for prev in existing:
                if supersedes is not None and prev.meta.version == supersedes:
                    prev_meta = replace(
                        prev.meta,
                        status=ConventionStatus.SUPERSEDED,
                        superseded_at=rec_ts,
                    )
                    updated_existing.append(VersionedConventionRecord(spec=prev.spec, meta=prev_meta))
                else:
                    updated_existing.append(prev)

            # Check effective-period overlaps within same scope and active knowledge-time view
            if not allow_overlap and status is ConventionStatus.ACTIVE:
                for prev in updated_existing:
                    if (
                        prev.meta.scope_key == meta.scope_key
                        and prev.meta.status is ConventionStatus.ACTIVE
                        and prev.meta.superseded_at is None
                        and _periods_overlap(
                            prev.meta.effective_from,
                            prev.meta.effective_to,
                            meta.effective_from,
                            meta.effective_to,
                        )
                    ):
                        raise OverlappingEffectivePeriodError(
                            f"Active version {meta.version!r} overlaps effective period of {prev.meta.version!r} "
                            f"in scope {meta.scope_key!r}",
                            convention_id=spec.convention_id,
                            candidates=(prev.meta.version, meta.version),
                        )

            self._records[spec.convention_id] = [*updated_existing, record]
            if provider_id is not None:
                self._providers[provider_id] = provider_version
            self._append_event(
                event_type="register_version",
                convention_id=spec.convention_id,
                version=spec.version,
                timestamp=rec_ts,
                previous_version=supersedes,
                status_after=meta.status,
                reason=change_reason,
            )
            self._notify_invalidation()
            return record

    def _resolve_alias_locked(
        self,
        convention_id: str,
        *,
        effective_date: date | None = None,
        recorded_as_of: datetime | None = None,
    ) -> str:
        cid = str(ConventionId(convention_id))
        visited: set[str] = {cid}
        cursor = cid
        while True:
            matches = [
                a
                for a in self._aliases
                if a.alias_id == cursor
                and (effective_date is None or _effective_contains(a.effective_from, a.effective_to, effective_date))
                and (recorded_as_of is None or a.recorded_at is None or a.recorded_at <= recorded_as_of)
            ]
            if not matches:
                return cursor
            # Select most recently recorded alias matching the effective date
            chosen = max(
                matches,
                key=lambda a: (
                    a.recorded_at or datetime.min.replace(tzinfo=UTC_TZ),
                    a.effective_from or date.min,
                ),
            )
            if chosen.target_convention_id in visited:
                raise CircularConventionReferenceError(
                    f"Circular alias resolution detected for {cid!r}",
                    convention_id=cid,
                )
            visited.add(chosen.target_convention_id)
            cursor = chosen.target_convention_id


# ---------------------------------------------------------------------------
# 6.5 Required Functions
# ---------------------------------------------------------------------------


def fingerprint_version(spec_or_record: ConventionSpec | VersionedConventionRecord) -> str:
    """Compute a deterministic SHA-256 content hash for a convention spec or version record."""
    spec = spec_or_record.spec if isinstance(spec_or_record, VersionedConventionRecord) else spec_or_record
    if not isinstance(spec, ConventionSpec):
        raise TypeError("Expected ConventionSpec or VersionedConventionRecord")
    return _compute_fingerprint(_serialise_dict(spec))


def register_version(
    store: VersionStore,
    spec: ConventionSpec,
    **kwargs: Any,
) -> VersionedConventionRecord:
    """Register an immutable convention revision in ``store``."""
    return store.register_version(spec, **kwargs)


def register_alias(
    store: VersionStore,
    alias_id: str,
    target_convention_id: str,
    *,
    effective_from: date | None = None,
    effective_to: date | None = None,
    recorded_at: datetime | UTCTimestamp | str | None = None,
) -> AliasRecord:
    """Register an effective-dated historical alias mapping."""
    rec = AliasRecord(
        alias_id=alias_id,
        target_convention_id=target_convention_id,
        effective_from=effective_from,
        effective_to=effective_to,
        recorded_at=_coerce_utc(recorded_at, "recorded_at") if recorded_at is not None else _now_utc(),
    )
    with store._lock:
        store._aliases.append(rec)
        try:
            # Verify no immediate cycle at effective_from (atomic rollback on failure)
            store._resolve_alias_locked(rec.alias_id, effective_date=rec.effective_from)
        except CircularConventionReferenceError:
            store._aliases.pop()
            raise
        store._append_event(
            event_type="register_alias",
            convention_id=rec.alias_id,
            version="alias",
            timestamp=rec.recorded_at,
            reason=f"Alias {rec.alias_id} -> {rec.target_convention_id}",
        )
        store._notify_invalidation()
    return rec


def resolve_historical_alias(
    store: VersionStore,
    convention_id: str,
    *,
    effective_date: date | None = None,
    recorded_as_of: datetime | UTCTimestamp | str | None = None,
) -> str:
    """Resolve historical alias chains as of an optional effective date and ingestion timestamp."""
    rec_dt = _coerce_utc(recorded_as_of, "recorded_as_of")
    eff = _coerce_date(effective_date, "effective_date")
    with store._lock:
        return store._resolve_alias_locked(convention_id, effective_date=eff, recorded_as_of=rec_dt)


def get_version(
    store: VersionStore,
    convention_id: str,
    version: str,
    *,
    effective_date: date | None = None,
) -> VersionedConventionRecord:
    """Retrieve a specific immutable version record (resolving aliases if applicable)."""
    ver = str(ConventionVersionLabel(version))
    with store._lock:
        cid = store._resolve_alias_locked(convention_id, effective_date=effective_date)
        records = store._records.get(cid, ())
        if not records:
            raise ConventionNotFoundError(
                f"Convention {convention_id!r} not found",
                convention_id=convention_id,
                requested_version=ver,
            )
        for rec in records:
            if rec.meta.version == ver:
                return rec
        raise ConventionVersionNotFoundError(
            f"Version {ver!r} not found for convention {cid!r}",
            convention_id=cid,
            requested_version=ver,
            available_versions=[r.meta.version for r in records],
        )


def list_versions(
    store: VersionStore,
    convention_id: str,
    *,
    include_draft: bool = False,
    include_withdrawn: bool = False,
    statuses: Iterable[ConventionStatus] | None = None,
) -> tuple[VersionedConventionRecord, ...]:
    """List immutable version records for ``convention_id`` in registration order."""
    allowed = set(ConventionStatus(s) for s in statuses) if statuses is not None else None
    with store._lock:
        cid = store._resolve_alias_locked(convention_id)
        records = store._records.get(cid, ())
        out: list[VersionedConventionRecord] = []
        for rec in records:
            if allowed is not None:
                if rec.meta.status in allowed:
                    out.append(rec)
                continue
            if rec.meta.status is ConventionStatus.DRAFT and not include_draft:
                continue
            if rec.meta.status is ConventionStatus.WITHDRAWN and not include_withdrawn:
                continue
            out.append(rec)
        return tuple(out)


def get_latest_version(
    store: VersionStore,
    convention_id: str,
    *,
    respect_pin: bool = True,
    include_deprecated: bool = False,
    scope_key: str | None = None,
) -> VersionedConventionRecord:
    """Return the pinned version (if ``respect_pin``) or highest active version."""
    with store._lock:
        cid = store._resolve_alias_locked(convention_id)
        if respect_pin and cid in store._pins:
            return get_version(store, cid, store._pins[cid])
        records = store._records.get(cid, ())
        if not records:
            raise ConventionNotFoundError(f"Convention {convention_id!r} not found", convention_id=convention_id)
        allowed = {ConventionStatus.ACTIVE}
        if include_deprecated:
            allowed.add(ConventionStatus.DEPRECATED)
        candidates = [
            r
            for r in records
            if r.meta.status in allowed and (scope_key is None or r.meta.scope_key == scope_key)
        ]
        if not candidates:
            raise ConventionVersionNotFoundError(
                f"No active version available for {cid!r}",
                convention_id=cid,
                available_versions=[r.meta.version for r in records],
            )
        best = candidates[0]
        for cand in candidates[1:]:
            if compare_versions(cand.meta.version, best.meta.version) > 0:
                best = cand
        return best


def get_effective_version(
    store: VersionStore,
    convention_id: str,
    effective_date: date,
    *,
    scope_key: str = "global",
    respect_pin: bool = True,
    include_superseded: bool = False,
) -> VersionedConventionRecord:
    """Return the version effective on ``effective_date`` under half-open ``[effective_from, effective_to)``."""
    eff = _coerce_date(effective_date, "effective_date")
    assert eff is not None
    with store._lock:
        cid = store._resolve_alias_locked(convention_id, effective_date=eff)
        if respect_pin and cid in store._pins:
            pinned = get_version(store, cid, store._pins[cid], effective_date=eff)
            if not _effective_contains(pinned.meta.effective_from, pinned.meta.effective_to, eff):
                raise HistoricalConventionUnavailableError(
                    f"Pinned version {pinned.meta.version!r} of {cid!r} is not effective on {eff.isoformat()}",
                    convention_id=cid,
                    requested_version=pinned.meta.version,
                    context={"effective_date": eff},
                )
            return pinned
        records = store._records.get(cid, ())
        if not records:
            raise ConventionNotFoundError(f"Convention {convention_id!r} not found", convention_id=convention_id)
        eligible_statuses = {ConventionStatus.ACTIVE, ConventionStatus.DEPRECATED}
        if include_superseded:
            eligible_statuses.update({ConventionStatus.SUPERSEDED, ConventionStatus.ARCHIVED})
        matches = [
            r
            for r in records
            if r.meta.scope_key == scope_key
            and r.meta.status in eligible_statuses
            and _effective_contains(r.meta.effective_from, r.meta.effective_to, eff)
        ]
        if not matches:
            raise HistoricalConventionUnavailableError(
                f"No version of {cid!r} is effective on {eff.isoformat()} (possible effective-period gap)",
                convention_id=cid,
                available_versions=[r.meta.version for r in records],
                context={"effective_date": eff, "scope_key": scope_key},
            )
        if len(matches) > 1:
            # Prefer non-superseded if include_superseded is True
            non_sup = [r for r in matches if r.meta.status in (ConventionStatus.ACTIVE, ConventionStatus.DEPRECATED)]
            if len(non_sup) == 1:
                return non_sup[0]
            raise OverlappingEffectivePeriodError(
                f"Multiple versions of {cid!r} match effective_date {eff.isoformat()}",
                convention_id=cid,
                candidates=[r.meta.version for r in matches],
                context={"effective_date": eff},
            )
        return matches[0]


def get_version_as_of(
    store: VersionStore,
    convention_id: str,
    effective_date: date,
    as_of: datetime | UTCTimestamp | str,
    *,
    recorded_as_of: datetime | UTCTimestamp | str | None = None,
    scope_key: str = "global",
    unknown_publication: UnknownPublicationPolicy | str = UnknownPublicationPolicy.RAISE,
) -> VersionedConventionRecord:
    """Point-in-time bitemporal lookup preventing future-information leakage.

    Selects the version applicable to ``effective_date`` that was known on or before
    ``as_of`` (publication time) and, if supplied, ingested on or before ``recorded_as_of``.
    Superseded and archived historical versions remain accessible when they were active
    at ``as_of``.
    """
    eff = _coerce_date(effective_date, "effective_date")
    assert eff is not None
    as_of_dt = _coerce_utc(as_of, "as_of")
    assert as_of_dt is not None
    rec_cutoff = _coerce_utc(recorded_as_of, "recorded_as_of")
    policy = UnknownPublicationPolicy(unknown_publication)

    with store._lock:
        cid = store._resolve_alias_locked(convention_id, effective_date=eff, recorded_as_of=rec_cutoff or as_of_dt)
        records = store._records.get(cid, ())
        if not records:
            raise ConventionNotFoundError(f"Convention {convention_id!r} not found", convention_id=convention_id)

        eligible: list[VersionedConventionRecord] = []
        for rec in records:
            meta = rec.meta
            if meta.scope_key != scope_key:
                continue
            if meta.status in (ConventionStatus.DRAFT, ConventionStatus.WITHDRAWN):
                continue
            if not _effective_contains(meta.effective_from, meta.effective_to, eff):
                continue

            # Knowledge-time / publication-time gate (no look-ahead bias)
            if meta.published_at is None:
                if policy is UnknownPublicationPolicy.RAISE:
                    raise HistoricalConventionUnavailableError(
                        f"Version {meta.version!r} of {cid!r} has unknown published_at; "
                        "cannot verify point-in-time availability under RAISE policy",
                        convention_id=cid,
                        requested_version=meta.version,
                        context={"effective_date": eff, "as_of": as_of_dt},
                    )
                if policy is UnknownPublicationPolicy.EXCLUDE:
                    continue
            elif meta.published_at > as_of_dt:
                continue

            # Optional local ingestion-time cutoff
            if rec_cutoff is not None and meta.recorded_at is not None and meta.recorded_at > rec_cutoff:
                continue

            # If superseded before both knowledge and recorded cutoffs, skip if superseding record is eligible
            if meta.superseded_at is not None:
                cutoff = rec_cutoff if rec_cutoff is not None else as_of_dt
                if meta.superseded_at <= cutoff:
                    continue

            eligible.append(rec)

        if not eligible:
            raise HistoricalConventionUnavailableError(
                f"No historical version of {cid!r} was effective on {eff.isoformat()} as of {as_of_dt.isoformat()}",
                convention_id=cid,
                available_versions=[r.meta.version for r in records],
                context={"effective_date": eff, "as_of": as_of_dt, "scope_key": scope_key},
            )

        # Pick the latest known revision at as_of (highest published_at, then recorded_at, then version)
        return max(
            eligible,
            key=lambda r: (
                r.meta.published_at or datetime.min.replace(tzinfo=UTC_TZ),
                r.meta.recorded_at or datetime.min.replace(tzinfo=UTC_TZ),
                r.meta.version,
            ),
        )


def supersede_version(
    store: VersionStore,
    old_version: str,
    new_spec: ConventionSpec,
    *,
    effective_from: date | None = None,
    effective_to: date | None = None,
    published_at: datetime | UTCTimestamp | str | None = None,
    recorded_at: datetime | UTCTimestamp | str | None = None,
    retrieved_at: datetime | UTCTimestamp | str | None = None,
    change_reason: str | None = None,
    provider_id: str | None = None,
    provider_version: str | None = None,
    scope_key: str = "global",
) -> VersionedConventionRecord:
    """Register ``new_spec`` as the explicit successor to ``old_version`` while preserving history."""
    return store.register_version(
        new_spec,
        effective_from=effective_from,
        effective_to=effective_to,
        published_at=published_at,
        recorded_at=recorded_at,
        retrieved_at=retrieved_at,
        supersedes=old_version,
        change_reason=change_reason or f"Supersedes {old_version}",
        provider_id=provider_id,
        provider_version=provider_version,
        scope_key=scope_key,
    )


def _transition_status(
    store: VersionStore,
    convention_id: str,
    version: str,
    new_status: ConventionStatus,
    *,
    event_type: str,
    reason: str | None = None,
    timestamp: datetime | UTCTimestamp | str | None = None,
) -> VersionedConventionRecord:
    ver = str(ConventionVersionLabel(version))
    ts = _coerce_utc(timestamp, "timestamp") if timestamp is not None else _now_utc()
    with store._lock:
        cid = store._resolve_alias_locked(convention_id)
        records = store._records.get(cid)
        if not records:
            raise ConventionNotFoundError(f"Convention {convention_id!r} not found", convention_id=convention_id)
        for idx, rec in enumerate(records):
            if rec.meta.version == ver:
                old_status = rec.meta.status
                updated = VersionedConventionRecord(
                    spec=rec.spec,
                    meta=replace(rec.meta, status=new_status, change_reason=reason or rec.meta.change_reason),
                )
                records[idx] = updated
                store._append_event(
                    event_type=event_type,
                    convention_id=cid,
                    version=ver,
                    timestamp=ts,
                    status_before=old_status,
                    status_after=new_status,
                    reason=reason,
                )
                store._notify_invalidation()
                return updated
        raise ConventionVersionNotFoundError(
            f"Version {ver!r} not found for {cid!r}",
            convention_id=cid,
            requested_version=ver,
            available_versions=[r.meta.version for r in records],
        )


def deprecate_version(
    store: VersionStore,
    convention_id: str,
    version: str,
    *,
    reason: str | None = None,
    timestamp: datetime | UTCTimestamp | str | None = None,
) -> VersionedConventionRecord:
    """Mark a convention version as ``DEPRECATED`` while retaining historical accessibility."""
    return _transition_status(
        store,
        convention_id,
        version,
        ConventionStatus.DEPRECATED,
        event_type="deprecate_version",
        reason=reason,
        timestamp=timestamp,
    )


def withdraw_version(
    store: VersionStore,
    convention_id: str,
    version: str,
    *,
    reason: str | None = None,
    timestamp: datetime | UTCTimestamp | str | None = None,
) -> VersionedConventionRecord:
    """Mark a convention version as ``WITHDRAWN`` from ordinary use without deleting it."""
    return _transition_status(
        store,
        convention_id,
        version,
        ConventionStatus.WITHDRAWN,
        event_type="withdraw_version",
        reason=reason,
        timestamp=timestamp,
    )


def rollback_version(
    store: VersionStore,
    convention_id: str,
    target_version: str,
    new_version: str,
    *,
    published_at: datetime | UTCTimestamp | str | None = None,
    recorded_at: datetime | UTCTimestamp | str | None = None,
    reason: str | None = None,
) -> VersionedConventionRecord:
    """Roll back to ``target_version`` by appending ``new_version`` without destroying history."""
    with store._lock:
        cid = store._resolve_alias_locked(convention_id)
        target = get_version(store, cid, target_version)
        current = get_latest_version(store, cid, respect_pin=False, include_deprecated=True)
        rolled_spec = replace(target.spec, version=new_version)
        rec = store.register_version(
            rolled_spec,
            effective_from=current.meta.effective_from,
            effective_to=current.meta.effective_to,
            published_at=published_at,
            recorded_at=recorded_at,
            supersedes=current.meta.version,
            change_reason=reason or f"Rollback from {current.meta.version} to {target_version}",
            scope_key=current.meta.scope_key,
        )
        store._append_event(
            event_type="rollback_version",
            convention_id=cid,
            version=new_version,
            previous_version=current.meta.version,
            status_after=rec.meta.status,
            reason=reason or f"Rolled back to content of {target_version}",
            details={"restored_from_version": target_version},
        )
        return rec


def detect_version_conflicts(
    source: VersionStore | Iterable[VersionedConventionRecord],
    *,
    convention_id: str | None = None,
) -> tuple[VersionConflict, ...]:
    """Inspect version records for duplicate versions, active overlaps, and supersession anomalies."""
    if isinstance(source, VersionStore):
        with source._lock:
            if convention_id is not None:
                cid = source._resolve_alias_locked(convention_id)
                records = tuple(source._records.get(cid, ()))
            else:
                records = tuple(r for recs in source._records.values() for r in recs)
    else:
        records = tuple(source)
        if convention_id is not None:
            records = tuple(r for r in records if r.meta.convention_id == convention_id)

    conflicts: list[VersionConflict] = []
    by_cid: dict[str, list[VersionedConventionRecord]] = {}
    for rec in records:
        by_cid.setdefault(rec.meta.convention_id, []).append(rec)

    for cid, recs in by_cid.items():
        seen_versions: set[str] = set()
        for rec in recs:
            v = rec.meta.version
            if v in seen_versions:
                conflicts.append(
                    VersionConflict(
                        convention_id=cid,
                        conflict_type="duplicate_version",
                        versions=(v, v),
                        description=f"Duplicate version {v!r} for {cid!r}",
                    )
                )
            seen_versions.add(v)
            if (
                rec.meta.published_at is not None
                and rec.meta.superseded_at is not None
                and rec.meta.published_at > rec.meta.superseded_at
            ):
                conflicts.append(
                    VersionConflict(
                        convention_id=cid,
                        conflict_type="publication_after_supersession",
                        versions=(v,),
                        description=f"Version {v!r} published_at exceeds superseded_at",
                    )
                )

        # Effective-period overlap among concurrently active records in the same scope
        active = [r for r in recs if r.meta.status is ConventionStatus.ACTIVE and r.meta.superseded_at is None]
        for i, a in enumerate(active):
            for b in active[i + 1 :]:
                if a.meta.scope_key == b.meta.scope_key and _periods_overlap(
                    a.meta.effective_from,
                    a.meta.effective_to,
                    b.meta.effective_from,
                    b.meta.effective_to,
                ):
                    conflicts.append(
                        VersionConflict(
                            convention_id=cid,
                            conflict_type="effective_period_overlap",
                            versions=(a.meta.version, b.meta.version),
                            description=(
                                f"Active versions {a.meta.version!r} and {b.meta.version!r} "
                                f"overlap in scope {a.meta.scope_key!r}"
                            ),
                        )
                    )

        # Supersession cycle detection
        sup_map = {r.meta.version: r.meta.supersedes for r in recs}
        for ver in sup_map:
            visited: set[str] = {ver}
            cur = sup_map[ver]
            while cur is not None:
                if cur in visited:
                    conflicts.append(
                        VersionConflict(
                            convention_id=cid,
                            conflict_type="supersession_cycle",
                            versions=tuple(sorted(visited)),
                            description=f"Supersession cycle detected involving {cur!r}",
                        )
                    )
                    break
                visited.add(cur)
                cur = sup_map.get(cur)
    return tuple(conflicts)


def validate_effective_periods(
    source: VersionStore | Iterable[VersionedConventionRecord],
    *,
    convention_id: str | None = None,
) -> tuple[EffectivePeriod, ...]:
    """Validate that active versions have non-overlapping effective periods; gaps are permitted."""
    conflicts = [
        c
        for c in detect_version_conflicts(source, convention_id=convention_id)
        if c.conflict_type == "effective_period_overlap"
    ]
    if conflicts:
        first = conflicts[0]
        raise OverlappingEffectivePeriodError(
            first.description,
            convention_id=first.convention_id,
            candidates=first.versions,
        )
    if isinstance(source, VersionStore):
        with source._lock:
            recs = (
                source._records.get(source._resolve_alias_locked(convention_id), ())
                if convention_id is not None
                else [r for rs in source._records.values() for r in rs]
            )
    else:
        recs = list(source)
    return tuple(
        EffectivePeriod(start=r.meta.effective_from, end=r.meta.effective_to)
        for r in recs
        if r.meta.status is ConventionStatus.ACTIVE
    )


def pin_version(store: VersionStore, convention_id: str, version: str) -> VersionedConventionRecord:
    """Pin ``convention_id`` to an exact existing ``version``."""
    with store._lock:
        rec = get_version(store, convention_id, version)
        store._pins[rec.meta.convention_id] = rec.meta.version
        store._append_event(
            event_type="pin_version",
            convention_id=rec.meta.convention_id,
            version=rec.meta.version,
        )
        store._notify_invalidation()
        return rec


def unpin_version(store: VersionStore, convention_id: str) -> str | None:
    """Remove any active version pin for ``convention_id`` and return the previously pinned version."""
    with store._lock:
        cid = store._resolve_alias_locked(convention_id)
        prev = store._pins.pop(cid, None)
        if prev is not None:
            store._append_event(event_type="unpin_version", convention_id=cid, version=prev)
            store._notify_invalidation()
        return prev


def diff_versions(
    store_or_a: VersionStore | VersionedConventionRecord,
    b_or_convention_id: VersionedConventionRecord | str,
    from_version: str | None = None,
    to_version: str | None = None,
) -> VersionDiff:
    """Compute a structured diff between two versions (by record pair or store lookup)."""
    if isinstance(store_or_a, VersionedConventionRecord) and isinstance(
        b_or_convention_id, VersionedConventionRecord
    ):
        rec_a, rec_b = store_or_a, b_or_convention_id
    elif isinstance(store_or_a, VersionStore) and isinstance(b_or_convention_id, str):
        if from_version is None or to_version is None:
            raise ValueError("from_version and to_version are required when diffing from a VersionStore")
        rec_a = get_version(store_or_a, b_or_convention_id, from_version)
        rec_b = get_version(store_or_a, b_or_convention_id, to_version)
    else:
        raise TypeError("Expected (VersionedConventionRecord, VersionedConventionRecord) or (VersionStore, id, v1, v2)")

    pa = dict(rec_a.spec.parameters)
    pb = dict(rec_b.spec.parameters)
    added = {k: pb[k] for k in pb.keys() - pa.keys()}
    removed = {k: pa[k] for k in pa.keys() - pb.keys()}
    changed = {k: (pa[k], pb[k]) for k in pa.keys() & pb.keys() if pa[k] != pb[k]}
    return VersionDiff(
        convention_id=rec_a.meta.convention_id,
        from_version=rec_a.meta.version,
        to_version=rec_b.meta.version,
        added_parameters=MappingProxyType(added),
        removed_parameters=MappingProxyType(removed),
        changed_parameters=MappingProxyType(changed),
        effective_period_changed=(
            rec_a.meta.effective_from != rec_b.meta.effective_from
            or rec_a.meta.effective_to != rec_b.meta.effective_to
        ),
        status_changed=rec_a.meta.status != rec_b.meta.status,
        content_hash_changed=rec_a.meta.content_hash != rec_b.meta.content_hash,
    )


def get_version_history(store: VersionStore, convention_id: str) -> tuple[VersionedConventionRecord, ...]:
    """Return the complete append-only immutable version history for ``convention_id``."""
    with store._lock:
        cid = store._resolve_alias_locked(convention_id)
        return tuple(store._records.get(cid, ()))


def get_change_log(
    store: VersionStore,
    *,
    convention_id: str | None = None,
) -> tuple[VersionChangeEvent, ...]:
    """Return the append-only change log (optionally filtered to ``convention_id``)."""
    with store._lock:
        if convention_id is None:
            return tuple(store._changelog)
        cid = store._resolve_alias_locked(convention_id)
        return tuple(ev for ev in store._changelog if ev.convention_id == cid)


def migrate_version(
    record: VersionedConventionRecord,
    target_schema_version: str = CURRENT_SCHEMA_VERSION,
    *,
    migrator: Callable[[Mapping[str, Any]], Mapping[str, Any]] | None = None,
) -> VersionedConventionRecord:
    """Migrate a versioned convention payload to ``target_schema_version`` non-destructively."""
    payload = {
        "schema_version": record.meta.schema_version,
        "convention_id": record.spec.convention_id,
        "convention_family": record.spec.family.value,
        "convention_version": record.spec.version,
        "type": "convention_spec",
        "effective_from": record.meta.effective_from.isoformat() if record.meta.effective_from else None,
        "effective_to": record.meta.effective_to.isoformat() if record.meta.effective_to else None,
        "parameters": _serialise_dict(dict(record.spec.parameters)),
        "references": [],
        "metadata": {},
    }
    if migrator is not None:
        migrated = dict(migrator(payload))
        migrated["schema_version"] = target_schema_version
    else:
        migrated = migrate_payload(payload, target_version=target_schema_version)
    new_params = _deserialise_dict(migrated["parameters"])
    new_spec = replace(record.spec, parameters=new_params)
    new_meta = replace(
        record.meta,
        schema_version=str(migrated["schema_version"]),
        content_hash=fingerprint_version(new_spec),
    )
    return VersionedConventionRecord(spec=new_spec, meta=new_meta)


def validate_compatibility(
    version_a: str,
    version_b: str,
    *,
    allow_minor_upgrade: bool = True,
) -> bool:
    """Check semantic version compatibility between ``version_a`` and ``version_b``."""
    pa = parse_version(version_a)
    pb = parse_version(version_b)
    if pa.is_semver and pb.is_semver:
        if pa.major != pb.major:
            raise IncompatibleConventionVersionError(
                f"Major version mismatch between {version_a!r} and {version_b!r}",
                requested_version=version_a,
                available_versions=(version_b,),
            )
        if not allow_minor_upgrade and pa.minor != pb.minor:
            raise IncompatibleConventionVersionError(
                f"Minor version mismatch between {version_a!r} and {version_b!r}",
                requested_version=version_a,
                available_versions=(version_b,),
            )
        return True
    if pa.raw != pb.raw:
        raise IncompatibleConventionVersionError(
            f"External non-SemVer versions {version_a!r} and {version_b!r} must match exactly",
            requested_version=version_a,
            available_versions=(version_b,),
        )
    return True


def create_snapshot(
    store: VersionStore,
    *,
    snapshot_id: str,
    snapshot_version: str = "1.0.0",
    created_at: datetime | UTCTimestamp | str | None = None,
) -> ConventionSnapshot:
    """Atomically capture an immutable, fingerprinted :class:`ConventionSnapshot`."""
    validate_version(snapshot_version)
    ts = _coerce_utc(created_at, "created_at") if created_at is not None else _now_utc()
    assert ts is not None
    with store._lock:
        all_records = tuple(
            rec
            for cid in sorted(store._records.keys())
            for rec in store._records[cid]
        )
        content_hashes = {
            f"{rec.meta.convention_id}@{rec.meta.version}": rec.meta.content_hash
            for rec in all_records
        }
        schema_versions = {
            f"{rec.meta.convention_id}@{rec.meta.version}": rec.meta.schema_version
            for rec in all_records
        }
        canonical_payload = {
            "snapshot_version": snapshot_version,
            "registry_version": store._registry_version,
            "registry_config": _serialise_dict(store._registry_config),
            "providers": dict(sorted(store._providers.items())),
            "overrides": _serialise_dict(tuple(store._overrides)),
            "aliases": [
                {
                    "alias_id": a.alias_id,
                    "target_convention_id": a.target_convention_id,
                    "effective_from": a.effective_from.isoformat() if a.effective_from else None,
                    "effective_to": a.effective_to.isoformat() if a.effective_to else None,
                }
                for a in store._aliases
            ],
            "pins": dict(sorted(store._pins.items())),
            "calendar_references": dict(sorted(store._calendar_references.items())),
            "units_references": dict(sorted(store._units_references.items())),
            "resolution_policies": _serialise_dict(store._resolution_policies),
            "schema_versions": dict(sorted(schema_versions.items())),
            "calculation_implementations": sorted(store._calculation_implementations),
            "package_version": commodex.__version__,
            "content_hashes": dict(sorted(content_hashes.items())),
        }
        fp = _compute_fingerprint(canonical_payload)
        return ConventionSnapshot(
            snapshot_id=snapshot_id,
            snapshot_version=snapshot_version,
            created_at=ts,
            conventions=all_records,
            registry_version=store._registry_version,
            registry_config=dict(store._registry_config),
            providers=dict(store._providers),
            overrides=tuple(store._overrides),
            aliases=tuple(store._aliases),
            pins=dict(store._pins),
            calendar_references=dict(store._calendar_references),
            units_references=dict(store._units_references),
            resolution_policies=dict(store._resolution_policies),
            schema_versions=schema_versions,
            calculation_implementations=tuple(sorted(store._calculation_implementations)),
            package_version=commodex.__version__,
            content_hashes=content_hashes,
            fingerprint=fp,
        )


def restore_snapshot(
    snapshot: ConventionSnapshot,
    *,
    target_store: VersionStore | None = None,
) -> VersionStore:
    """Atomically restore a :class:`ConventionSnapshot` into a new or existing :class:`VersionStore`."""
    if not isinstance(snapshot, ConventionSnapshot):
        raise TypeError("snapshot must be a ConventionSnapshot")
    # Verify every record hash before touching target store (atomic restore)
    for rec in snapshot.conventions:
        key = f"{rec.meta.convention_id}@{rec.meta.version}"
        expected = snapshot.content_hashes.get(key)
        computed = fingerprint_version(rec.spec)
        if expected != computed or rec.meta.content_hash != computed:
            raise IncompatibleConventionVersionError(
                f"Snapshot integrity check failed for {key}",
                convention_id=rec.meta.convention_id,
                requested_version=rec.meta.version,
            )

    grouped: dict[str, list[VersionedConventionRecord]] = {}
    for rec in snapshot.conventions:
        grouped.setdefault(rec.meta.convention_id, []).append(rec)

    store = target_store if target_store is not None else VersionStore()
    with store._lock:
        store._records = grouped
        store._aliases = list(snapshot.aliases)
        store._pins = dict(snapshot.pins)
        store._registry_version = snapshot.registry_version
        store._registry_config = dict(snapshot.registry_config)
        store._providers = dict(snapshot.providers)
        store._overrides = list(snapshot.overrides)
        store._calendar_references = dict(snapshot.calendar_references)
        store._units_references = dict(snapshot.units_references)
        store._resolution_policies = dict(snapshot.resolution_policies)
        store._calculation_implementations = set(snapshot.calculation_implementations)
        store._append_event(
            event_type="restore_snapshot",
            convention_id="__snapshot__",
            version=snapshot.snapshot_version,
            reason=f"Restored snapshot {snapshot.snapshot_id}",
            details={"fingerprint": snapshot.fingerprint},
        )
        store._notify_invalidation()
    return store


def compare_snapshots(a: ConventionSnapshot, b: ConventionSnapshot) -> SnapshotDiff:
    """Compare two :class:`ConventionSnapshot` instances across versions, pins, providers, and dependencies."""
    if not isinstance(a, ConventionSnapshot) or not isinstance(b, ConventionSnapshot):
        raise TypeError("Expected two ConventionSnapshot instances")
    map_a = {(r.meta.convention_id, r.meta.version): r.meta.content_hash for r in a.conventions}
    map_b = {(r.meta.convention_id, r.meta.version): r.meta.content_hash for r in b.conventions}

    added = tuple(sorted(map_b.keys() - map_a.keys()))
    removed = tuple(sorted(map_a.keys() - map_b.keys()))
    modified = tuple(sorted(k for k in map_a.keys() & map_b.keys() if map_a[k] != map_b[k]))

    def _dict_diff(da: Mapping[str, str | None], db: Mapping[str, str | None]) -> Mapping[str, tuple[str | None, str | None]]:
        keys = set(da.keys()) | set(db.keys())
        return MappingProxyType({k: (da.get(k), db.get(k)) for k in sorted(keys) if da.get(k) != db.get(k)})

    return SnapshotDiff(
        from_snapshot_id=a.snapshot_id,
        to_snapshot_id=b.snapshot_id,
        added_versions=added,
        removed_versions=removed,
        modified_versions=modified,
        changed_pins=_dict_diff(a.pins, b.pins),
        changed_providers=_dict_diff(a.providers, b.providers),
        changed_calendars=_dict_diff(a.calendar_references, b.calendar_references),
        changed_units=_dict_diff(a.units_references, b.units_references),
        package_version_changed=a.package_version != b.package_version,
        fingerprint_changed=a.fingerprint != b.fingerprint,
    )

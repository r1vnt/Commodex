"""Immutable component types for deterministic observation snapshots (Section 41.2).

Preserves all nine required snapshot components:
1. Observable definitions (identities & versions)
2. Observations (selected values & revisions)
3. Requirements (relevant observation keys)
4. Knowledge time (information cutoff)
5. Availability policy (applicable information perspective)
6. Provider versions (external source versions)
7. Transformations (applicable conversion definitions)
8. Dependencies (resolved underlying observation references)
9. Fingerprints (reproducible content identities)
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import (
    MissingObservationPolicy,
    ObservationPerspective,
    ObservationStatus,
    RevisionPolicy,
)

__all__ = (
    "SnapshotIntegrityError",
    "SnapshotObservableDefinition",
    "SnapshotObservationEntry",
    "SnapshotRequirementEntry",
    "SnapshotAvailabilityPolicy",
    "SnapshotTransformationEntry",
    "SnapshotDependencyEntry",
    "SnapshotFingerprints",
)


class SnapshotIntegrityError(ValueError):
    """Raised when an observation snapshot fails cryptographic fingerprint or immutability verification."""


def _exact_decimal_opt(value: Decimal | int | str | None, name: str) -> Decimal | None:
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


def _opt_text(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _req_utc(value: datetime | UTCTimestamp, name: str) -> datetime:
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp")


def _opt_utc(value: datetime | UTCTimestamp | None, name: str) -> datetime | None:
    if value is None:
        return None
    return _req_utc(value, name)


def _normalize_currency(code: str | None, name: str = "currency") -> str | None:
    if code is None:
        return None
    txt = _text(code, name).upper()
    if len(txt) != 3 or not txt.isalpha():
        raise ValueError(f"{name} must be a 3-letter ISO currency code (got {code!r})")
    return txt


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


@dataclass(frozen=True, slots=True, kw_only=True)
class SnapshotObservableDefinition:
    """Captured identity and version of an observable definition inside a snapshot."""

    observable_id: str
    version: str
    observable_type: str | None = None
    unit: str | None = None
    currency: str | None = None
    methodology_version: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "observable_id", _text(self.observable_id, "observable_id"))
        object.__setattr__(self, "version", _text(self.version, "version"))
        object.__setattr__(self, "observable_type", _opt_text(self.observable_type, "observable_type"))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        object.__setattr__(self, "methodology_version", _opt_text(self.methodology_version, "methodology_version"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "observable_id": self.observable_id,
            "version": self.version,
            "observable_type": self.observable_type,
            "unit": self.unit,
            "currency": self.currency,
            "methodology_version": self.methodology_version,
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class SnapshotObservationEntry:
    """Captured selected observation value, unit, currency, revision, and knowledge timestamp."""

    observation_id: str
    observable_id: str
    series_key: str
    value: Decimal | None
    unit: str | None = None
    currency: str | None = None
    revision_number: int = 0
    status: ObservationStatus | str = ObservationStatus.FINAL
    knowledge_time: datetime
    provider_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", _text(self.observation_id, "observation_id"))
        object.__setattr__(self, "observable_id", _text(self.observable_id, "observable_id"))
        object.__setattr__(self, "series_key", _text(self.series_key, "series_key"))
        object.__setattr__(self, "value", _exact_decimal_opt(self.value, "value"))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        if isinstance(self.revision_number, bool) or not isinstance(self.revision_number, int) or self.revision_number < 0:
            raise ValueError("revision_number must be a non-negative integer")
        st = self.status if isinstance(self.status, ObservationStatus) else ObservationStatus(str(self.status))
        object.__setattr__(self, "status", st)
        object.__setattr__(self, "knowledge_time", _req_utc(self.knowledge_time, "knowledge_time"))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "observation_id": self.observation_id,
            "observable_id": self.observable_id,
            "series_key": self.series_key,
            "value": str(self.value) if self.value is not None else None,
            "unit": self.unit,
            "currency": self.currency,
            "revision_number": self.revision_number,
            "status": self.status.value,
            "knowledge_time": self.knowledge_time.isoformat(),
            "provider_id": self.provider_id,
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class SnapshotRequirementEntry:
    """Captured observation requirement key and its resolved observation binding."""

    requirement_id: str
    observable_id: str
    observation_key: str
    resolved_observation_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "requirement_id", _text(self.requirement_id, "requirement_id"))
        object.__setattr__(self, "observable_id", _text(self.observable_id, "observable_id"))
        object.__setattr__(self, "observation_key", _text(self.observation_key, "observation_key"))
        object.__setattr__(
            self,
            "resolved_observation_id",
            _opt_text(self.resolved_observation_id, "resolved_observation_id"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "requirement_id": self.requirement_id,
            "observable_id": self.observable_id,
            "observation_key": self.observation_key,
            "resolved_observation_id": self.resolved_observation_id,
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class SnapshotAvailabilityPolicy:
    """Captured information perspective, revision policy, and missing-data policy."""

    perspective: ObservationPerspective | str = ObservationPerspective.CONTRACTUAL
    knowledge_time_source: str = "available_at"
    revision_policy: RevisionPolicy | str = RevisionPolicy.LATEST_AVAILABLE
    missing_data_policy: MissingObservationPolicy | str = MissingObservationPolicy.ERROR

    def __post_init__(self) -> None:
        persp = (
            self.perspective
            if isinstance(self.perspective, ObservationPerspective)
            else ObservationPerspective(str(self.perspective))
        )
        rpol = (
            self.revision_policy
            if isinstance(self.revision_policy, RevisionPolicy)
            else RevisionPolicy(str(self.revision_policy))
        )
        mpol = (
            self.missing_data_policy
            if isinstance(self.missing_data_policy, MissingObservationPolicy)
            else MissingObservationPolicy(str(self.missing_data_policy))
        )
        object.__setattr__(self, "perspective", persp)
        object.__setattr__(self, "knowledge_time_source", _text(self.knowledge_time_source, "knowledge_time_source"))
        object.__setattr__(self, "revision_policy", rpol)
        object.__setattr__(self, "missing_data_policy", mpol)

    def to_dict(self) -> dict[str, str]:
        return {
            "perspective": self.perspective.value,
            "knowledge_time_source": self.knowledge_time_source,
            "revision_policy": self.revision_policy.value,
            "missing_data_policy": self.missing_data_policy.value,
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class SnapshotTransformationEntry:
    """Captured conversion, scaling, or aggregation definition applied in the snapshot."""

    transformation_id: str
    operation_name: str
    version: str
    parameters: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "transformation_id", _text(self.transformation_id, "transformation_id"))
        object.__setattr__(self, "operation_name", _text(self.operation_name, "operation_name"))
        object.__setattr__(self, "version", _text(self.version, "version"))
        object.__setattr__(self, "parameters", _freeze_meta(self.parameters))

    def to_dict(self) -> dict[str, Any]:
        return {
            "transformation_id": self.transformation_id,
            "operation_name": self.operation_name,
            "version": self.version,
            "parameters": dict(self.parameters),
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class SnapshotDependencyEntry:
    """Captured resolved underlying observation dependency edge."""

    dependent_observation_id: str
    dependency_observation_id: str
    dependency_role: str = "input"

    def __post_init__(self) -> None:
        object.__setattr__(self, "dependent_observation_id", _text(self.dependent_observation_id, "dependent_observation_id"))
        object.__setattr__(self, "dependency_observation_id", _text(self.dependency_observation_id, "dependency_observation_id"))
        object.__setattr__(self, "dependency_role", _text(self.dependency_role, "dependency_role"))

    def to_dict(self) -> dict[str, str]:
        return {
            "dependent_observation_id": self.dependent_observation_id,
            "dependency_observation_id": self.dependency_observation_id,
            "dependency_role": self.dependency_role,
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class SnapshotFingerprints:
    """Component-level and root SHA-256 content identities for deterministic reproducibility."""

    definitions_fingerprint: str
    observations_fingerprint: str
    requirements_fingerprint: str
    policy_fingerprint: str
    providers_fingerprint: str
    transformations_fingerprint: str
    dependencies_fingerprint: str
    root_fingerprint: str

    def to_dict(self) -> dict[str, str]:
        return {
            "definitions_fingerprint": self.definitions_fingerprint,
            "observations_fingerprint": self.observations_fingerprint,
            "requirements_fingerprint": self.requirements_fingerprint,
            "policy_fingerprint": self.policy_fingerprint,
            "providers_fingerprint": self.providers_fingerprint,
            "transformations_fingerprint": self.transformations_fingerprint,
            "dependencies_fingerprint": self.dependencies_fingerprint,
            "root_fingerprint": self.root_fingerprint,
        }

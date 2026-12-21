"""Schema migration pipeline and immutable cashflow revision history tracking."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from ...core.calendar.types import UTCTimestamp
from ..specifications.identifiers import _text
from .base import CashFlow
from .enums import CashFlowStatus
from .identifiers import CashFlowId
from .serialisation import CASHFLOW_SCHEMA_VERSION

__all__ = (
    "CURRENT_SCHEMA_VERSION",
    "SchemaMigrationStep",
    "SchemaMigrator",
    "RevisionEntry",
    "RevisionDiff",
    "CashFlowRevisionHistory",
)

CURRENT_SCHEMA_VERSION = CASHFLOW_SCHEMA_VERSION


@dataclass(frozen=True, slots=True, kw_only=True)
class SchemaMigrationStep:
    """Single deterministic migration step transforming a serialised payload from `from_version` to `to_version`."""

    from_version: str
    to_version: str
    migrate: Callable[[dict[str, Any]], dict[str, Any]]
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "from_version", _text(self.from_version, "from_version"))
        object.__setattr__(self, "to_version", _text(self.to_version, "to_version"))
        if self.from_version == self.to_version:
            raise ValueError("SchemaMigrationStep from_version and to_version must differ")


class SchemaMigrator:
    """Chained schema version migrator for persisted cashflow payloads."""

    def __init__(self, *, target_version: str = CURRENT_SCHEMA_VERSION) -> None:
        self._target_version = _text(target_version, "target_version")
        self._steps: dict[str, SchemaMigrationStep] = {}

    @property
    def target_version(self) -> str:
        return self._target_version

    def register(self, step: SchemaMigrationStep) -> None:
        if not isinstance(step, SchemaMigrationStep):
            raise TypeError(f"Expected SchemaMigrationStep, got {type(step).__name__}")
        if step.from_version in self._steps:
            raise ValueError(f"Migration already registered from schema version {step.from_version!r}")
        self._steps[step.from_version] = step

    def migrate(self, payload: Mapping[str, Any], *, target_version: str | None = None) -> dict[str, Any]:
        """Migrate a serialised cashflow payload deterministically to `target_version`."""
        goal = target_version or self._target_version
        current = dict(payload)
        version = str(current.get("schema_version", "0.0.0"))
        visited: set[str] = {version}
        applied: list[str] = []

        while version != goal:
            if version not in self._steps:
                raise ValueError(
                    f"No schema migration path from {version!r} to {goal!r} (applied: {applied})"
                )
            step = self._steps[version]
            current = dict(step.migrate(current))
            current["schema_version"] = step.to_version
            applied.append(f"{step.from_version}->{step.to_version}")
            version = step.to_version
            if version in visited:
                raise ValueError(f"Circular schema migration detected at version {version!r}")
            visited.add(version)

        if applied:
            meta = dict(current.get("metadata", {}))
            attrs = dict(meta.get("attributes", {}))
            attrs["schema_migrations_applied"] = applied
            meta["attributes"] = attrs
            current["metadata"] = meta
        return current


@dataclass(frozen=True, slots=True, kw_only=True)
class RevisionEntry:
    """Single immutable point-in-time revision entry in a cashflow's version history."""

    version: int
    cashflow_id: CashFlowId
    cashflow: CashFlow
    recorded_at: datetime
    reason: str | None = None
    prior_cashflow_id: CashFlowId | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.version, int) or isinstance(self.version, bool) or self.version < 1:
            raise ValueError("RevisionEntry.version must be >= 1")
        if not isinstance(self.cashflow, CashFlow):
            raise TypeError(f"Expected CashFlow, got {type(self.cashflow).__name__}")
        ts = self.recorded_at.value if isinstance(self.recorded_at, UTCTimestamp) else UTCTimestamp(self.recorded_at).value
        object.__setattr__(self, "recorded_at", ts)


@dataclass(frozen=True, slots=True, kw_only=True)
class RevisionDiff:
    """Structured economic delta between two versions of a cashflow."""

    from_version: int
    to_version: int
    amount_changed: bool
    old_amount: str | None
    new_amount: str | None
    payment_date_changed: bool
    status_changed: bool


@dataclass(frozen=True, kw_only=True)
class CashFlowRevisionHistory:
    """Immutable append-only revision history chain for an obligation or cashflow."""

    entries: tuple[RevisionEntry, ...] = ()

    def __post_init__(self) -> None:
        ordered = tuple(sorted(self.entries, key=lambda e: e.version))
        versions = [e.version for e in ordered]
        if len(versions) != len(set(versions)):
            raise ValueError("Duplicate version numbers in CashFlowRevisionHistory")
        object.__setattr__(self, "entries", ordered)

    def add_revision(
        self,
        cashflow: CashFlow,
        *,
        recorded_at: datetime | None = None,
        reason: str | None = None,
    ) -> CashFlowRevisionHistory:
        """Return a new :class:`CashFlowRevisionHistory` appending `cashflow` with monotonic version validation."""
        if self.entries and cashflow.version <= self.entries[-1].version:
            raise ValueError(
                f"New revision version ({cashflow.version}) must exceed latest version ({self.entries[-1].version})"
            )
        prior_id = (
            cashflow.metadata.revision.prior_cashflow_id
            if cashflow.metadata.revision is not None
            else (self.entries[-1].cashflow_id if self.entries else None)
        )
        entry = RevisionEntry(
            version=cashflow.version,
            cashflow_id=cashflow.cashflow_id,
            cashflow=cashflow,
            recorded_at=recorded_at or datetime.now(timezone.utc),
            reason=reason,
            prior_cashflow_id=prior_id,
        )
        return CashFlowRevisionHistory(entries=(*self.entries, entry))

    @property
    def latest(self) -> RevisionEntry | None:
        return self.entries[-1] if self.entries else None

    def version_at(self, version: int) -> RevisionEntry:
        for e in self.entries:
            if e.version == version:
                return e
        raise KeyError(f"Version {version} not found in revision history")

    def is_superseded(self, version: int) -> bool:
        entry = self.version_at(version)
        if entry.cashflow.status is CashFlowStatus.SUPERSEDED:
            return True
        return self.latest is not None and entry.version < self.latest.version

    def diff_versions(self, v1: int, v2: int) -> RevisionDiff:
        e1 = self.version_at(v1)
        e2 = self.version_at(v2)
        a1 = str(e1.cashflow.amount.value) if e1.cashflow.amount.value is not None else None
        a2 = str(e2.cashflow.amount.value) if e2.cashflow.amount.value is not None else None
        return RevisionDiff(
            from_version=v1,
            to_version=v2,
            amount_changed=(a1 != a2 or e1.cashflow.amount.certainty != e2.cashflow.amount.certainty),
            old_amount=a1,
            new_amount=a2,
            payment_date_changed=(e1.cashflow.effective_payment_date != e2.cashflow.effective_payment_date),
            status_changed=(e1.cashflow.status != e2.cashflow.status),
        )

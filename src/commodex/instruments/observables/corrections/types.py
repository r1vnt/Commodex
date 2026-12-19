"""Core immutable types, policies, and exceptions for corrections and revisions (Section 37)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import ObservationStatus

__all__ = (
    "RevisionKind",
    "ContractualRevisionPolicy",
    "RevisionConflictKind",
    "RevisionError",
    "RevisionCycleError",
    "RevisionConflictError",
    "RevisionRecord",
)


class RevisionKind(StrEnum):
    """Nature of an append-only revision entry in an observation's lineage."""

    ORIGINAL = "original"
    CORRECTION = "correction"
    RESTATEMENT = "restatement"
    RECONCILIATION_RUN = "reconciliation_run"
    SUPERSESSION = "supersession"
    WITHDRAWAL = "withdrawal"


class ContractualRevisionPolicy(StrEnum):
    """Supported revision resolution policies (Section 37.1).

    Note: ``REOPEN_SETTLEMENT`` and ``IGNORE_LATE_CORRECTION`` are contractual
    policies. Observables exposes the eligible revised values and signals;
    Lifecycle and Settlement determine actual contractual consequences without
    automatic retrospective modification of settled contracts.
    """

    FIRST_PUBLISHED = "first_published"
    LATEST_AVAILABLE = "latest_available"
    FINAL_ONLY = "final_only"
    PINNED_REVISION = "pinned_revision"
    CONTRACTUAL_CUTOFF = "contractual_cutoff"
    REOPEN_SETTLEMENT = "reopen_settlement"
    IGNORE_LATE_CORRECTION = "ignore_late_correction"


class RevisionConflictKind(StrEnum):
    """Classification of structural or ingestion conflicts in a revision chain."""

    DUPLICATE_ID_MISMATCH = "duplicate_id_mismatch"
    DUPLICATE_REVISION_NUMBER = "duplicate_revision_number"
    FORKED_SUPERSESSION = "forked_supersession"
    CYCLE_DETECTED = "cycle_detected"
    UNKNOWN_PREDECESSOR = "unknown_predecessor"
    SERIES_MISMATCH = "series_mismatch"
    NON_MONOTONIC_PUBLICATION_TIME = "non_monotonic_publication_time"


class RevisionError(ValueError):
    """Base error for invalid revision operations."""


class RevisionCycleError(RevisionError):
    """Raised when a supersession graph contains a cycle."""


class RevisionConflictError(RevisionError):
    """Raised when an ingested revision conflicts with existing append-only history."""

    def __init__(self, message: str, *, conflict_kind: RevisionConflictKind) -> None:
        super().__init__(message)
        self.conflict_kind = conflict_kind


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


def _stable_fingerprint(payload: Mapping[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True, kw_only=True)
class RevisionRecord:
    """Immutable append-only revision entry for a single observation slot.

    Maintains independent ``observed_at`` and ``published_at`` / ``available_at``
    timestamps, explicit ``supersedes_observation_id`` lineage, optional
    ``settlement_run`` labels (e.g. Elexon BSC II/SF/R1/R2/R3/RF/DF), and a
    deterministic ``content_fingerprint`` for idempotent ingestion and conflict detection.
    """

    observation_id: str
    observable_reference: str
    series_key: str
    revision_number: int = 0
    revision_kind: RevisionKind | str = RevisionKind.ORIGINAL
    value: Decimal | None = None
    unit: str | None = None
    currency: str | None = None
    status: ObservationStatus | str = ObservationStatus.FINAL
    observed_at: datetime | None = None
    published_at: datetime
    available_at: datetime | None = None
    supersedes_observation_id: str | None = None
    settlement_run: str | None = None
    reason: str | None = None
    source_reference: str | None = None
    idempotency_key: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    content_fingerprint: str = ""

    def __post_init__(self) -> None:
        obs_id = _text(self.observation_id, "observation_id")
        obs_ref = _text(self.observable_reference, "observable_reference")
        s_key = _text(self.series_key, "series_key")
        if isinstance(self.revision_number, bool) or not isinstance(self.revision_number, int) or self.revision_number < 0:
            raise ValueError("revision_number must be a non-negative integer")
        kind = (
            self.revision_kind
            if isinstance(self.revision_kind, RevisionKind)
            else RevisionKind(str(self.revision_kind))
        )
        val = _exact_decimal_opt(self.value, "value")
        unit = _opt_text(self.unit, "unit")
        ccy = _normalize_currency(self.currency, "currency")
        status = (
            self.status
            if isinstance(self.status, ObservationStatus)
            else ObservationStatus(str(self.status))
        )
        obs_ts = _opt_utc(self.observed_at, "observed_at")
        pub_ts = _req_utc(self.published_at, "published_at")
        avail_ts = _opt_utc(self.available_at, "available_at")
        sup_id = _opt_text(self.supersedes_observation_id, "supersedes_observation_id")
        run = _opt_text(self.settlement_run, "settlement_run")
        reason = _opt_text(self.reason, "reason")
        src = _opt_text(self.source_reference, "source_reference")
        idem = _opt_text(self.idempotency_key, "idempotency_key")
        meta = _freeze_meta(self.metadata)

        if kind is RevisionKind.WITHDRAWAL:
            if status is not ObservationStatus.WITHDRAWN:
                raise ValueError("WITHDRAWAL revision must have status=ObservationStatus.WITHDRAWN")
        elif val is None:
            raise ValueError(f"Non-withdrawal revision ({kind.value}) must carry a finite Decimal value")

        if sup_id is not None and sup_id == obs_id:
            raise RevisionCycleError(f"Observation {obs_id!r} cannot supersede itself")

        object.__setattr__(self, "observation_id", obs_id)
        object.__setattr__(self, "observable_reference", obs_ref)
        object.__setattr__(self, "series_key", s_key)
        object.__setattr__(self, "revision_kind", kind)
        object.__setattr__(self, "value", val)
        object.__setattr__(self, "unit", unit)
        object.__setattr__(self, "currency", ccy)
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "observed_at", obs_ts)
        object.__setattr__(self, "published_at", pub_ts)
        object.__setattr__(self, "available_at", avail_ts)
        object.__setattr__(self, "supersedes_observation_id", sup_id)
        object.__setattr__(self, "settlement_run", run)
        object.__setattr__(self, "reason", reason)
        object.__setattr__(self, "source_reference", src)
        object.__setattr__(self, "idempotency_key", idem)
        object.__setattr__(self, "metadata", meta)

        fp = _stable_fingerprint(
            {
                "observation_id": obs_id,
                "observable_reference": obs_ref,
                "series_key": s_key,
                "revision_number": self.revision_number,
                "revision_kind": kind.value,
                "value": str(val) if val is not None else None,
                "unit": unit,
                "currency": ccy,
                "status": status.value,
                "observed_at": obs_ts.isoformat() if obs_ts is not None else None,
                "published_at": pub_ts.isoformat(),
                "available_at": avail_ts.isoformat() if avail_ts is not None else None,
                "supersedes_observation_id": sup_id,
                "settlement_run": run,
                "reason": reason,
                "source_reference": src,
            }
        )
        object.__setattr__(self, "content_fingerprint", fp)

    @property
    def knowledge_time(self) -> datetime:
        """Point-in-time knowledge timestamp (``available_at`` if explicitly set, else ``published_at``)."""
        return self.available_at if self.available_at is not None else self.published_at

    @property
    def is_withdrawal(self) -> bool:
        return self.revision_kind is RevisionKind.WITHDRAWAL or self.status is ObservationStatus.WITHDRAWN

    @property
    def is_final_class(self) -> bool:
        return self.status in (ObservationStatus.FINAL, ObservationStatus.CORRECTED) and not self.is_withdrawal

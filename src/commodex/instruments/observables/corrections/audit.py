"""Append-only revision audit trail and historical reproducibility helpers (Section 37.3)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from ..enums import ObservationStatus
from .revision_chain import RevisionChain
from .supersession import SupersessionLink, get_supersession_links
from .types import RevisionKind, _stable_fingerprint

__all__ = (
    "RevisionAuditEntry",
    "RevisionAuditTrail",
    "build_revision_audit_trail",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RevisionAuditEntry:
    """Single immutable audit line preserving original/revised values and independent timestamps."""

    revision_number: int
    observation_id: str
    revision_kind: RevisionKind
    status: ObservationStatus
    value: Decimal | None
    unit: str | None
    currency: str | None
    observed_at: datetime | None
    published_at: datetime
    available_at: datetime | None
    supersedes_observation_id: str | None
    settlement_run: str | None
    reason: str | None
    content_fingerprint: str


@dataclass(frozen=True, slots=True, kw_only=True)
class RevisionAuditTrail:
    """Complete append-only audit trail for an observation slot."""

    observable_reference: str
    series_key: str
    entries: tuple[RevisionAuditEntry, ...]
    supersession_links: tuple[SupersessionLink, ...]
    original_observation_id: str | None
    latest_observation_id: str | None
    trail_fingerprint: str


def build_revision_audit_trail(chain: RevisionChain) -> RevisionAuditTrail:
    """Build a deterministic, fingerprinted :class:`RevisionAuditTrail` from ``chain``."""
    if not isinstance(chain, RevisionChain):
        raise TypeError("chain must be a RevisionChain")

    entries = tuple(
        RevisionAuditEntry(
            revision_number=r.revision_number,
            observation_id=r.observation_id,
            revision_kind=r.revision_kind,
            status=r.status,
            value=r.value,
            unit=r.unit,
            currency=r.currency,
            observed_at=r.observed_at,
            published_at=r.published_at,
            available_at=r.available_at,
            supersedes_observation_id=r.supersedes_observation_id,
            settlement_run=r.settlement_run,
            reason=r.reason,
            content_fingerprint=r.content_fingerprint,
        )
        for r in chain.records
    )
    links = get_supersession_links(chain.records)
    orig = chain.original
    latest = chain.latest_including_withdrawn
    fp = _stable_fingerprint(
        {
            "observable_reference": chain.observable_reference,
            "series_key": chain.series_key,
            "chain_fingerprint": chain.fingerprint,
            "entry_count": len(entries),
        }
    )
    return RevisionAuditTrail(
        observable_reference=chain.observable_reference,
        series_key=chain.series_key,
        entries=entries,
        supersession_links=links,
        original_observation_id=orig.observation_id if orig is not None else None,
        latest_observation_id=latest.observation_id if latest is not None else None,
        trail_fingerprint=fp,
    )

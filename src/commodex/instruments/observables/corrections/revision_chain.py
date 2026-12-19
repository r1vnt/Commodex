"""Immutable append-only revision chain container and retrieval (Section 37.2 & 37.3)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from .revision import (
    detect_revision_cycles,
    get_latest_observation,
    get_original_observation,
    record_revision,
)
from .types import (
    RevisionCycleError,
    RevisionRecord,
    _req_utc,
    _stable_fingerprint,
)

__all__ = (
    "RevisionChain",
    "get_revision_chain",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RevisionChain:
    """Append-only, chronologically ordered, fingerprinted revision chain for one observation slot."""

    observable_reference: str
    series_key: str
    records: tuple[RevisionRecord, ...]
    fingerprint: str = ""

    def __post_init__(self) -> None:
        obs_ref = _text(self.observable_reference, "observable_reference")
        s_key = _text(self.series_key, "series_key")
        ordered = tuple(sorted(self.records, key=lambda r: (r.revision_number, r.published_at, r.observation_id)))
        for r in ordered:
            if not isinstance(r, RevisionRecord):
                raise TypeError("All records must be RevisionRecord instances")
            if r.observable_reference != obs_ref or r.series_key != s_key:
                raise ValueError(
                    f"Record {r.observation_id!r} belongs to ({r.observable_reference!r}, {r.series_key!r}), "
                    f"expected ({obs_ref!r}, {s_key!r})"
                )
        cycle = detect_revision_cycles(ordered)
        if cycle:
            raise RevisionCycleError(f"Supersession cycle detected: {' -> '.join(cycle)}")

        object.__setattr__(self, "observable_reference", obs_ref)
        object.__setattr__(self, "series_key", s_key)
        object.__setattr__(self, "records", ordered)

        fp = _stable_fingerprint(
            {
                "observable_reference": obs_ref,
                "series_key": s_key,
                "records": [r.content_fingerprint for r in ordered],
            }
        )
        object.__setattr__(self, "fingerprint", fp)

    def append(
        self,
        new_record: RevisionRecord,
        *,
        allow_idempotent_duplicate: bool = True,
        require_known_predecessor: bool = True,
    ) -> RevisionChain:
        """Append ``new_record`` immutably (idempotent, conflict-checked, cycle-checked)."""
        res = record_revision(
            self.records,
            new_record,
            allow_idempotent_duplicate=allow_idempotent_duplicate,
            require_known_predecessor=require_known_predecessor,
        )
        return RevisionChain(
            observable_reference=self.observable_reference,
            series_key=self.series_key,
            records=res.records,
        )

    def as_of(self, as_of: datetime | UTCTimestamp) -> RevisionChain:
        """Return a historical point-in-time slice of this chain as known at ``as_of``."""
        cutoff = _req_utc(as_of, "as_of")
        sliced = tuple(r for r in self.records if r.knowledge_time <= cutoff)
        return RevisionChain(
            observable_reference=self.observable_reference,
            series_key=self.series_key,
            records=sliced,
        )

    @property
    def original(self) -> RevisionRecord | None:
        return get_original_observation(self.records)

    @property
    def latest(self) -> RevisionRecord | None:
        return get_latest_observation(self.records, include_withdrawn=False)

    @property
    def latest_including_withdrawn(self) -> RevisionRecord | None:
        return get_latest_observation(self.records, include_withdrawn=True)

    def get_by_id(self, observation_id: str) -> RevisionRecord | None:
        for r in self.records:
            if r.observation_id == observation_id:
                return r
        return None

    def get_by_revision_number(self, revision_number: int) -> RevisionRecord | None:
        for r in self.records:
            if r.revision_number == revision_number:
                return r
        return None

    def get_by_settlement_run(self, settlement_run: str) -> RevisionRecord | None:
        matches = [r for r in self.records if r.settlement_run == settlement_run]
        if not matches:
            return None
        return max(matches, key=lambda r: (r.revision_number, r.published_at))


def get_revision_chain(
    records: Sequence[RevisionRecord],
    *,
    observable_reference: str | None = None,
    series_key: str | None = None,
    as_of: datetime | UTCTimestamp | None = None,
) -> RevisionChain:
    """Assemble a validated :class:`RevisionChain` from ``records`` (Section 37.2)."""
    seq = tuple(records)
    if observable_reference is not None:
        seq = tuple(r for r in seq if r.observable_reference == observable_reference)
    if series_key is not None:
        seq = tuple(r for r in seq if r.series_key == series_key)
    if not seq:
        if observable_reference is None or series_key is None:
            raise ValueError("Cannot determine observable_reference and series_key from an empty record sequence")
        return RevisionChain(
            observable_reference=observable_reference,
            series_key=series_key,
            records=(),
        )

    obs_ref = observable_reference or seq[0].observable_reference
    s_key = series_key or seq[0].series_key
    chain = RevisionChain(observable_reference=obs_ref, series_key=s_key, records=seq)
    return chain.as_of(as_of) if as_of is not None else chain

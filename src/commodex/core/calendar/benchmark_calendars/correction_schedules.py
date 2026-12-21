"""Publication correction identities and timing; this module never stores prices.

A correction is a base ReferenceRecord in category ``assessment_publication``
with assessment_date applicability and explicit supersession. Payloads contain
publication_id, assessment_date, original_publication_at, publication_at,
effective_at, revision_number, window_start and correction_deadline. The record's
published_at is the actual revision publication time, not its effective time.
All point-in-time selection delegates to ReferenceLedger.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date

from ..exceptions import HistoricalDataUnavailableError
from ..reference import ReferenceLedger, _instant

# Precomputed frozensets allow zero-allocation subset checks directly against dict.keys().
_ALLOWED_FIELDS = frozenset(
    {
        "publication_id",
        "assessment_date",
        "original_publication_at",
        "publication_at",
        "effective_at",
        "revision_number",
        "window_start",
        "correction_deadline",
        "reason",
    }
)
_REQUIRED_FIELDS = _ALLOWED_FIELDS - {"reason"}


def validate_publication_record(record):
    """Validate structural, temporal, and supersession invariants on a publication record."""
    if (record.category != "assessment_publication" or record.version_basis != "assessment_date" or record.role != "base"):
        raise ValueError("Correction identities require base assessment_publication records with assessment_date applicability.")

    data = record.payload
    keys = data.keys()
    # Ensures all required fields are present and no unsupported fields (e.g., prices) exist.
    if not (_REQUIRED_FIELDS <= keys <= _ALLOWED_FIELDS):
        raise ValueError("Publication payload has missing or unsupported fields; prices are excluded.")

    pub_id = data["publication_id"]
    if type(pub_id) is not str or not pub_id.strip():
        raise ValueError("Publication identity must be nonempty.")

    day = date.fromisoformat(data["assessment_date"])
    if record.targets.get("assessment_date") != day.isoformat():
        raise ValueError("Publication revisions require the exact assessment_date target.")
    if (not record.valid_from <= day or (record.valid_to is not None and day >= record.valid_to)):
        raise ValueError("Assessment date lies outside record applicability.")

    revision = data["revision_number"]
    if type(revision) is not int or revision < 0:
        raise ValueError("Revision number must be a nonnegative integer.")

    # Parse timestamps into locals directly to avoid allocating a temporary dict.
    # effective_at is parsed here to preserve its timestamp validation.
    original_pub_at = _instant(data["original_publication_at"])
    pub_at = _instant(data["publication_at"])
    _instant(data["effective_at"])
    window_start = _instant(data["window_start"])
    correction_deadline = _instant(data["correction_deadline"])

    if record.published_at != pub_at:
        raise ValueError("Ledger publication must equal actual revision publication time.")
    if original_pub_at > pub_at or window_start > correction_deadline:
        raise ValueError("Invalid publication or correction-window ordering.")
    if revision == 0 and (record.supersedes or original_pub_at != pub_at):
        raise ValueError("Original publication cannot supersede a revision.")
    if revision > 0 and len(record.supersedes) != 1:
        raise ValueError("A correction must identify exactly one superseded record.")
    return record


@dataclass(frozen=True, slots=True)
class CorrectionSchedule:
    ledger: ReferenceLedger
    entity_id: str

    # Pre-indexed records grouped by assessment_date ISO string and pre-sorted by
    # (revision_number, record_id) so history/original queries run in O(revisions_for_date).
    _by_assessment_date: dict[str, tuple] = field(init=False, repr=False, compare=False, hash=False)

    def __post_init__(self):
        if not isinstance(self.ledger, ReferenceLedger):
            raise TypeError("Expected ReferenceLedger.")

        entity_id = self.entity_id
        rows = tuple(r for r in self.ledger.records if r.entity_id == entity_id)
        if not rows:
            raise ValueError("Publication identity is not registered.")

        by_id = {r.record_id: r for r in rows}
        seen_pub_ids: set[str] = set()
        grouped: dict[str, list] = {}

        # Validate records, verify supersession chains, check publication_id uniqueness,
        # and build the per-date index in a single pass.
        for record in rows:
            validate_publication_record(record)
            payload = record.payload
            pub_id = payload["publication_id"]
            if pub_id in seen_pub_ids:
                raise ValueError("Publication revision IDs must be unique.")
            seen_pub_ids.add(pub_id)

            if record.supersedes:
                old_payload = by_id[record.supersedes[0]].payload
                if (
                    old_payload["revision_number"] + 1 != payload["revision_number"]
                    or old_payload["assessment_date"] != payload["assessment_date"]
                    or old_payload["original_publication_at"]
                    != payload["original_publication_at"]
                ):
                    raise ValueError("Corrections must continue the same assessment revision sequence.")

            date_iso = payload["assessment_date"]
            bucket = grouped.get(date_iso)
            if bucket is None:
                grouped[date_iso] = [record]
            else:
                bucket.append(record)

        # Pre-sort each date's revisions once so read paths never re-sort.
        indexed = {
            date_iso: tuple(
                sorted(
                    bucket,
                    key=lambda r: (r.payload["revision_number"], r.record_id),
                )
            )
            for date_iso, bucket in grouped.items()
        }
        object.__setattr__(self, "_by_assessment_date", indexed)

    def append(self, *records):
        return CorrectionSchedule(self.ledger.append(*records), self.entity_id)

    def get_publication_as_of(self, assessment_date, *, as_of, **query):
        return self.ledger.lookup(
            self.entity_id,
            applicability={"assessment_date": assessment_date},
            targets={
                "assessment_date": assessment_date.isoformat(),
                **query.pop("targets", {}),
            },
            as_of=as_of,
            **query,
        )

    def get_latest_publication(self, assessment_date, *, as_of, **query):
        """Latest available publication at an explicit information cut-off."""
        return self.get_publication_as_of(assessment_date, as_of=as_of, **query)

    def _filter_available_records(self, candidates, assessment_date, as_of, query):
        """Check point-in-time availability for each candidate without supersession suppression."""
        if not candidates:
            return ()

        # Hoist loop-invariant query dicts outside the per-record availability loop.
        date_iso = assessment_date.isoformat()
        applicability = {"assessment_date": assessment_date}
        targets = {"assessment_date": date_iso, **query.get("targets", {})}
        extra_query = {k: v for k, v in query.items() if k != "targets"}

        result = []
        append = result.append
        entity_id = self.entity_id

        # Each singleton is checked by the shared availability engine. Dropping
        # supersession here exposes history without suppressing prior versions.
        for record in candidates:
            single = ReferenceLedger((replace(record, supersedes=()),))
            try:
                single.lookup(
                    entity_id,
                    applicability=applicability,
                    as_of=as_of,
                    targets=targets,
                    **extra_query,
                )
            except HistoricalDataUnavailableError:
                continue
            append(record)
        return tuple(result)

    def get_revision_history(self, assessment_date, *, as_of, **query):
        # Candidates are already filtered to assessment_date and pre-sorted by revision_number.
        candidates = self._by_assessment_date.get(assessment_date.isoformat(), ())
        return self._filter_available_records(candidates, assessment_date, as_of, query)

    def get_original_publication(self, assessment_date, *, as_of, **query):
        # Filter to revision 0 before running singleton ReferenceLedger lookups.
        candidates = tuple(
            r
            for r in self._by_assessment_date.get(assessment_date.isoformat(), ())
            if r.payload["revision_number"] == 0
        )
        rows = self._filter_available_records(candidates, assessment_date, as_of, query)
        if len(rows) != 1:
            raise HistoricalDataUnavailableError(
                "A unique original publication is unavailable."
            )
        return rows[0]

    def get_correction_deadline(self, assessment_date, *, as_of, **query):
        result = self.get_publication_as_of(assessment_date, as_of=as_of, **query)
        return _instant(result.value["correction_deadline"])

    def is_correction_window_open(self, assessment_date, *, at, as_of, **query):
        result = self.get_publication_as_of(assessment_date, as_of=as_of, **query)
        return (
            _instant(result.value["window_start"])
            <= _instant(at)
            < _instant(result.value["correction_deadline"])
        )


__all__ = ("CorrectionSchedule", "validate_publication_record")
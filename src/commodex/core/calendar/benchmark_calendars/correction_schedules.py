"""Publication correction identities and timing; this module never stores prices.

A correction is a base ReferenceRecord in category ``assessment_publication``
with assessment_date applicability and explicit supersession. Payloads contain
publication_id, assessment_date, original_publication_at, publication_at,
effective_at, revision_number, window_start and correction_deadline. The record's
published_at is the actual revision publication time, not its effective time.
All point-in-time selection delegates to ReferenceLedger.
"""

from dataclasses import dataclass, replace
from datetime import date

from ..exceptions import HistoricalDataUnavailableError
from ..reference import ReferenceLedger, _instant

_FIELDS = {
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


def validate_publication_record(record):
    if (
        record.category != "assessment_publication"
        or record.version_basis != "assessment_date"
        or record.role != "base"
    ):
        raise ValueError(
            "Correction identities require base assessment_publication records with assessment_date applicability."
        )
    data = record.payload
    if set(data) - _FIELDS or not (_FIELDS - {"reason"}) <= data.keys():
        raise ValueError(
            "Publication payload has missing or unsupported fields; prices are excluded."
        )
    if type(data["publication_id"]) is not str or not data["publication_id"].strip():
        raise ValueError("Publication identity must be nonempty.")
    day = date.fromisoformat(data["assessment_date"])
    if record.targets.get("assessment_date") != day.isoformat():
        raise ValueError(
            "Publication revisions require the exact assessment_date target."
        )
    if (
        not record.valid_from <= day
        or record.valid_to is not None
        and day >= record.valid_to
    ):
        raise ValueError("Assessment date lies outside record applicability.")
    revision = data["revision_number"]
    if type(revision) is not int or revision < 0:
        raise ValueError("Revision number must be a nonnegative integer.")
    stamps = {
        key: _instant(data[key])
        for key in (
            "original_publication_at",
            "publication_at",
            "effective_at",
            "window_start",
            "correction_deadline",
        )
    }
    if record.published_at != stamps["publication_at"]:
        raise ValueError(
            "Ledger publication must equal actual revision publication time."
        )
    if (
        stamps["original_publication_at"] > stamps["publication_at"]
        or stamps["window_start"] > stamps["correction_deadline"]
    ):
        raise ValueError("Invalid publication or correction-window ordering.")
    if revision == 0 and (
        record.supersedes
        or stamps["original_publication_at"] != stamps["publication_at"]
    ):
        raise ValueError("Original publication cannot supersede a revision.")
    if revision > 0 and len(record.supersedes) != 1:
        raise ValueError("A correction must identify exactly one superseded record.")
    return record


@dataclass(frozen=True, slots=True)
class CorrectionSchedule:
    ledger: ReferenceLedger
    entity_id: str

    def __post_init__(self):
        if not isinstance(self.ledger, ReferenceLedger):
            raise TypeError("Expected ReferenceLedger.")
        rows = tuple(r for r in self.ledger.records if r.entity_id == self.entity_id)
        if not rows:
            raise ValueError("Publication identity is not registered.")
        by_id = {r.record_id: r for r in rows}
        for record in rows:
            validate_publication_record(record)
            if record.supersedes:
                old = by_id[record.supersedes[0]]
                if (
                    old.payload["revision_number"] + 1
                    != record.payload["revision_number"]
                    or old.payload["assessment_date"]
                    != record.payload["assessment_date"]
                    or old.payload["original_publication_at"]
                    != record.payload["original_publication_at"]
                ):
                    raise ValueError(
                        "Corrections must continue the same assessment revision sequence."
                    )
        identities = [r.payload["publication_id"] for r in rows]
        if len(set(identities)) != len(identities):
            raise ValueError("Publication revision IDs must be unique.")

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

    def get_revision_history(self, assessment_date, *, as_of, **query):
        result = []
        # Each singleton is checked by the shared availability engine. Dropping
        # supersession here exposes history without suppressing prior versions.
        for record in self.ledger.list_amendments(self.entity_id):
            if record.payload["assessment_date"] != assessment_date.isoformat():
                continue
            single = ReferenceLedger((replace(record, supersedes=()),))
            try:
                single.lookup(
                    self.entity_id,
                    applicability={"assessment_date": assessment_date},
                    as_of=as_of,
                    targets={
                        "assessment_date": assessment_date.isoformat(),
                        **query.get("targets", {}),
                    },
                    **{k: v for k, v in query.items() if k != "targets"},
                )
            except HistoricalDataUnavailableError:
                continue
            result.append(record)
        return tuple(
            sorted(result, key=lambda r: (r.payload["revision_number"], r.record_id))
        )

    def get_original_publication(self, assessment_date, *, as_of, **query):
        rows = tuple(
            r
            for r in self.get_revision_history(assessment_date, as_of=as_of, **query)
            if r.payload["revision_number"] == 0
        )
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

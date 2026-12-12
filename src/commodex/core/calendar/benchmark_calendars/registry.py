"""Immutable benchmark discovery using the shared append-only reference ledger.

Assessment, publication and correction definitions have independent identities.
Registration returns a new registry, so concurrent readers keep stable snapshots.
Aliases are effective-dated reference records, never mutable string rewrites.
"""

from dataclasses import dataclass, field
from datetime import time

from ..reference import ReferenceLedger, ReferenceRecord
from ..timezones import get_timezone

KINDS = ("benchmark", "assessment", "publication", "correction", "benchmark_alias")
_FIELDS = {
    "benchmark": {
        "provider_id",
        "assessment_timezone",
        "assessment_calendar_id",
        "assessment_window",
        "publication_schedule_id",
        "correction_schedule_id",
    },
    "assessment": {
        "calendar_id",
        "timezone",
        "weekdays",
        "holidays",
        "window_start",
        "window_end",
    },
    "publication": {"timezone", "local_time", "lag_days", "calendar_id"},
    "correction": {"timezone", "window_start", "deadline", "calendar_id"},
    "benchmark_alias": {"benchmark_id"},
}


def validate_benchmark_record(record):
    if not isinstance(record, ReferenceRecord) or record.category not in KINDS:
        raise TypeError(
            "Expected a benchmark, assessment, publication, correction or benchmark_alias reference record."
        )
    if record.version_basis != "assessment_date":
        raise ValueError("Benchmark specifications use assessment_date applicability.")
    data = record.payload
    if not data or set(data) - _FIELDS[record.category]:
        raise ValueError("Unknown or empty benchmark specification fields.")
    if record.role == "base" and record.category == "benchmark":
        required = _FIELDS["benchmark"] - {"assessment_window"}
        if not required <= data.keys():
            raise ValueError(
                "Benchmark definition needs separate assessment, publication and correction identities."
            )
    if record.category == "benchmark_alias" and set(data) != {"benchmark_id"}:
        raise ValueError("An alias requires exactly one canonical benchmark_id.")
    for key, value in data.items():
        if key in ("timezone", "assessment_timezone"):
            get_timezone(value)
        elif key in ("local_time", "window_start", "window_end", "deadline"):
            if time.fromisoformat(value).tzinfo is not None:
                raise ValueError("Benchmark local clocks must be timezone-naive.")
        elif key == "lag_days":
            if type(value) is not int or value < 0:
                raise ValueError("Publication lag must be nonnegative integral days.")
        elif key == "weekdays":
            if not value or any(
                type(day) is not int or not 0 <= day <= 6 for day in value
            ):
                raise ValueError(
                    "Assessment weekdays must be explicit integers in 0..6."
                )
        elif key == "holidays":
            from datetime import date

            for day in value:
                date.fromisoformat(day)
        elif key == "assessment_window":
            if not isinstance(value, (tuple, list)) or len(value) != 2:
                raise ValueError("Assessment window needs two local clocks.")
            for clock in value:
                if time.fromisoformat(clock).tzinfo is not None:
                    raise ValueError("Assessment window clocks must be timezone-naive.")
        elif type(value) is not str or not value.strip():
            raise ValueError("Benchmark identifiers must be nonempty strings.")
    return record


@dataclass(frozen=True, slots=True)
class BenchmarkRegistry:
    ledger: ReferenceLedger = field(default_factory=ReferenceLedger)

    def __post_init__(self):
        if not isinstance(self.ledger, ReferenceLedger):
            raise TypeError("Expected ReferenceLedger.")
        for record in self.ledger.records:
            validate_benchmark_record(record)

    def register(self, *records):
        for record in records:
            validate_benchmark_record(record)
        return BenchmarkRegistry(self.ledger.append(*records))

    def unregister(self, withdrawal):
        """Append an explicit dated withdrawal; preserve all historical snapshots.

        Supply a withdrawn benchmark ReferenceRecord with a supersession link,
        publication metadata and the original specification payload. Removal is
        never an in-place deletion of historical evidence.
        """
        if (
            not isinstance(withdrawal, ReferenceRecord)
            or withdrawal.category != "benchmark"
            or withdrawal.confirmation_status != "withdrawn"
            or not withdrawal.supersedes
        ):
            raise ValueError(
                "Unregister requires an explicit superseding benchmark withdrawal."
            )
        return self.register(withdrawal)

    def list_benchmarks(self):
        return self.ledger.list_entities(category="benchmark")

    def list_providers(self):
        return tuple(
            sorted(
                {
                    r.payload["provider_id"]
                    for r in self.ledger.records
                    if r.category == "benchmark" and "provider_id" in r.payload
                }
            )
        )

    def resolve_alias(self, identifier, *, on_date, as_of, **query):
        # Only canonical targets are allowed: alias cycles and chains cannot hide
        # a second temporal resolution with different information cut-offs.
        if identifier in self.list_benchmarks():
            return identifier
        resolution = self._lookup(
            identifier, "benchmark_alias", on_date, as_of, **query
        )
        canonical = resolution.value["benchmark_id"]
        if canonical not in self.list_benchmarks():
            raise ValueError("Alias target is not a registered canonical benchmark.")
        return canonical

    def _lookup(self, identifier, category, on_date, as_of, **query):
        resolution = self.ledger.lookup(
            identifier, applicability={"assessment_date": on_date}, as_of=as_of, **query
        )
        if any(record.category != category for record in resolution.records):
            raise ValueError(
                "Requested benchmark capability has a different record category."
            )
        return resolution

    def get(self, identifier, *, on_date, as_of, **query):
        canonical = self.resolve_alias(
            identifier, on_date=on_date, as_of=as_of, **query
        )
        return self._lookup(canonical, "benchmark", on_date, as_of, **query)

    def get_effective_version(self, identifier, **query):
        return self.get(identifier, **query)

    def contains(self, identifier, **query):
        from ..exceptions import HistoricalDataUnavailableError

        try:
            self.get(identifier, **query)
        except HistoricalDataUnavailableError:
            return False
        return True

    def _component(self, identifier, kind, *, on_date, as_of, **query):
        spec = self.get(identifier, on_date=on_date, as_of=as_of, **query)
        field = {
            "assessment": "assessment_calendar_id",
            "publication": "publication_schedule_id",
            "correction": "correction_schedule_id",
        }[kind]
        return self._lookup(spec.value[field], kind, on_date, as_of, **query)

    def get_assessment_calendar(self, identifier, **query):
        return self._component(identifier, "assessment", **query)

    def get_publication_calendar(self, identifier, **query):
        return self._component(identifier, "publication", **query)

    def get_correction_schedule(self, identifier, **query):
        return self._component(identifier, "correction", **query)


__all__ = ("BenchmarkRegistry", "validate_benchmark_record")

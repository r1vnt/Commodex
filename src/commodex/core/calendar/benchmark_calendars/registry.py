"""Immutable benchmark discovery using the shared append-only reference ledger.

Assessment, publication and correction definitions have independent identities.
Registration returns a new registry, so concurrent readers keep stable snapshots.
Aliases are effective-dated reference records, never mutable string rewrites.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, time

from ..exceptions import HistoricalDataUnavailableError
from ..reference import ReferenceLedger, ReferenceRecord
from ..timezones import get_timezone

KINDS = ("benchmark", "assessment", "publication", "correction", "benchmark_alias")
_KINDS_SET = frozenset(KINDS)

# Precomputed frozensets allow zero-allocation subset checks directly against dict.keys().
_FIELDS = {
    "benchmark": frozenset(
        {
            "provider_id",
            "assessment_timezone",
            "assessment_calendar_id",
            "assessment_window",
            "publication_schedule_id",
            "correction_schedule_id",
        }
    ),
    "assessment": frozenset(
        {
            "calendar_id",
            "timezone",
            "weekdays",
            "holidays",
            "window_start",
            "window_end",
        }
    ),
    "publication": frozenset({"timezone", "local_time", "lag_days", "calendar_id"}),
    "correction": frozenset({"timezone", "window_start", "deadline", "calendar_id"}),
    "benchmark_alias": frozenset({"benchmark_id"}),
}
_BENCHMARK_REQUIRED = _FIELDS["benchmark"] - {"assessment_window"}
_ALIAS_REQUIRED = _FIELDS["benchmark_alias"]

_TZ_KEYS = frozenset({"timezone", "assessment_timezone"})
_CLOCK_KEYS = frozenset({"local_time", "window_start", "window_end", "deadline"})

_COMPONENT_FIELDS = {
    "assessment": "assessment_calendar_id",
    "publication": "publication_schedule_id",
    "correction": "correction_schedule_id",
}

_TIME_FROMISOFORMAT = time.fromisoformat
_DATE_FROMISOFORMAT = date.fromisoformat


def validate_benchmark_record(record):
    """Validate structural and temporal invariants for a benchmark reference record."""
    if not isinstance(record, ReferenceRecord) or record.category not in _KINDS_SET:
        raise TypeError("Expected a benchmark, assessment, publication, correction or benchmark_alias reference record.")
    if record.version_basis != "assessment_date":
        raise ValueError("Benchmark specifications use assessment_date applicability.")

    data = record.payload
    category = record.category
    keys = data.keys()
    # Direct dict_keys subset check avoids allocating a temporary set(data).
    if not data or not (keys <= _FIELDS[category]):
        raise ValueError("Unknown or empty benchmark specification fields.")

    if record.role == "base" and category == "benchmark":
        if not (_BENCHMARK_REQUIRED <= keys):
            raise ValueError("Benchmark definition needs separate assessment, publication and correction identities.")
    if category == "benchmark_alias" and keys != _ALIAS_REQUIRED:
        raise ValueError("An alias requires exactly one canonical benchmark_id.")

    for key, value in data.items():
        if key in _TZ_KEYS:
            get_timezone(value)
        elif key in _CLOCK_KEYS:
            if _TIME_FROMISOFORMAT(value).tzinfo is not None:
                raise ValueError("Benchmark local clocks must be timezone-naive.")
        elif key == "lag_days":
            if type(value) is not int or value < 0:
                raise ValueError("Publication lag must be nonnegative integral days.")
        elif key == "weekdays":
            if not value or any(type(day) is not int or not 0 <= day <= 6 for day in value):
                raise ValueError("Assessment weekdays must be explicit integers in 0..6.")
        elif key == "holidays":
            for day in value:
                _DATE_FROMISOFORMAT(day)
        elif key == "assessment_window":
            if not isinstance(value, (tuple, list)) or len(value) != 2:
                raise ValueError("Assessment window needs two local clocks.")
            for clock in value:
                if _TIME_FROMISOFORMAT(clock).tzinfo is not None:
                    raise ValueError("Assessment window clocks must be timezone-naive.")
        elif type(value) is not str or not value.strip():
            raise ValueError("Benchmark identifiers must be nonempty strings.")
    return record


@dataclass(frozen=True, slots=True)
class BenchmarkRegistry:
    ledger: ReferenceLedger = field(default_factory=ReferenceLedger)

    # Lazily populated caches for immutable snapshot reads. Keeping them lazy avoids
    # rebuild costs on intermediate registries during chained register() calls.
    _benchmarks_cache: tuple[str, ...] | None = field(default=None, init=False, repr=False, compare=False, hash=False)
    _benchmark_set_cache: frozenset[str] | None = field(default=None, init=False, repr=False, compare=False, hash=False)
    _providers_cache: tuple[str, ...] | None = field(default=None, init=False, repr=False, compare=False, hash=False)

    def __post_init__(self):
        if not isinstance(self.ledger, ReferenceLedger):
            raise TypeError("Expected ReferenceLedger.")
        for record in self.ledger.records:
            validate_benchmark_record(record)

    @classmethod
    def _from_validated(cls, ledger: ReferenceLedger) -> BenchmarkRegistry:
        """Internal constructor for already-validated ledgers, avoiding O(N^2) re-validation."""
        inst = object.__new__(cls)
        object.__setattr__(inst, "ledger", ledger)
        object.__setattr__(inst, "_benchmarks_cache", None)
        object.__setattr__(inst, "_benchmark_set_cache", None)
        object.__setattr__(inst, "_providers_cache", None)
        return inst

    def register(self, *records):
        # Validate only the newly appended records; existing ledger records are already valid.
        for record in records:
            validate_benchmark_record(record)
        return self._from_validated(self.ledger.append(*records))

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
            raise ValueError("Unregister requires an explicit superseding benchmark withdrawal.")
        return self.register(withdrawal)

    def list_benchmarks(self):
        cached = self._benchmarks_cache
        if cached is None:
            cached = self.ledger.list_entities(category="benchmark")
            object.__setattr__(self, "_benchmarks_cache", cached)
            object.__setattr__(self, "_benchmark_set_cache", frozenset(cached))
        return cached

    def _benchmark_set(self) -> frozenset[str]:
        """O(1) membership set for canonical benchmark IDs."""
        cached = self._benchmark_set_cache
        if cached is None:
            self.list_benchmarks()
            cached = self._benchmark_set_cache
        return cached  # type: ignore[return-value]

    def list_providers(self):
        cached = self._providers_cache
        if cached is None:
            cached = tuple(
                sorted(
                    {
                        r.payload["provider_id"]
                        for r in self.ledger.records
                        if r.category == "benchmark" and "provider_id" in r.payload
                    }
                )
            )
            object.__setattr__(self, "_providers_cache", cached)
        return cached

    def resolve_alias(self, identifier, *, on_date, as_of, **query):
        # Only canonical targets are allowed: alias cycles and chains cannot hide
        # a second temporal resolution with different information cut-offs.
        benchmarks = self._benchmark_set()
        if identifier in benchmarks:
            return identifier
        resolution = self._lookup(identifier, "benchmark_alias", on_date, as_of, **query)
        canonical = resolution.value["benchmark_id"]
        if canonical not in benchmarks:
            raise ValueError("Alias target is not a registered canonical benchmark.")
        return canonical

    def _lookup(self, identifier, category, on_date, as_of, **query):
        resolution = self.ledger.lookup(identifier, applicability={"assessment_date": on_date}, as_of=as_of, **query)
        if any(record.category != category for record in resolution.records):
            raise ValueError("Requested benchmark capability has a different record category.")
        return resolution

    def get(self, identifier, *, on_date, as_of, **query):
        canonical = self.resolve_alias(identifier, on_date=on_date, as_of=as_of, **query)
        return self._lookup(canonical, "benchmark", on_date, as_of, **query)

    def get_effective_version(self, identifier, **query):
        return self.get(identifier, **query)

    def contains(self, identifier, **query):
        try:
            self.get(identifier, **query)
        except HistoricalDataUnavailableError:
            return False
        return True

    def _component(self, identifier, kind, *, on_date, as_of, **query):
        spec = self.get(identifier, on_date=on_date, as_of=as_of, **query)
        return self._lookup(spec.value[_COMPONENT_FIELDS[kind]], kind, on_date, as_of, **query)

    def get_assessment_calendar(self, identifier, **query):
        return self._component(identifier, "assessment", **query)

    def get_publication_calendar(self, identifier, **query):
        return self._component(identifier, "publication", **query)

    def get_correction_schedule(self, identifier, **query):
        return self._component(identifier, "correction", **query)


__all__ = ("BenchmarkRegistry", "validate_benchmark_record")
"""Independent bitemporal versioning and reproducibility records for specifications.

Versions each specification independently of its referenced conventions, calendars,
and units infrastructure while preserving complete provenance for historical replay.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from threading import RLock
from types import MappingProxyType

import commodex
from ...core.calendar.constants import UTC_TZ
from ...core.calendar.types import UTCTimestamp
from ...core.conventions.versioning import (
    UnknownPublicationPolicy,
    compare_versions,
    parse_version,
)
from .base import ProductSpecification
from .enums import SpecificationStatus
from .identifiers import SpecificationId, SpecificationVersion, _text
from .serialisation import fingerprint as compute_spec_fingerprint

__all__ = [
    "SpecificationVersionRecord",
    "SpecificationVersionStore",
    "UnknownPublicationPolicy",
    "VersionedSpecificationEntry",
    "compare_versions",
    "create_version_record",
    "parse_version",
]


def _coerce_utc(value: datetime | UTCTimestamp | str | None, label: str) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, str):
        return UTCTimestamp.from_iso(value).value
    if type(value) is datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{label} must be timezone-aware")
        return value.astimezone(UTC_TZ)
    raise TypeError(f"{label} must be a timezone-aware datetime, UTCTimestamp, or ISO string")


def _periods_overlap(
    start_a: date | None,
    end_a: date | None,
    start_b: date | None,
    end_b: date | None,
) -> bool:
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


@dataclass(frozen=True, slots=True)
class SpecificationVersionRecord:
    """Reproducibility envelope recording independent versions across every layer (Section 19.5)."""

    specification_id: str
    product_specification_version: str
    specification_fingerprint: str
    instrument_specification_version: str | None = None
    commodity_profile_version: str | None = None
    convention_references: Mapping[str, str | None] = field(default_factory=dict)
    calendar_references: Mapping[str, str | None] = field(default_factory=dict)
    units_registry_version: str | None = None
    provider_id: str | None = None
    provider_data_version: str | None = None
    applied_overrides: tuple[object, ...] = ()
    package_version: str = commodex.__version__
    effective_from: date | None = None
    effective_to: date | None = None
    published_at: datetime | None = None
    recorded_at: datetime | None = None
    superseded_at: datetime | None = None
    supersedes: str | None = None
    status: SpecificationStatus = SpecificationStatus.ACTIVE
    change_reason: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "specification_id", str(SpecificationId(self.specification_id)))
        object.__setattr__(
            self,
            "product_specification_version",
            str(SpecificationVersion(self.product_specification_version)),
        )
        object.__setattr__(
            self,
            "specification_fingerprint",
            _text(self.specification_fingerprint, "specification_fingerprint"),
        )
        for attr in (
            "instrument_specification_version",
            "commodity_profile_version",
            "units_registry_version",
            "provider_id",
            "provider_data_version",
            "supersedes",
            "change_reason",
        ):
            val = getattr(self, attr)
            if val is not None:
                object.__setattr__(self, attr, _text(val, attr))
        object.__setattr__(
            self,
            "convention_references",
            MappingProxyType(dict(sorted(self.convention_references.items()))),
        )
        object.__setattr__(
            self,
            "calendar_references",
            MappingProxyType(dict(sorted(self.calendar_references.items()))),
        )
        object.__setattr__(self, "applied_overrides", tuple(self.applied_overrides))
        object.__setattr__(self, "package_version", _text(self.package_version, "package_version"))
        if self.effective_from is not None and type(self.effective_from) is not date:
            raise TypeError("effective_from must be an exact date")
        if self.effective_to is not None and type(self.effective_to) is not date:
            raise TypeError("effective_to must be an exact date")
        if self.effective_from is not None and self.effective_to is not None and self.effective_from >= self.effective_to:
            raise ValueError("effective_from must precede effective_to")
        object.__setattr__(self, "published_at", _coerce_utc(self.published_at, "published_at"))
        object.__setattr__(self, "recorded_at", _coerce_utc(self.recorded_at, "recorded_at"))
        object.__setattr__(self, "superseded_at", _coerce_utc(self.superseded_at, "superseded_at"))
        object.__setattr__(self, "status", SpecificationStatus(self.status))


@dataclass(frozen=True, slots=True)
class VersionedSpecificationEntry:
    """Immutable pairing of a :class:`ProductSpecification` and its reproducibility record."""

    specification: ProductSpecification
    record: SpecificationVersionRecord

    def __post_init__(self) -> None:
        if not isinstance(self.specification, ProductSpecification):
            raise TypeError("specification must be a ProductSpecification")
        if not isinstance(self.record, SpecificationVersionRecord):
            raise TypeError("record must be a SpecificationVersionRecord")
        if str(self.specification.specification_id) != self.record.specification_id:
            raise ValueError("Specification ID mismatch between specification and version record")
        if str(self.specification.version) != self.record.product_specification_version:
            raise ValueError("Version mismatch between specification and version record")


def create_version_record(
    spec: ProductSpecification,
    *,
    instrument_specification_version: str | None = None,
    commodity_profile_version: str | None = None,
    calendar_references: Mapping[str, str | None] | None = None,
    units_registry_version: str | None = None,
    provider_id: str | None = None,
    provider_data_version: str | None = None,
    applied_overrides: tuple[object, ...] = (),
    published_at: datetime | UTCTimestamp | str | None = None,
    recorded_at: datetime | UTCTimestamp | str | None = None,
    supersedes: str | None = None,
    change_reason: str | None = None,
) -> SpecificationVersionRecord:
    """Build a complete reproducibility record from a :class:`ProductSpecification`."""
    if not isinstance(spec, ProductSpecification):
        raise TypeError("spec must be a ProductSpecification")
    conv_refs: dict[str, str | None] = {
        str(ref.convention_id): (str(ref.version) if ref.version is not None else None)
        for ref in spec.get_convention_references()
    }
    cal_refs: dict[str, str | None] = dict(calendar_references or {})
    for sec in (spec.pricing, spec.currency, spec.contractual):
        if sec is not None and hasattr(sec, "referenced_calendars"):
            for cid in sec.referenced_calendars:
                cal_refs.setdefault(cid, None)
    return SpecificationVersionRecord(
        specification_id=str(spec.specification_id),
        product_specification_version=str(spec.version),
        specification_fingerprint=compute_spec_fingerprint(spec),
        instrument_specification_version=instrument_specification_version,
        commodity_profile_version=commodity_profile_version,
        convention_references=conv_refs,
        calendar_references=cal_refs,
        units_registry_version=units_registry_version,
        provider_id=provider_id,
        provider_data_version=provider_data_version,
        applied_overrides=applied_overrides,
        effective_from=spec.effective_period.start,
        effective_to=spec.effective_period.end,
        published_at=published_at if published_at is not None else spec.published_at,
        recorded_at=recorded_at if recorded_at is not None else datetime.now(UTC_TZ),
        supersedes=supersedes,
        status=spec.status,
        change_reason=change_reason,
    )


class SpecificationVersionStore:
    """Thread-safe append-only bitemporal store for specification versions."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._entries: dict[str, list[VersionedSpecificationEntry]] = {}

    def register_version(
        self,
        spec: ProductSpecification,
        *,
        instrument_specification_version: str | None = None,
        commodity_profile_version: str | None = None,
        calendar_references: Mapping[str, str | None] | None = None,
        units_registry_version: str | None = None,
        provider_id: str | None = None,
        provider_data_version: str | None = None,
        applied_overrides: tuple[object, ...] = (),
        published_at: datetime | UTCTimestamp | str | None = None,
        recorded_at: datetime | UTCTimestamp | str | None = None,
        supersedes: str | None = None,
        change_reason: str | None = None,
        allow_overlap: bool = False,
    ) -> VersionedSpecificationEntry:
        rec = create_version_record(
            spec,
            instrument_specification_version=instrument_specification_version,
            commodity_profile_version=commodity_profile_version,
            calendar_references=calendar_references,
            units_registry_version=units_registry_version,
            provider_id=provider_id,
            provider_data_version=provider_data_version,
            applied_overrides=applied_overrides,
            published_at=published_at,
            recorded_at=recorded_at,
            supersedes=supersedes,
            change_reason=change_reason,
        )
        entry = VersionedSpecificationEntry(specification=spec, record=rec)
        sid = rec.specification_id
        with self._lock:
            existing = self._entries.setdefault(sid, [])
            if any(e.record.product_specification_version == rec.product_specification_version for e in existing):
                raise ValueError(
                    f"Version {rec.product_specification_version!r} of {sid!r} already exists; "
                    "historical specification versions are immutable"
                )
            if supersedes is not None and not any(
                e.record.product_specification_version == supersedes for e in existing
            ):
                raise ValueError(f"Superseded version {supersedes!r} not found for {sid!r}")

            updated: list[VersionedSpecificationEntry] = []
            for prev in existing:
                if supersedes is not None and prev.record.product_specification_version == supersedes:
                    closed = replace(
                        prev.record,
                        status=SpecificationStatus.DEPRECATED,
                        superseded_at=rec.recorded_at,
                    )
                    updated.append(VersionedSpecificationEntry(specification=prev.specification, record=closed))
                else:
                    updated.append(prev)

            if not allow_overlap and rec.status is SpecificationStatus.ACTIVE:
                for prev in updated:
                    if (
                        prev.record.status is SpecificationStatus.ACTIVE
                        and prev.record.superseded_at is None
                        and _periods_overlap(
                            prev.record.effective_from,
                            prev.record.effective_to,
                            rec.effective_from,
                            rec.effective_to,
                        )
                    ):
                        raise ValueError(
                            f"Active version {rec.product_specification_version!r} overlaps effective period of "
                            f"{prev.record.product_specification_version!r} for {sid!r}"
                        )

            self._entries[sid] = [*updated, entry]
            return entry

    def get_version(self, specification_id: str, version: str) -> VersionedSpecificationEntry:
        sid = str(SpecificationId(specification_id))
        ver = str(SpecificationVersion(version))
        with self._lock:
            for entry in self._entries.get(sid, ()):
                if entry.record.product_specification_version == ver:
                    return entry
        raise LookupError(f"Version {ver!r} not found for specification {sid!r}")

    def list_versions(self, specification_id: str) -> tuple[VersionedSpecificationEntry, ...]:
        sid = str(SpecificationId(specification_id))
        with self._lock:
            return tuple(self._entries.get(sid, ()))

    def get_effective_version(
        self,
        specification_id: str,
        effective_date: date,
    ) -> VersionedSpecificationEntry:
        if type(effective_date) is not date:
            raise TypeError("effective_date must be an exact date")
        sid = str(SpecificationId(specification_id))
        with self._lock:
            matches = [
                e
                for e in self._entries.get(sid, ())
                if e.record.status is SpecificationStatus.ACTIVE
                and e.record.superseded_at is None
                and _effective_contains(e.record.effective_from, e.record.effective_to, effective_date)
            ]
        if not matches:
            raise LookupError(f"No active version of {sid!r} is effective on {effective_date.isoformat()}")
        if len(matches) > 1:
            raise ValueError(f"Ambiguous active versions of {sid!r} on {effective_date.isoformat()}")
        return matches[0]

    def get_version_as_of(
        self,
        specification_id: str,
        effective_date: date,
        as_of: datetime | UTCTimestamp | str,
        *,
        recorded_as_of: datetime | UTCTimestamp | str | None = None,
        unknown_publication: UnknownPublicationPolicy | str = UnknownPublicationPolicy.RAISE,
    ) -> VersionedSpecificationEntry:
        """Point-in-time bitemporal lookup preventing future-information leakage."""
        if type(effective_date) is not date:
            raise TypeError("effective_date must be an exact date")
        as_of_dt = _coerce_utc(as_of, "as_of")
        assert as_of_dt is not None
        rec_cutoff = _coerce_utc(recorded_as_of, "recorded_as_of")
        policy = UnknownPublicationPolicy(unknown_publication)
        sid = str(SpecificationId(specification_id))

        with self._lock:
            entries = tuple(self._entries.get(sid, ()))

        eligible: list[VersionedSpecificationEntry] = []
        for entry in entries:
            r = entry.record
            if r.status is SpecificationStatus.DRAFT:
                continue
            if not _effective_contains(r.effective_from, r.effective_to, effective_date):
                continue
            if r.published_at is None:
                if policy is UnknownPublicationPolicy.RAISE:
                    raise LookupError(
                        f"Version {r.product_specification_version!r} of {sid!r} lacks published_at under RAISE policy"
                    )
                if policy is UnknownPublicationPolicy.EXCLUDE:
                    continue
            elif r.published_at > as_of_dt:
                continue
            if rec_cutoff is not None and r.recorded_at is not None and r.recorded_at > rec_cutoff:
                continue
            if r.superseded_at is not None:
                cutoff = rec_cutoff if rec_cutoff is not None else as_of_dt
                if r.superseded_at <= cutoff:
                    continue
            eligible.append(entry)

        if not eligible:
            raise LookupError(
                f"No historical version of {sid!r} was effective on {effective_date.isoformat()} as of {as_of_dt.isoformat()}"
            )
        return max(
            eligible,
            key=lambda e: (
                e.record.published_at or datetime.min.replace(tzinfo=UTC_TZ),
                e.record.recorded_at or datetime.min.replace(tzinfo=UTC_TZ),
                e.record.product_specification_version,
            ),
        )

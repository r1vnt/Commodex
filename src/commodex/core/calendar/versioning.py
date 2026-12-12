"""Bitemporal + publication-time historical calendar versioning and reconstruction.

Separates three distinct temporal axes for institutional backtesting and audit replay:
1. Effective time (``effective_from`` .. ``effective_to``): dates governed by the schedule.
2. Publication time (``published_at``): when the exchange or authority announced the notice.
3. System-recorded time (``recorded_at`` .. ``superseded_at``): when Commodex ingested the record.

Historical records are strictly append-only and never overwritten when new notices arrive.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any

from commodex.core.calendar.constants import UTC_TZ
from commodex.core.calendar.enums import (
    CalculationPolicy,
    CalendarStatus,
    OverrideType,
)
from commodex.core.calendar.exceptions import (
    CalendarVersionMismatchError,
    ConflictingOverrideError,
    DuplicateCalendarError,
    HistoricalDataUnavailableError,
    InvalidCalendarError,
    NaiveDatetimeError,
    ReferenceDataIntegrityError,
    UnconfirmedCalendarError,
    UnknownCalendarError,
)
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarOverride,
    CalendarSnapshot,
    CalendarVersion,
    DateRange,
    UTCTimestamp,
)
from commodex.core.calendar.validation import validate_date, validate_date_range

# ---------------------------------------------------------------------------
# Supporting Immutable Bitemporal Ledger, Diff & Conflict Structures
# ---------------------------------------------------------------------------


def _coerce_utc_dt(value: datetime | UTCTimestamp | str, label: str) -> datetime:
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, str):
        return UTCTimestamp.from_iso(value).value
    if type(value) is datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise NaiveDatetimeError(
                f"{label} must be timezone-aware.", requested_date=value
            )
        return value.astimezone(UTC_TZ)
    raise TypeError(
        f"{label} must be a timezone-aware datetime, UTCTimestamp, or ISO string, got {type(value).__name__}."
    )


def _covers_effective_date(ver: CalendarVersion, target: date) -> bool:
    if target < ver.effective_from:
        return False
    return ver.effective_to is None or target <= ver.effective_to


def _effective_windows_overlap(a: CalendarVersion, b: CalendarVersion) -> bool:
    if a.effective_to is not None and b.effective_from > a.effective_to:
        return False
    return not (b.effective_to is not None and a.effective_from > b.effective_to)


@dataclass(frozen=True, slots=True)
class VersionedCalendarRecord:
    """Immutable pairing of a :class:`CalendarVersion` metadata envelope and its :class:`CalendarDefinition`."""

    version: CalendarVersion
    definition: CalendarDefinition

    def __post_init__(self) -> None:
        verify_version_integrity(self.version, self.definition)


@dataclass(frozen=True, slots=True)
class CalendarVersionDiff:
    """Structured audit diff between two calendar versions."""

    calendar_id: str
    from_version: str
    to_version: str
    hash_changed: bool
    timezone_changed: bool
    weekmask_changed: bool
    added_holiday_rules: tuple[str, ...]
    removed_holiday_rules: tuple[str, ...]
    added_sessions: tuple[str, ...]
    removed_sessions: tuple[str, ...]
    added_override_dates: tuple[date, ...]
    removed_override_dates: tuple[date, ...]
    changed_business_days: tuple[date, ...]


@dataclass(frozen=True, slots=True)
class VersionConflict:
    """Diagnostic record describing a detected bitemporal or override conflict."""

    calendar_id: str
    conflict_type: str
    version_ids: tuple[str, ...]
    description: str


@dataclass(frozen=True, slots=True)
class CalendarVersionHistory:
    """Immutable append-only bitemporal history for a single ``calendar_id``.

    Appending a new exchange notice via :meth:`append_version` returns a new
    :class:`CalendarVersionHistory` without mutating or deleting prior records;
    prior active records covering overlapping effective dates have their
    ``superseded_at`` transaction bound closed at the new ``recorded_at`` instant.
    """

    calendar_id: str
    records: tuple[VersionedCalendarRecord, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.calendar_id, str) or not self.calendar_id.strip():
            raise InvalidCalendarError(
                "CalendarVersionHistory.calendar_id must be non-empty."
            )
        cleaned_id = self.calendar_id.strip()
        object.__setattr__(self, "calendar_id", cleaned_id)
        rec_tuple = tuple(self.records)
        for rec in rec_tuple:
            if not isinstance(rec, VersionedCalendarRecord):
                raise TypeError(
                    "CalendarVersionHistory.records must contain VersionedCalendarRecord instances."
                )
            if rec.version.calendar_id != cleaned_id:
                raise InvalidCalendarError(
                    f"Record calendar_id {rec.version.calendar_id!r} mismatches history {cleaned_id!r}.",
                    calendar_id=cleaned_id,
                    version=rec.version.version_id,
                )
        object.__setattr__(self, "records", rec_tuple)

    def append_version(
        self,
        definition: CalendarDefinition,
        *,
        recorded_at: datetime | UTCTimestamp | str,
        published_at: datetime | UTCTimestamp | str | None = None,
        status: CalendarStatus | str | None = None,
        supersede_prior: bool = True,
    ) -> CalendarVersionHistory:
        """Non-destructively append a new revision, closing ``superseded_at`` on superseded active entries."""
        if definition.calendar_id != self.calendar_id:
            raise InvalidCalendarError(
                f"Cannot append calendar {definition.calendar_id!r} to history {self.calendar_id!r}.",
                calendar_id=self.calendar_id,
            )
        rec_dt = _coerce_utc_dt(recorded_at, "recorded_at")
        pub_dt = (
            _coerce_utc_dt(published_at, "published_at")
            if published_at is not None
            else (
                definition.provenance.published_at.value
                if definition.provenance.published_at
                else None
            )
        )

        for existing in self.records:
            if existing.version.version_id == definition.version:
                raise DuplicateCalendarError(
                    f"Version {definition.version!r} already exists in history for {self.calendar_id!r}; "
                    "historical versions are immutable and cannot be overwritten.",
                    calendar_id=self.calendar_id,
                    version=definition.version,
                )

        new_ver = CalendarVersion.from_definition(
            definition,
            recorded_at=rec_dt,
            published_at=pub_dt,
            superseded_at=None,
            status=status,
        )
        new_record = VersionedCalendarRecord(version=new_ver, definition=definition)

        updated_prior: list[VersionedCalendarRecord] = []
        for prev in self.records:
            if (
                supersede_prior
                and prev.version.superseded_at is None
                and prev.version.status != CalendarStatus.WITHDRAWN
                and _effective_windows_overlap(prev.version, new_ver)
            ):
                if rec_dt < prev.version.recorded_at:
                    raise InvalidCalendarError(
                        f"New recorded_at ({rec_dt.isoformat()}) precedes active version "
                        f"{prev.version.version_id!r} recorded_at ({prev.version.recorded_at.isoformat()}).",
                        calendar_id=self.calendar_id,
                        version=definition.version,
                    )
                closed_ver = replace(prev.version, superseded_at=rec_dt)
                updated_prior.append(
                    VersionedCalendarRecord(
                        version=closed_ver, definition=prev.definition
                    )
                )
            else:
                updated_prior.append(prev)

        return CalendarVersionHistory(
            calendar_id=self.calendar_id,
            records=(*updated_prior, new_record),
        )


def _extract_records(
    source: CalendarVersionHistory
    | Iterable[VersionedCalendarRecord | CalendarVersion],
    *,
    calendar_id: str | None = None,
) -> tuple[Any, ...]:
    if isinstance(source, CalendarVersionHistory):
        if calendar_id is not None and source.calendar_id != calendar_id:
            raise UnknownCalendarError(
                f"Requested calendar_id {calendar_id!r} does not match history {source.calendar_id!r}.",
                calendar_id=calendar_id,
            )
        return source.records
    items = tuple(source)
    if calendar_id is not None:
        items = tuple(
            item
            for item in items
            if (
                item.version.calendar_id
                if isinstance(item, VersionedCalendarRecord)
                else item.calendar_id
            )
            == calendar_id
        )
    return items


def _version_of(item: VersionedCalendarRecord | CalendarVersion) -> CalendarVersion:
    return item.version if isinstance(item, VersionedCalendarRecord) else item


# ---------------------------------------------------------------------------
# 1. Integrity Verification & Conflict Detection
# ---------------------------------------------------------------------------


def verify_version_integrity(
    version: CalendarVersion,
    definition: CalendarDefinition,
) -> bool:
    """Verify metadata alignment and SHA-256 ``content_hash`` integrity of a versioned calendar."""
    if not isinstance(version, CalendarVersion):
        raise InvalidCalendarError(
            f"Expected CalendarVersion, got {type(version).__name__}."
        )
    if not isinstance(definition, CalendarDefinition):
        raise InvalidCalendarError(
            f"Expected CalendarDefinition, got {type(definition).__name__}."
        )

    if version.calendar_id != definition.calendar_id:
        raise CalendarVersionMismatchError(
            f"Calendar ID mismatch: version has {version.calendar_id!r}, definition has {definition.calendar_id!r}.",
            calendar_id=definition.calendar_id,
            version=version.version_id,
        )
    if version.version_id != definition.version:
        raise CalendarVersionMismatchError(
            f"Version ID mismatch: metadata has {version.version_id!r}, definition has {definition.version!r}.",
            calendar_id=version.calendar_id,
            version=version.version_id,
        )
    if (
        version.effective_from != definition.valid_from
        or version.effective_to != definition.valid_to
    ):
        raise CalendarVersionMismatchError(
            "CalendarVersion effective window disagrees with CalendarDefinition [valid_from, valid_to].",
            calendar_id=version.calendar_id,
            version=version.version_id,
        )
    computed_hash = definition.definition_hash()
    if version.content_hash != computed_hash:
        raise ReferenceDataIntegrityError(
            f"Content hash mismatch for {version.calendar_id!r}@{version.version_id!r}: "
            f"expected {version.content_hash!r}, computed {computed_hash!r}.",
            calendar_id=version.calendar_id,
            version=version.version_id,
            details={
                "expected_hash": version.content_hash,
                "computed_hash": computed_hash,
            },
        )
    return True


def detect_version_conflicts(
    source: CalendarVersionHistory
    | Iterable[VersionedCalendarRecord | CalendarVersion],
) -> tuple[VersionConflict, ...]:
    """Inspect version records and report duplicate IDs, active effective overlaps, or temporal inversions."""
    raw_items = _extract_records(source)
    versions = [_version_of(item) for item in raw_items]
    conflicts: list[VersionConflict] = []

    by_vid: dict[tuple[str, str], CalendarVersion] = {}
    for ver in versions:
        key = (ver.calendar_id, ver.version_id)
        if key in by_vid:
            prev = by_vid[key]
            conflicts.append(
                VersionConflict(
                    calendar_id=ver.calendar_id,
                    conflict_type="duplicate_version_id",
                    version_ids=(prev.version_id, ver.version_id),
                    description=f"Duplicate version_id {ver.version_id!r} for calendar {ver.calendar_id!r}.",
                )
            )
        else:
            by_vid[key] = ver

        if (
            ver.published_at is not None
            and ver.superseded_at is not None
            and ver.published_at > ver.superseded_at
        ):
            conflicts.append(
                VersionConflict(
                    calendar_id=ver.calendar_id,
                    conflict_type="publication_after_supersession",
                    version_ids=(ver.version_id,),
                    description=(
                        f"Version {ver.version_id!r} has published_at ({ver.published_at.isoformat()}) "
                        f"after superseded_at ({ver.superseded_at.isoformat()})."
                    ),
                )
            )

    active = [
        v
        for v in versions
        if v.superseded_at is None and v.status not in (CalendarStatus.WITHDRAWN,)
    ]
    for i, left in enumerate(active):
        for right in active[i + 1 :]:
            if left.calendar_id == right.calendar_id and _effective_windows_overlap(
                left, right
            ):
                conflicts.append(
                    VersionConflict(
                        calendar_id=left.calendar_id,
                        conflict_type="overlapping_active_effective_window",
                        version_ids=(left.version_id, right.version_id),
                        description=(
                            f"Unsuperseded active versions {left.version_id!r} and {right.version_id!r} "
                            "have overlapping effective windows."
                        ),
                    )
                )

    for item in raw_items:
        if isinstance(item, VersionedCalendarRecord):
            try:
                resolve_overrides(item.definition.overrides)
            except ConflictingOverrideError as exc:
                conflicts.append(
                    VersionConflict(
                        calendar_id=item.version.calendar_id,
                        conflict_type="contradictory_overrides",
                        version_ids=(item.version.version_id,),
                        description=str(exc),
                    )
                )

    return tuple(conflicts)


# ---------------------------------------------------------------------------
# 2. Version Lookup Across Effective, Publication, Recorded & Bitemporal Axes
# ---------------------------------------------------------------------------


def get_version(
    source: CalendarVersionHistory
    | Iterable[VersionedCalendarRecord | CalendarVersion],
    version_id: str,
    *,
    calendar_id: str | None = None,
) -> CalendarVersion:
    """Retrieve a specific :class:`CalendarVersion` by ``version_id``."""
    target_vid = version_id.strip() if isinstance(version_id, str) else ""
    if not target_vid:
        raise InvalidCalendarError("version_id must be a non-empty string.")
    for item in _extract_records(source, calendar_id=calendar_id):
        ver = _version_of(item)
        if ver.version_id == target_vid:
            return ver
    raise UnknownCalendarError(
        f"Calendar version {target_vid!r} not found.",
        calendar_id=calendar_id
        or (source.calendar_id if isinstance(source, CalendarVersionHistory) else None),
        version=target_vid,
    )


def get_effective_version(
    source: CalendarVersionHistory
    | Iterable[VersionedCalendarRecord | CalendarVersion],
    effective_date: date,
    *,
    calendar_id: str | None = None,
    policy: CalculationPolicy | str = CalculationPolicy.STRICT,
    include_superseded: bool = False,
) -> CalendarVersion:
    """Select the active version governing ``effective_date``."""
    eff_d = validate_date(effective_date)
    resolved_policy = CalculationPolicy.from_wire(policy)
    cal_ref = calendar_id or (
        source.calendar_id if isinstance(source, CalendarVersionHistory) else None
    )

    candidates: list[CalendarVersion] = []
    for item in _extract_records(source, calendar_id=calendar_id):
        ver = _version_of(item)
        if ver.status == CalendarStatus.WITHDRAWN:
            continue
        if not include_superseded and ver.superseded_at is not None:
            continue
        if _covers_effective_date(ver, eff_d):
            candidates.append(ver)

    if not candidates:
        raise HistoricalDataUnavailableError(
            f"No active calendar version covers effective_date={eff_d.isoformat()}.",
            calendar_id=cal_ref,
            requested_date=eff_d,
        )

    candidates.sort(
        key=lambda v: (v.recorded_at, v.published_at or v.recorded_at, v.effective_from)
    )
    chosen = candidates[-1]
    if resolved_policy == CalculationPolicy.STRICT and chosen.status in (
        CalendarStatus.PROJECTED,
        CalendarStatus.PROVISIONAL,
    ):
        raise UnconfirmedCalendarError(
            f"Effective version {chosen.version_id!r} for {eff_d.isoformat()} has status={chosen.status.to_wire()!r}.",
            calendar_id=chosen.calendar_id,
            requested_date=eff_d,
            version=chosen.version_id,
        )
    return chosen


def get_published_version(
    source: CalendarVersionHistory
    | Iterable[VersionedCalendarRecord | CalendarVersion],
    published_as_of: datetime | UTCTimestamp | str,
    *,
    effective_date: date | None = None,
    calendar_id: str | None = None,
) -> CalendarVersion:
    """Select the latest version publicly announced at or before ``published_as_of``."""
    cutoff = _coerce_utc_dt(published_as_of, "published_as_of")
    eff_d = validate_date(effective_date) if effective_date is not None else None
    cal_ref = calendar_id or (
        source.calendar_id if isinstance(source, CalendarVersionHistory) else None
    )

    candidates: list[CalendarVersion] = []
    for item in _extract_records(source, calendar_id=calendar_id):
        ver = _version_of(item)
        if ver.status == CalendarStatus.WITHDRAWN:
            continue
        if ver.published_at is None or ver.published_at > cutoff:
            continue
        if eff_d is not None and not _covers_effective_date(ver, eff_d):
            continue
        candidates.append(ver)

    if not candidates:
        raise HistoricalDataUnavailableError(
            f"No published calendar version available as of published_as_of={cutoff.isoformat()}.",
            calendar_id=cal_ref,
            requested_date=eff_d or cutoff,
        )

    candidates.sort(key=lambda v: (v.published_at or cutoff, v.recorded_at))
    return candidates[-1]


def get_recorded_version(
    source: CalendarVersionHistory
    | Iterable[VersionedCalendarRecord | CalendarVersion],
    recorded_as_of: datetime | UTCTimestamp | str,
    *,
    effective_date: date | None = None,
    calendar_id: str | None = None,
) -> CalendarVersion:
    """Select the version active in system-recorded transaction time at ``recorded_as_of``."""
    cutoff = _coerce_utc_dt(recorded_as_of, "recorded_as_of")
    eff_d = validate_date(effective_date) if effective_date is not None else None
    cal_ref = calendar_id or (
        source.calendar_id if isinstance(source, CalendarVersionHistory) else None
    )

    candidates: list[CalendarVersion] = []
    for item in _extract_records(source, calendar_id=calendar_id):
        ver = _version_of(item)
        if ver.recorded_at > cutoff:
            continue
        if ver.superseded_at is not None and ver.superseded_at <= cutoff:
            continue
        if eff_d is not None and not _covers_effective_date(ver, eff_d):
            continue
        candidates.append(ver)

    if not candidates:
        raise HistoricalDataUnavailableError(
            f"No system-recorded calendar version was active at recorded_as_of={cutoff.isoformat()}.",
            calendar_id=cal_ref,
            requested_date=eff_d or cutoff,
        )

    candidates.sort(key=lambda v: v.recorded_at)
    return candidates[-1]


def get_version_as_of(
    source: CalendarVersionHistory
    | Iterable[VersionedCalendarRecord | CalendarVersion],
    as_of: datetime | UTCTimestamp | str,
    *,
    effective_date: date | None = None,
    calendar_id: str | None = None,
    respect_recorded_time: bool = False,
    recorded_as_of: datetime | UTCTimestamp | str | None = None,
) -> CalendarVersion:
    """Select publicly available rules at ``as_of`` for the effective date.

    An explicit recorded_as_of independently restricts system ingestion time.
    The legacy respect_recorded_time=True option requests system replay with
    the same public and recorded cutoff; public-only selection is the default.
    """
    cutoff = _coerce_utc_dt(as_of, "as_of")
    if type(respect_recorded_time) is not bool:
        raise TypeError("respect_recorded_time must be Boolean.")
    if respect_recorded_time and recorded_as_of is not None:
        raise ValueError(
            "Specify recorded_as_of or legacy respect_recorded_time, not both."
        )
    recorded_cutoff = (
        _coerce_utc_dt(recorded_as_of, "recorded_as_of")
        if recorded_as_of is not None
        else cutoff
        if respect_recorded_time
        else None
    )
    eff_d = validate_date(effective_date) if effective_date is not None else None
    cal_ref = calendar_id or (
        source.calendar_id if isinstance(source, CalendarVersionHistory) else None
    )

    candidates: list[CalendarVersion] = []
    for item in _extract_records(source, calendar_id=calendar_id):
        ver = _version_of(item)
        if ver.status == CalendarStatus.WITHDRAWN:
            continue
        if ver.published_at is not None and ver.published_at > cutoff:
            continue
        if recorded_cutoff is not None and (
            ver.recorded_at > recorded_cutoff
            or ver.superseded_at is not None
            and ver.superseded_at <= recorded_cutoff
        ):
            continue
        if (
            recorded_cutoff is None
            and ver.published_at is None
            and ver.recorded_at > cutoff
        ):
            continue
        if eff_d is not None and not _covers_effective_date(ver, eff_d):
            continue
        candidates.append(ver)

    if not candidates:
        raise HistoricalDataUnavailableError(
            f"No calendar version was available as of {cutoff.isoformat()} without look-ahead.",
            calendar_id=cal_ref,
            requested_date=eff_d or cutoff,
        )

    candidates.sort(key=lambda v: (v.published_at or v.recorded_at, v.recorded_at))
    return candidates[-1]


# ---------------------------------------------------------------------------
# 3. Override Precedence, Calendar Reconstruction, Comparison & Amendment Listing
# ---------------------------------------------------------------------------


def resolve_overrides(
    overrides: Sequence[CalendarOverride],
    *,
    as_of: datetime | UTCTimestamp | str | None = None,
    effective_range: DateRange | None = None,
) -> tuple[CalendarOverride, ...]:
    """Filter overrides by ``as_of`` and ``effective_range``, resolving multi-notice precedence."""
    cutoff_utc: UTCTimestamp | None = None
    if as_of is not None:
        cutoff_utc = UTCTimestamp(_coerce_utc_dt(as_of, "as_of"))
    if effective_range is not None:
        validate_date_range(effective_range)

    eligible: list[tuple[int, CalendarOverride]] = []
    for idx, ov in enumerate(overrides):
        if not isinstance(ov, CalendarOverride):
            raise InvalidCalendarError(
                f"Expected CalendarOverride, got {type(ov).__name__}."
            )
        if (
            cutoff_utc is not None
            and ov.published_at is not None
            and ov.published_at > cutoff_utc
        ):
            continue
        if effective_range is not None and not effective_range.contains(
            ov.effective_date
        ):
            continue
        eligible.append((idx, ov))

    # Group by effective_date: detect same-revision contradictions, let later published notices supersede earlier ones
    by_date: dict[date, list[tuple[int, CalendarOverride]]] = {}
    for idx, ov in eligible:
        by_date.setdefault(ov.effective_date, []).append((idx, ov))

    resolved: list[CalendarOverride] = []
    for eff_d in sorted(by_date):
        entries = by_date[eff_d]
        for i, (_, left) in enumerate(entries):
            for _, right in entries[i + 1 :]:
                same_stamp = (left.published_at == right.published_at) and (
                    left.amendment_version == right.amendment_version
                )
                contradictory = {left.override_type, right.override_type} in (
                    {OverrideType.CLOSURE, OverrideType.REOPENING},
                    {OverrideType.CLOSURE, OverrideType.EARLY_CLOSE},
                    {OverrideType.CLOSURE, OverrideType.LATE_OPEN},
                )
                if same_stamp and contradictory:
                    raise ConflictingOverrideError(
                        f"Contradictory overrides on {eff_d.isoformat()} at identical publication/revision.",
                        requested_date=eff_d,
                        version=left.amendment_version,
                    )
        # Sort by (published_at is not None, published_at, original_order) and take the latest authoritative amendment
        entries.sort(
            key=lambda pair: (
                pair[1].published_at.value
                if pair[1].published_at is not None
                else datetime.min.replace(tzinfo=UTC_TZ),
                pair[0],
            )
        )
        resolved.append(entries[-1][1])

    return tuple(resolved)


def _find_record_by_version_id(
    history: CalendarVersionHistory | Iterable[VersionedCalendarRecord],
    version_id: str,
    *,
    calendar_id: str | None = None,
) -> VersionedCalendarRecord:
    records = _extract_records(history, calendar_id=calendar_id)
    for rec in records:
        if not isinstance(rec, VersionedCalendarRecord):
            raise TypeError(
                "Calendar reconstruction requires VersionedCalendarRecord entries containing definitions."
            )
        if rec.version.version_id == version_id:
            verify_version_integrity(rec.version, rec.definition)
            return rec
    raise UnknownCalendarError(
        f"Version {version_id!r} not found for reconstruction.",
        calendar_id=calendar_id
        or (
            history.calendar_id if isinstance(history, CalendarVersionHistory) else None
        ),
        version=version_id,
    )


def reconstruct_calendar(
    history: CalendarVersionHistory | Iterable[VersionedCalendarRecord],
    version_id: str,
    *,
    calendar_id: str | None = None,
    effective_range: DateRange | None = None,
) -> CalendarDefinition:
    """Reconstruct and integrity-check the exact :class:`CalendarDefinition` for ``version_id``."""
    rec = _find_record_by_version_id(history, version_id, calendar_id=calendar_id)
    resolved_ovs = resolve_overrides(
        rec.definition.overrides, effective_range=effective_range
    )
    if resolved_ovs == rec.definition.overrides:
        return rec.definition
    return replace(rec.definition, overrides=resolved_ovs)


def reconstruct_calendar_as_of(
    history: CalendarVersionHistory | Iterable[VersionedCalendarRecord],
    as_of: datetime | UTCTimestamp | str,
    *,
    effective_date: date | None = None,
    calendar_id: str | None = None,
    respect_recorded_time: bool = False,
    recorded_as_of: datetime | UTCTimestamp | str | None = None,
) -> CalendarSnapshot:
    """Reconstruct the point-in-time :class:`CalendarSnapshot` known at ``as_of`` without look-ahead."""
    as_of_utc = UTCTimestamp(_coerce_utc_dt(as_of, "as_of"))
    ver = get_version_as_of(
        history,
        as_of_utc,
        effective_date=effective_date,
        calendar_id=calendar_id,
        respect_recorded_time=respect_recorded_time,
        recorded_as_of=recorded_as_of,
    )
    rec = _find_record_by_version_id(
        history, ver.version_id, calendar_id=ver.calendar_id
    )
    resolved_ovs = resolve_overrides(rec.definition.overrides, as_of=as_of_utc)
    reconstructed_def = (
        rec.definition
        if resolved_ovs == rec.definition.overrides
        else replace(rec.definition, overrides=resolved_ovs)
    )
    return CalendarSnapshot(
        definition=reconstructed_def,
        as_of=as_of_utc,
        effective_overrides=resolved_ovs,
        snapshot_hash=reconstructed_def.definition_hash(as_of=as_of_utc),
    )


def compare_versions(
    left: VersionedCalendarRecord | CalendarDefinition,
    right: VersionedCalendarRecord | CalendarDefinition,
    *,
    evaluation_year: int | None = None,
) -> CalendarVersionDiff:
    """Compute a structured rule, session, override, and business-day diff between two versions."""
    d_left = left.definition if isinstance(left, VersionedCalendarRecord) else left
    d_right = right.definition if isinstance(right, VersionedCalendarRecord) else right
    if d_left.calendar_id != d_right.calendar_id:
        raise CalendarVersionMismatchError(
            f"Cannot compare versions across distinct calendars ({d_left.calendar_id!r} vs {d_right.calendar_id!r}).",
            calendar_id=d_left.calendar_id,
        )

    left_hr = {r.name: r for r in d_left.holiday_rules}
    right_hr = {r.name: r for r in d_right.holiday_rules}
    added_hr = tuple(
        sorted(
            name
            for name in right_hr
            if name not in left_hr or right_hr[name] != left_hr[name]
        )
    )
    removed_hr = tuple(sorted(name for name in left_hr if name not in right_hr))

    left_sess = {s.name: s for s in d_left.session_templates}
    right_sess = {s.name: s for s in d_right.session_templates}
    added_sess = tuple(
        sorted(
            name
            for name in right_sess
            if name not in left_sess or right_sess[name] != left_sess[name]
        )
    )
    removed_sess = tuple(sorted(name for name in left_sess if name not in right_sess))

    left_ov_dates = {o.effective_date: o for o in d_left.overrides}
    right_ov_dates = {o.effective_date: o for o in d_right.overrides}
    added_ovs = tuple(
        sorted(
            d
            for d in right_ov_dates
            if d not in left_ov_dates or right_ov_dates[d] != left_ov_dates[d]
        )
    )
    removed_ovs = tuple(sorted(d for d in left_ov_dates if d not in right_ov_dates))

    changed_bdays: list[date] = []
    if evaluation_year is not None:
        year_range = DateRange(
            date(evaluation_year, 1, 1), date(evaluation_year + 1, 1, 1)
        )
        for d in year_range.iter_dates():
            in_left = d >= d_left.valid_from and (
                d_left.valid_to is None or d <= d_left.valid_to
            )
            in_right = d >= d_right.valid_from and (
                d_right.valid_to is None or d <= d_right.valid_to
            )
            if (
                in_left
                and in_right
                and d_left.is_business_day(d) != d_right.is_business_day(d)
            ):
                changed_bdays.append(d)

    return CalendarVersionDiff(
        calendar_id=d_left.calendar_id,
        from_version=d_left.version,
        to_version=d_right.version,
        hash_changed=d_left.definition_hash() != d_right.definition_hash(),
        timezone_changed=d_left.timezone != d_right.timezone,
        weekmask_changed=d_left.weekmask != d_right.weekmask,
        added_holiday_rules=added_hr,
        removed_holiday_rules=removed_hr,
        added_sessions=added_sess,
        removed_sessions=removed_sess,
        added_override_dates=added_ovs,
        removed_override_dates=removed_ovs,
        changed_business_days=tuple(changed_bdays),
    )


def list_amendments(
    source: CalendarVersionHistory
    | Iterable[VersionedCalendarRecord | CalendarVersion],
    *,
    since: datetime | UTCTimestamp | str | None = None,
    until: datetime | UTCTimestamp | str | None = None,
    effective_range: DateRange | None = None,
    calendar_id: str | None = None,
) -> tuple[VersionedCalendarRecord | CalendarVersion, ...]:
    """List historical versions/amendments chronologically without mutating history."""
    since_dt = _coerce_utc_dt(since, "since") if since is not None else None
    until_dt = _coerce_utc_dt(until, "until") if until is not None else None
    if since_dt is not None and until_dt is not None and since_dt > until_dt:
        raise InvalidCalendarError("list_amendments() requires since <= until.")
    if effective_range is not None:
        validate_date_range(effective_range)

    matched: list[VersionedCalendarRecord | CalendarVersion] = []
    for item in _extract_records(source, calendar_id=calendar_id):
        ver = _version_of(item)
        stamp = ver.published_at if ver.published_at is not None else ver.recorded_at
        if since_dt is not None and stamp < since_dt:
            continue
        if until_dt is not None and stamp > until_dt:
            continue
        if effective_range is not None and not effective_range.is_empty():
            last_inc = effective_range.end - timedelta(days=1)
            if (
                ver.effective_to is not None
                and ver.effective_to < effective_range.start
            ):
                continue
            if ver.effective_from > last_inc:
                continue
        matched.append(item)

    matched.sort(
        key=lambda x: (
            _version_of(x).recorded_at,
            _version_of(x).published_at or _version_of(x).recorded_at,
        )
    )
    return tuple(matched)


__all__ = (
    "CalendarVersion",
    "CalendarVersionDiff",
    "CalendarVersionHistory",
    "VersionConflict",
    "VersionedCalendarRecord",
    "compare_versions",
    "detect_version_conflicts",
    "get_effective_version",
    "get_published_version",
    "get_recorded_version",
    "get_version",
    "get_version_as_of",
    "list_amendments",
    "reconstruct_calendar",
    "reconstruct_calendar_as_of",
    "resolve_overrides",
    "verify_version_integrity",
)

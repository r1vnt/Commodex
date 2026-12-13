"""Lifecycle versioning, bi-temporal validity, and revision history tracking (Sections 26 & 29)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
import re

from ...core.calendar.types import UTCTimestamp
from ..specifications.identifiers import SpecificationVersion, _text
from .exceptions import LifecycleVersionError
from .queries.events import _compare_points
from .types import LifecycleRevision, TemporalPoint, _opt_text, _temporal_point, _utc_instant

__all__ = (
    "LIFECYCLE_SCHEMA_VERSION",
    "LifecycleVersion",
    "VersionedLifecycleRecord",
    "resolve_version_as_of",
    "next_lifecycle_revision",
)

LIFECYCLE_SCHEMA_VERSION = "1.0.0"
_SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:[-+][A-Za-z0-9._-]+)?$")


@dataclass(frozen=True, slots=True)
class LifecycleVersion:
    """Explicit version metadata separating lifecycle, specification, calendar, and schema versions."""

    version: str
    schema_version: str = LIFECYCLE_SCHEMA_VERSION
    specification_version: SpecificationVersion | None = None
    calendar_version: str | None = None
    convention_version: str | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    known_from: UTCTimestamp | None = None
    reason: str | None = None

    def __post_init__(self) -> None:
        v = _text(self.version, "version")
        object.__setattr__(self, "version", v)
        sv = _text(self.schema_version, "schema_version")
        if not _SEMVER_RE.match(sv):
            raise LifecycleVersionError(f"Invalid schema_version {sv!r}; expected semver")
        object.__setattr__(self, "schema_version", sv)
        if self.specification_version is not None:
            object.__setattr__(
                self, "specification_version", SpecificationVersion(self.specification_version)
            )
        object.__setattr__(
            self, "calendar_version", _opt_text(self.calendar_version, "calendar_version")
        )
        object.__setattr__(
            self, "convention_version", _opt_text(self.convention_version, "convention_version")
        )
        if self.effective_from is not None and type(self.effective_from) is not date:
            raise TypeError("effective_from must be an exact date")
        if self.effective_to is not None and type(self.effective_to) is not date:
            raise TypeError("effective_to must be an exact date")
        if (
            self.effective_from is not None
            and self.effective_to is not None
            and self.effective_from > self.effective_to
        ):
            raise LifecycleVersionError("effective_from cannot follow effective_to")
        object.__setattr__(self, "known_from", _utc_instant(self.known_from, "known_from"))
        object.__setattr__(self, "reason", _opt_text(self.reason, "reason"))

    @property
    def is_semver(self) -> bool:
        return bool(_SEMVER_RE.match(self.version))

    def is_effective_at(
        self,
        effective_at: date | datetime | UTCTimestamp,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> bool:
        eff = _temporal_point(effective_at, "effective_at")
        assert eff is not None
        eff_day = eff if type(eff) is date else eff.value.date()
        if self.effective_from is not None and eff_day < self.effective_from:
            return False
        if self.effective_to is not None and eff_day > self.effective_to:
            return False
        if as_of is not None and self.known_from is not None:
            known_cutoff = _temporal_point(as_of, "as_of")
            assert known_cutoff is not None
            if _compare_points(self.known_from, known_cutoff) > 0:
                return False
        return True


@dataclass(frozen=True, slots=True, kw_only=True)
class VersionedLifecycleRecord:
    """Pairs an immutable lifecycle object with its explicit :class:`LifecycleVersion`."""

    version: LifecycleVersion
    payload: object
    revisions: tuple[LifecycleRevision, ...] = field(default_factory=tuple)


def resolve_version_as_of(
    versions: Iterable[VersionedLifecycleRecord],
    *,
    effective_at: date | datetime | UTCTimestamp,
    as_of: date | datetime | UTCTimestamp | None = None,
) -> VersionedLifecycleRecord:
    """Resolve the latest version valid at ``effective_at`` and known by ``as_of`` (no future leakage)."""
    eligible = [
        rec for rec in versions if rec.version.is_effective_at(effective_at, as_of=as_of)
    ]
    if not eligible:
        raise LifecycleVersionError(
            f"No lifecycle version found valid at {effective_at!r} (as_of={as_of!r})"
        )
    # Prefer latest known_from, then latest effective_from, then list order
    eligible.sort(
        key=lambda r: (
            r.version.known_from.value if r.version.known_from is not None else datetime.min,
            r.version.effective_from or date.min,
            r.version.version,
        )
    )
    return eligible[-1]


def next_lifecycle_revision(
    *,
    revision_id: str,
    lifecycle_id: str,
    previous_version: int,
    revised_at: datetime | UTCTimestamp,
    reason: str,
    affected_event_ids: Iterable[str] = (),
    author: str | None = None,
) -> LifecycleRevision:
    """Create the next monotonically numbered :class:`LifecycleRevision`."""
    if previous_version < 0:
        raise LifecycleVersionError("previous_version cannot be negative")
    return LifecycleRevision(
        revision_id=revision_id,
        lifecycle_id=lifecycle_id,
        version=previous_version + 1,
        revised_at=revised_at,  # type: ignore[arg-type]
        reason=reason,
        affected_event_ids=tuple(affected_event_ids),  # type: ignore[arg-type]
        author=author,
    )

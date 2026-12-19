"""Append-only instrument definitions with separate effective and knowledge times.

Version labels are opaque. A successor cuts its predecessor's validity at the
successor's effective date, but only for readers who know about the successor.
No operation consults a clock, a market feed or a global version store.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields, is_dataclass, replace
from datetime import date
from enum import StrEnum
from threading import RLock
from types import MappingProxyType

from ... import __version__
from ...core.calendar.lifecycle.types import content_hash
from ...core.calendar.provenance import freeze_audit_value
from ...core.calendar.types import UTCTimestamp
from ..specifications.identifiers import InstrumentId, _text
from ..specifications.versioning import _effective_contains, _periods_overlap
from .base import BaseInstrument
from .context import InstrumentContext, InstrumentVersion
from .dependencies import get_direct_dependencies
from .exceptions import InstrumentIdentityConflictError, InstrumentVersionError, _chain_errors
from .identifiers import create_revision_id
from .metadata import known_from
from .references import ReferenceType, get_reference_category, get_reference_target, pin_reference
from .serialisation import SCHEMA_VERSION, from_snapshot, to_dict, to_snapshot
from .types import (
    FORBIDDEN_INSTRUMENT_ATTRIBUTES, InstrumentDependency, InstrumentFingerprint,
    InstrumentMetadata, InstrumentRevision, InstrumentSnapshot, UnderlyingReference,
    _coerce_date, _coerce_utc,
)

__all__ = (
    "InstrumentVersionStore", "InstrumentVersionRecord", "RevisionKind",
    "create_instrument_version", "get_instrument_version", "list_instrument_versions",
    "resolve_effective_version", "resolve_version_as_of", "revise_instrument",
    "supersede_instrument_version", "compare_instrument_versions", "get_instrument_changes",
    "pin_dependencies", "create_instrument_snapshot", "restore_instrument_snapshot",
)


class RevisionKind(StrEnum):
    METADATA = "metadata"
    IDENTIFIER_MAPPING = "identifier_mapping"
    ECONOMIC_DEFINITION = "economic_definition"
    CONTRACTUAL_AMENDMENT = "contractual_amendment"
    NOVATION = "novation"
    DEPENDENCY = "dependency"


_RUNTIME = FORBIDDEN_INSTRUMENT_ATTRIBUTES | {
    "benchmark_observation", "benchmark_observations", "observation_value", "observed_value", "observed_price",
    "current_price", "market_data", "live_price",
}


def _kind(path):
    if path.startswith(("external_identifiers", "metadata.external_identifiers", "metadata.external_references")):
        return RevisionKind.IDENTIFIER_MAPPING
    if path.startswith("metadata"):
        return RevisionKind.METADATA
    if path.startswith(("terms.parties", "contract_id")):
        return RevisionKind.NOVATION
    if path.startswith(("terms.pricing.fixed_price", "terms.maturity_date", "terms.lifecycle.maturity_date",
                        "terms.effective_date", "terms.delivery.delivery_end", "terms.payment")):
        return RevisionKind.CONTRACTUAL_AMENDMENT
    if path.startswith(("dependencies", "specification_reference", "lifecycle_reference")) or path.endswith(".version"):
        return RevisionKind.DEPENDENCY
    return RevisionKind.ECONOMIC_DEFINITION


def _diff(before, after, path=""):
    if before == after:
        return
    if path in {"metadata", "terms.pricing", "terms.lifecycle"}:
        before, after = before or {}, after or {}
    if isinstance(before, Mapping) and isinstance(after, Mapping) and "__type__" not in before:
        for key in sorted(before.keys() | after.keys()):
            if key == "__term_type__":
                continue
            child = f"{path}.{key}" if path else key
            if key in before and key in after:
                yield from _diff(before[key], after[key], child)
            else:
                yield child, before.get(key), after.get(key)
    elif isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        for i, (left, right) in enumerate(zip(before, after)):
            yield from _diff(left, right, f"{path}[{i}]")
    else:
        yield path, before, after


def _definition(value):
    return value.instrument if isinstance(value, InstrumentVersionRecord) else value


def get_instrument_changes(before, after) -> Mapping:
    """Return immutable field changes excluding the root version label."""
    left, right = to_dict(_definition(before)), to_dict(_definition(after))
    if left["instrument_id"] != right["instrument_id"]:
        raise InstrumentVersionError("Cannot compare revisions of different instrument identities")
    left.pop("version")
    right.pop("version")
    return freeze_audit_value({
        path: {"kind": _kind(path).value, "before": old, "after": new}
        for path, old, new in _diff(left, right)
    })


def _fingerprint(item):
    return InstrumentFingerprint(
        instrument_id=item.instrument_id, version=item.version, digest=item.fingerprint(),
    )


def compare_instrument_versions(before, after, *, effective_date=None, recorded_at=None,
                                reason="") -> InstrumentRevision:
    """Build an audit record without writing to a store."""
    previous, current = _definition(before), _definition(after)
    if isinstance(after, InstrumentVersionRecord):
        effective_date = effective_date or after.effective_from
        recorded_at = recorded_at or after.recorded_at
        reason = reason or after.revision.reason
    return InstrumentRevision(
        revision_id=create_revision_id(current.instrument_id, current.version),
        instrument_id=current.instrument_id,
        from_version=previous.version if previous is not None else None,
        to_version=current.version, effective_date=effective_date, recorded_at=recorded_at,
        previous_fingerprint=_fingerprint(previous) if previous is not None else None,
        new_fingerprint=_fingerprint(current), reason=reason,
        changes=get_instrument_changes(previous, current) if previous is not None else {},
    )


def _reject_runtime(value):
    if isinstance(value, Mapping):
        for key, child in value.items():
            if str(key).strip().lower() in _RUNTIME:
                raise InstrumentVersionError(f"Runtime update {key!r} does not revise an instrument")
            _reject_runtime(child)
    elif isinstance(value, (tuple, list)):
        for child in value:
            _reject_runtime(child)


def revise_instrument(instrument, new_version: str, **changes) -> BaseInstrument:
    """Copy a definition using typed field replacements. Registration is explicit."""
    original = _definition(instrument)
    label = InstrumentVersion(new_version)
    if label == original.version or {"instrument_id", "version"} & changes.keys():
        raise InstrumentVersionError("A revision needs a distinct version and unchanged instrument ID")
    _reject_runtime(changes)
    updated = replace(original, version=label, **changes)
    _reject_runtime(to_dict(updated))
    if not get_instrument_changes(original, updated):
        raise InstrumentVersionError("A new label alone is not a definition change")
    return updated


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentVersionRecord:
    instrument: BaseInstrument
    revision: InstrumentRevision
    effective_to: date | None
    published_at: UTCTimestamp | None
    contract_revision: str | None
    provider_version: str | None
    package_version: str = __version__
    schema_version: str = SCHEMA_VERSION

    @property
    def instrument_id(self):
        return self.instrument.instrument_id

    @property
    def version(self):
        return self.instrument.version

    @property
    def specification_version(self):
        return self.instrument.specification_reference.version

    @property
    def lifecycle_version(self):
        ref = self.instrument.lifecycle_reference or getattr(self.instrument.terms.lifecycle, "lifecycle_reference", None)
        return ref.version if ref else None

    @property
    def calendar_versions(self):
        return self._versions("calendar")

    @property
    def convention_versions(self):
        return self._versions("convention")

    @property
    def effective_from(self):
        return self.revision.effective_date

    @property
    def recorded_at(self):
        return self.revision.recorded_at

    @property
    def supersedes(self):
        return self.revision.from_version

    @property
    def dependency_versions(self):
        return self._versions()

    def _versions(self, category=None):
        result = {}
        for dep in get_direct_dependencies(self.instrument):
            if category and dep.dependency_type != category:
                continue
            key = dep.target_id if category else f"{dep.dependency_type}:{dep.target_id}"
            if result.get(key) is not None and dep.version not in (None, result[key]):
                raise InstrumentVersionError(f"Conflicting versions for {key}")
            result[key] = dep.version or result.get(key)
        return MappingProxyType(result)

    @property
    def known_at(self):
        metadata = self.instrument.metadata
        evidence = known_from(metadata) if metadata else None
        return max(t.value for t in (self.published_at, self.recorded_at, evidence) if t is not None)


def _periods(history):
    """Project visible supersessions without mutating historical records."""
    successors = {r.supersedes: r for r in history if r.supersedes is not None}
    for record in history:
        successor = successors.get(record.version)
        end = record.effective_to
        if successor is not None:
            end = successor.effective_from
            if end is None or end == record.effective_from:
                continue
        yield record, end


class InstrumentVersionStore:
    """Caller-owned, thread-safe history. Entries remain accessible after replacement."""

    def __init__(self):
        self._history: dict[InstrumentId, tuple[InstrumentVersionRecord, ...]] = {}
        self._lock = RLock()

    def list_versions(self, instrument_id):
        with self._lock:
            return self._history.get(InstrumentId(instrument_id), ())

    def get_version(self, instrument_id, version):
        for entry in self.list_versions(instrument_id):
            if entry.version == version:
                return entry
        raise InstrumentVersionError(f"Unknown instrument version {instrument_id!r} / {version!r}")

    def register_version(self, instrument, *, recorded_at=None, effective_from=None, effective_to=None,
                         published_at=None, supersedes=None, reason="", contract_revision=None,
                         provider_version=None):
        if not isinstance(instrument, BaseInstrument):
            raise TypeError("Expected a BaseInstrument")
        metadata = instrument.metadata
        if metadata:
            if recorded_at is None:
                recorded_at = metadata.recorded_at
            if published_at is None:
                published_at = metadata.published_at
            if effective_from is None:
                effective_from = metadata.effective_from
            if effective_to is None:
                effective_to = metadata.effective_to
            if provider_version is None:
                provider_version = metadata.provider_version
            elif metadata.provider_version and provider_version != metadata.provider_version:
                raise InstrumentVersionError("Provider version conflicts with instrument metadata")
        recorded = _coerce_utc(recorded_at, "recorded_at")
        if recorded is None:
            raise InstrumentVersionError("An explicit knowledge timestamp is required")
        published = _coerce_utc(published_at, "published_at")
        start = _coerce_date(effective_from, "effective_from")
        end = _coerce_date(effective_to, "effective_to")
        _reject_runtime(to_dict(instrument))
        with self._lock:
            key = instrument.instrument_id
            history = self.list_versions(key)
            existing = next((entry for entry in history if entry.version == instrument.version), None)
            if existing is not None:
                if existing.instrument.fingerprint() != instrument.fingerprint():
                    raise InstrumentIdentityConflictError(f"Conflicting definition for {key!r} version {instrument.version!r}")
                raise InstrumentVersionError(f"Duplicate version {instrument.version!r} for {key!r}")
            prior = self.get_version(key, supersedes) if supersedes is not None else None
            if prior:
                if any(entry.supersedes == prior.version for entry in history):
                    raise InstrumentVersionError("Version already superseded")
                start = start if start is not None else prior.effective_from
                end = end if end is not None else prior.effective_to
                if start is not None and not _effective_contains(prior.effective_from, prior.effective_to, start):
                    raise InstrumentVersionError("Successor must start within the predecessor period")
                if contract_revision is None:
                    contract_revision = prior.contract_revision
                if provider_version is None and getattr(metadata, "provider_id", None) == getattr(
                    prior.instrument.metadata, "provider_id", None
                ):
                    provider_version = prior.provider_version
            if start is not None and end is not None and end <= start:
                raise InstrumentVersionError("Effective period must be nonempty")
            revision = compare_instrument_versions(
                prior, instrument, effective_date=start, recorded_at=recorded, reason=reason,
            )
            if prior and not revision.changes:
                raise InstrumentVersionError("Supersession requires a definition change")
            entry = InstrumentVersionRecord(
                instrument=instrument, revision=revision, effective_to=end, published_at=published,
                contract_revision=_text(contract_revision, "contract_revision") if contract_revision is not None else None,
                provider_version=_text(provider_version, "provider_version") if provider_version is not None else None,
            )
            if prior and (entry.known_at < prior.known_at or recorded.value < prior.recorded_at.value):
                raise InstrumentVersionError("Supersession cannot predate its predecessor's knowledge time")
            # Check the timeline at ingestion too. A later correction could have
            # shortened a period that still overlapped when this record became known.
            visible = tuple(r for r in history if r.known_at <= entry.known_at)
            for timeline in ((history,) if len(visible) == len(history) else (visible, history)):
                for other, stop in _periods(timeline):
                    if other is not prior and _periods_overlap(other.effective_from, stop, start, end):
                        raise InstrumentVersionError(f"Effective period overlaps version {other.version!r}")
            self._history[key] = (*history, entry)
            return entry

    def resolve(self, instrument_id, *, version=None, effective_date=None, as_of=None):
        """Implement the existing offline instrument resolver protocol."""
        if version is not None:
            entry = self.get_version(instrument_id, version)
            if as_of is not None and entry.known_at > _coerce_utc(as_of, "as_of").value:
                raise InstrumentVersionError("Pinned version was not yet known")
            if effective_date is not None:
                active = resolve_effective_version(self, instrument_id, effective_date, as_of=as_of)
                if active.version != version:
                    raise InstrumentVersionError("Pinned version was not effective on the requested date")
            return entry.instrument
        if effective_date is None:
            raise InstrumentVersionError("Resolution requires a version or effective date")
        return resolve_effective_version(self, instrument_id, effective_date, as_of=as_of).instrument


def create_instrument_version(store, instrument, **kwargs) -> InstrumentVersionRecord:
    return store.register_version(instrument, **kwargs)


def get_instrument_version(store, instrument_id, version) -> InstrumentVersionRecord:
    return store.get_version(instrument_id, version)


def list_instrument_versions(store, instrument_id) -> tuple[InstrumentVersionRecord, ...]:
    return store.list_versions(instrument_id)


def supersede_instrument_version(store, old_version, instrument, **kwargs) -> InstrumentVersionRecord:
    return store.register_version(instrument, supersedes=old_version, **kwargs)


def resolve_effective_version(store, instrument_id, effective_date, *, as_of=None) -> InstrumentVersionRecord:
    context = InstrumentContext(effective_date=effective_date, as_of=as_of)
    if context.effective_date is None:
        raise InstrumentVersionError("An effective date is required")
    visible = [entry for entry in store.list_versions(instrument_id)
               if context.is_known_at_cutoff(recorded_at=entry.known_at)]
    matches = [entry for entry, end in _periods(visible)
               if _effective_contains(entry.effective_from, end, context.effective_date)]
    if len(matches) != 1:
        raise InstrumentVersionError(f"Expected one effective version for {instrument_id!r}, found {len(matches)}")
    return matches[0]


def resolve_version_as_of(store, instrument_id, effective_date, as_of) -> InstrumentVersionRecord:
    if as_of is None:
        raise InstrumentVersionError("Historical resolution requires as_of")
    return resolve_effective_version(store, instrument_id, effective_date, as_of=as_of)


def _dependency_key(value):
    if isinstance(value, InstrumentDependency):
        return value.dependency_type, value.target_id
    if isinstance(value, UnderlyingReference):
        if value.instrument_id:
            return "instrument", str(value.instrument_id)
        if value.benchmark_id:
            return "benchmark", value.benchmark_id
    if isinstance(value, ReferenceType) and hasattr(value, "version"):
        return get_reference_category(value), get_reference_target(value)
    return None


@_chain_errors(InstrumentVersionError)
def pin_dependencies(instrument, versions: Mapping[str, str]) -> BaseInstrument:
    """Pin by 'category:id' or an unambiguous target ID. Existing pins cannot drift."""
    pins = {_text(k, "dependency"): _text(v, "version") for k, v in versions.items()}
    used = {}

    def visit(value):
        if isinstance(value, tuple):
            children = tuple(visit(child) for child in value)
            return value if all(a is b for a, b in zip(value, children)) else children
        if not is_dataclass(value) or isinstance(value, type):
            return value
        key = _dependency_key(value)
        if key:
            kind, target = key
            qualified = f"{kind}:{target}"
            requested = qualified if qualified in pins else target
            if requested in pins:
                if used.setdefault(requested, qualified) != qualified:
                    raise InstrumentVersionError(f"Ambiguous pin {requested!r}, use category:id")
                version = pins[requested]
                if value.version is not None and value.version != version:
                    raise InstrumentVersionError(f"Conflicting pin for {qualified!r}")
                if isinstance(value, InstrumentDependency):
                    value = replace(value, version=version)
                else:
                    value = pin_reference(value, version)
        if not isinstance(value, BaseInstrument) and not type(value).__module__.startswith(__package__ + "."):
            return value
        updates = {}
        for field in fields(value):
            if field.init:
                child = getattr(value, field.name)
                pinned = visit(child)
                if pinned is not child:
                    updates[field.name] = pinned
        return replace(value, **updates) if updates else value

    result = visit(_definition(instrument))
    missing = pins.keys() - used.keys()
    if missing:
        raise InstrumentVersionError(f"Unknown or unversionable dependencies: {sorted(missing)}")
    return result


def create_instrument_snapshot(instrument, *, as_of, effective_date=None, instrument_id=None, versions=None,
                               snapshot_id=None, captured_at=None) -> InstrumentSnapshot:
    """Freeze a selected definition, its dependency labels and source versions."""
    cutoff = _coerce_utc(as_of, "as_of")
    if cutoff is None:
        raise InstrumentVersionError("Snapshot requires an explicit knowledge timestamp")
    day = _coerce_date(effective_date, "effective_date")
    if isinstance(instrument, InstrumentVersionStore):
        if instrument_id is None or day is None:
            raise InstrumentVersionError("Store snapshots require instrument_id and effective_date")
        instrument = resolve_version_as_of(instrument, instrument_id, day, cutoff)
    if instrument_id is not None and instrument.instrument_id != instrument_id:
        raise InstrumentVersionError("Snapshot instrument identity mismatch")
    entry = instrument if isinstance(instrument, InstrumentVersionRecord) else None
    if entry:
        if entry.known_at > cutoff.value:
            raise InstrumentVersionError("Version was not yet known at the snapshot cutoff")
        day = day or entry.effective_from
        if day is not None and not _effective_contains(entry.effective_from, entry.effective_to, day):
            raise InstrumentVersionError("Version outside its declared effective period")
    item = pin_dependencies(instrument, versions) if versions else _definition(instrument)
    source = {
        "package_version": entry.package_version if entry else __version__,
        "schema_version": SCHEMA_VERSION,
        "contract_revision": entry.contract_revision if entry else None,
        "provider_version": entry.provider_version if entry else getattr(item.metadata, "provider_version", None),
        "revision_id": entry.revision.revision_id if entry else None,
        "recorded_at": entry.recorded_at.isoformat() if entry else None,
        "published_at": entry.published_at.isoformat() if entry and entry.published_at else None,
        "dependencies": tuple((d.dependency_type, d.target_id, d.version) for d in get_direct_dependencies(item)),
    }
    metadata = InstrumentMetadata(
        provider_id=getattr(item.metadata, "provider_id", None),
        provider_version=source["provider_version"], attributes=source,
    )
    return to_snapshot(
        item, as_of=cutoff, effective_date=day, captured_at=captured_at, metadata=metadata,
        snapshot_id=snapshot_id or content_hash({
            "definition": item.fingerprint(), "as_of": cutoff, "effective_date": day, "source": source,
        }),
    )


def restore_instrument_snapshot(snapshot: InstrumentSnapshot) -> BaseInstrument:
    """Verify the retained payload and reconstruct it without consulting current providers."""
    return from_snapshot(snapshot)

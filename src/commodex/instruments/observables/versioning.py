"""Definition validity and append-only observation revision operations."""

from dataclasses import replace

from .corrections.revision_chain import RevisionChain, get_revision_chain
from .exceptions import ObservationRevisionError, ObservableDefinitionError, _boundary
from .history.temporal import get_observation_as_of, get_observation_history, get_observation_revision
from .registry import ObservableRegistry
from .resolution import _known
from .types import Observation, ObservationRevision, ObservationStatus


@_boundary(ObservableDefinitionError)
def resolve_definition_version(definitions, observable_id, **options):
    registry = definitions if isinstance(definitions, ObservableRegistry) else ObservableRegistry(definitions)
    return registry.resolve_definition_version(observable_id, **options)


@_boundary(ObservableDefinitionError)
def list_definition_versions(definitions, observable_id):
    registry = definitions if isinstance(definitions, ObservableRegistry) else ObservableRegistry(definitions)
    return tuple(d for d in registry.list_observables() if d.observable_id == observable_id)


@_boundary(ObservationRevisionError)
def revise_observation(original, *, observation_id, revision_id, recorded_at,
                       status=ObservationStatus.CORRECTED, **changes):
    """Create a new record. New publication and receipt timestamps must be supplied separately."""
    if not isinstance(original, Observation):
        raise TypeError("Expected an Observation")
    if {"observable_reference", "observation_key", "supersedes_id"} & changes.keys():
        raise ValueError("A revision cannot change the observable, key or parent")
    if revision_id == original.revision_id or not revision_id:
        raise ValueError("A new revision ID is required")
    updates = dict(published_at=None, available_at=None, received_at=None, revised_at=None)
    updates["source_timezones"] = {k: v for k, v in original.source_timezones.items()
                                   if k not in updates and k not in changes and k != "recorded_at"}
    updates.update(changes)
    revised = replace(original, observation_id=observation_id, revision_id=revision_id, status=status,
                      supersedes_id=original.observation_id, recorded_at=recorded_at, **updates)
    if revised.recorded_at is None or (_known(original) and revised.recorded_at < _known(original)):
        raise ValueError("Revision recording time must follow the original knowledge time")
    return revised


@_boundary(ObservationRevisionError)
def revision_link(record, *, reason=None):
    zones = {k: v for k, v in record.source_timezones.items() if k == "recorded_at"}
    return ObservationRevision(revision_id=record.revision_id, observation_id=record.observation_id,
                               supersedes_id=record.supersedes_id, recorded_at=record.recorded_at,
                               source_timezones=zones, reason=reason)


@_boundary(ObservationRevisionError)
def append_revision(history, record):
    """Extend a complete, linear chain without modifying the supplied records."""
    items = (*history, record)
    seen, revisions = set(), set()
    previous = None
    for item in items:
        if item.observation_id in seen or (item.revision_id and item.revision_id in revisions):
            raise ValueError("Duplicate observation or revision ID")
        if item.supersedes_id != (previous.observation_id if previous else None):
            raise ValueError("Broken supersession chain")
        if previous:
            if (previous.observable_reference.to_dict() != item.observable_reference.to_dict()
                    or previous.observation_key != item.observation_key):
                raise ValueError("Revision belongs to a different series or key")
            if not item.revision_id or not item.recorded_at:
                raise ValueError("Missing revision identity or knowledge time")
            if _known(previous) and item.recorded_at < _known(previous):
                raise ValueError("Nonchronological revision")
        seen.add(item.observation_id)
        revisions.add(item.revision_id)
        previous = item
    return items


@_boundary(ObservationRevisionError)
def resolve_observation_revision(records, *, as_of, **options):
    """Filter all supplied knowledge clocks before applying the shared revision policy."""
    from ...core.calendar.types import UTCTimestamp
    cutoff = as_of.value if isinstance(as_of, UTCTimestamp) else UTCTimestamp(as_of).value
    eligible = []
    for record in records:
        if not isinstance(record, Observation):
            raise TypeError("Expected a supplied observation")
        known = _known(record)
        if known is None or known > cutoff:
            continue
        if options.get("key") not in (None, record.observation_key):
            continue
        if options.get("observable_id") not in (None, record.observable_id):
            continue
        if eligible and (record.observation_key != eligible[0].observation_key
                         or record.observable_id != eligible[0].observable_id):
            raise ValueError("Select one observable and observation key before resolving revisions")
        eligible.append(record)
    withdrawn = {r.supersedes_id for r in eligible if r.status is ObservationStatus.WITHDRAWN}
    return get_observation_as_of(
        (r for r in eligible if r.observation_id not in withdrawn), as_of=cutoff, **options,
    )


__all__ = (
    "RevisionChain", "get_revision_chain", "get_observation_as_of", "get_observation_history",
    "get_observation_revision", "resolve_definition_version", "list_definition_versions",
    "revise_observation", "revision_link", "append_revision", "resolve_observation_revision",
)

"""Versioned SHA-256 identities. Record identity includes revision and audit fields.

Economic value identity includes observable/version, contractual key, methodology,
payload and denomination. Retrieval clocks, provenance, publication state and
record IDs are excluded recursively, including observations inside price paths.
"""
from __future__ import annotations

from dataclasses import replace
from hashlib import sha256

from . import types as t
from .derived.types import DerivedObservableDefinition, DerivedObservation
from .exceptions import ObservationSnapshotError, ObservableSerialisationError
from .serialisation import to_bytes
from .snapshots.fingerprints import verify_snapshot_fingerprints
from .snapshots.snapshot import ObservationSnapshot as SealedSnapshot

CANONICALISATION_VERSION = "1"


def _digest(domain, value):
    prefix = f"commodex.observables/{CANONICALISATION_VERSION}/{domain}\0".encode()
    return t.ObservationFingerprint(digest=sha256(prefix + to_bytes(value)).hexdigest(),
                                    canonicalisation_version=CANONICALISATION_VERSION)


def _economic_reference(ref):
    return t.ObservableReference(
        observable_id=ref.observation_id, observation_type=ref.observation_type,
        version=ref.version, benchmark_id=ref.benchmark_id, unit=ref.unit,
        currency=ref.currency, calendar_id=ref.calendar_id,
    )


def _payload(value):
    if value is None:
        return None
    if value.value_type is t.ObservationValueType.TIME_SERIES:
        return replace(value, value=_economic_series(value.value))
    if value.value_type is t.ObservationValueType.RECORD:
        return replace(value, value={k: _payload(v) for k, v in value.value.items()})
    return value


def _economic(record, index=0):
    return t.Observation(
        observation_id=str(index), observable_reference=_economic_reference(record.observable_reference),
        observation_key=record.observation_key, value=_payload(record.value),
        availability=record.availability, methodology_reference=record.methodology_reference,
        origin=record.origin, perspective=record.perspective,
    )


def _economic_series(series):
    return t.ObservationSeries(
        observable_reference=_economic_reference(series.observable_reference),
        observations=tuple(_economic(item, i) for i, item in enumerate(series.observations)),
    )


def fingerprint_definition(definition):
    if not isinstance(definition, (t.ObservableDefinition, DerivedObservableDefinition)):
        raise TypeError("Expected an observable definition")
    return _digest("definition", definition)


def fingerprint_observation_value(observation):
    return _digest("economic", _economic(observation))


def fingerprint_revision(record):
    if not isinstance(record, (t.ObservationRevision, t.Observation)):
        raise TypeError("Expected an observation or revision link")
    return _digest("revision", record)


def fingerprint_series(series, *, include_revisions=False):
    if include_revisions:
        return _digest("series-records", series)
    return _digest("series-economic", _economic_series(series))


def fingerprint_derived_observation(observation):
    if not isinstance(observation, DerivedObservation):
        raise TypeError("A derived observation with input provenance is required")
    # The stored provenance hash is itself derived. Hash the actual formula, inputs and parameters.
    return _digest("derived", replace(observation, provenance=replace(observation.provenance, fingerprint="")))


def fingerprint_snapshot(snapshot):
    if isinstance(snapshot, SealedSnapshot):
        if not verify_snapshot_fingerprints(snapshot):
            raise ObservationSnapshotError("Snapshot fingerprint mismatch")
        return t.ObservationFingerprint(digest=snapshot.root_fingerprint)
    return _digest("snapshot", replace(
        snapshot, fingerprint=None,
        observations=tuple(sorted(snapshot.observations, key=lambda o: o.observation_id)),
        definitions=tuple(sorted(snapshot.definitions, key=lambda d: (d.observable_id, d.version or ""))),
    ))


def fingerprint(value):
    if isinstance(value, (t.ObservableDefinition, DerivedObservableDefinition)):
        return fingerprint_definition(value)
    if isinstance(value, t.Observation):
        return fingerprint_observation_value(value)
    if isinstance(value, t.ObservationRevision):
        return fingerprint_revision(value)
    if isinstance(value, t.ObservationSeries):
        return fingerprint_series(value)
    if isinstance(value, DerivedObservation):
        return fingerprint_derived_observation(value)
    if isinstance(value, (t.ObservationSnapshot, SealedSnapshot)):
        return fingerprint_snapshot(value)
    raise ObservableSerialisationError(f"No fingerprint definition for {type(value).__name__}")


fingerprint_observable_definition = fingerprint_definition
fingerprint_observation = fingerprint_observation_value
fingerprint_observation_revision = fingerprint_revision
fingerprint_observation_series = fingerprint_series


class ObservationFingerprinter:
    fingerprint = staticmethod(fingerprint)

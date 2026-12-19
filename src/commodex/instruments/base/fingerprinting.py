"""Versioned SHA-256 content identities for instrument definitions.

Canonicalisation v1 uses the existing canonical JSON codecs. Mapping keys,
capabilities, tags, dependency declarations, calendar and convention references
are unordered. Other sequences (including legs, children, components and
weights) retain their order. Reserved runtime fields are excluded recursively.
Observation *requirements*, fixed prices and contractual reference prices stay.

Definition hashes include the whole versioned wire definition under these rules.
Economic hashes omit local identity, version, aliases, descriptive metadata,
term provenance, revision history and replacement lineage. Explicit dependency
targets and versions, parties, roles, contractual dates, component structure and
opaque formula parameters remain significant. Economic Decimal scale and signed
zero are immaterial. No unit conversion, formula evaluation or algebraic
equivalence is inferred.

Snapshot hashes identify the definition, knowledge/effective times and recorded
environment, excluding capture time, snapshot ID and the redundant payload
checksum. They are distinct from the wire checksums used for storage integrity.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from decimal import Decimal
from hashlib import sha256
from hmac import compare_digest

from . import serialisation as wire
from .contract import InstrumentContract
from .dependencies import DependencyResolutionReport, get_dependencies, resolve_dependencies
from .exceptions import InstrumentDependencyError, MissingInstrumentDependencyError
from .types import (
    InstrumentFingerprint, InstrumentLeg, InstrumentMetadata, InstrumentSnapshot, InstrumentTerms,
)
from .versioning import _RUNTIME

__all__ = (
    "CANONICALISATION_VERSION", "InstrumentFingerprint", "fingerprint_instrument",
    "fingerprint_terms", "fingerprint_legs", "fingerprint_economic_definition",
    "fingerprint_dependencies", "fingerprint_snapshot", "fingerprint_metadata",
    "compare_fingerprints", "is_economically_equivalent", "is_definition_equivalent",
)

CANONICALISATION_VERSION = "1"
_LOCAL_FIELDS = {
    "instrument_id", "contract_id", "product_id", "version", "external_identifiers",
    "metadata", "schema_version", "revisions", "replaces_contract_id", "definition_source",
}
_VOLATILE = _RUNTIME | {"observed_values", "market_observations", "market_observation", "live_observations"}


def _digest(kind, data, *, instrument_id=None, version=None):
    envelope = {
        "kind": kind, "canonicalisation_version": CANONICALISATION_VERSION, "content": data,
    }
    return InstrumentFingerprint(
        digest=sha256(wire.canonicalise(envelope).encode("utf-8")).hexdigest(),
        kind=kind, canonicalisation_version=CANONICALISATION_VERSION,
        instrument_id=instrument_id, version=version,
    )


def _number(text):
    # Decimal.normalize() can round under the caller's current decimal context.
    value = Decimal(text)
    if not value.is_finite():
        raise ValueError("Non-finite economic amount")
    if not value:
        return "0"
    sign, digits, exponent = value.as_tuple()
    significant = len(digits)
    while digits[significant - 1] == 0:
        significant -= 1
    return str(Decimal((sign, digits[:significant], exponent + len(digits) - significant)))


def _clean(value, economic=False):
    if isinstance(value, Mapping):
        if economic and value.get("__type__") == "decimal":
            return {"__type__": "decimal", "value": _number(value["value"])}
        return {key: _clean(child, economic) for key, child in value.items()
                if key.strip().lower() not in _VOLATILE}
    if isinstance(value, (list, tuple)):
        return [_clean(child, economic) for child in value]
    return value


def _ordered(items):
    return sorted(items, key=lambda item: wire.canonicalise({"item": item}))


def _terms(data, economic):
    if economic:
        data.pop("provenance", None)
        for requirement in data.get("observation_requirements", ()):
            requirement.pop("description", None)
    for name in ("calendar_references", "convention_references"):
        if name in data:
            data[name] = _ordered(data[name])
    return data


def _project(data, economic):
    # Only remove local identity at definition boundaries. A leg's referenced
    # instrument_id/version, for example, must never disappear during traversal.
    if economic:
        for name in _LOCAL_FIELDS:
            data.pop(name, None)
        for dep in data.get("dependencies", ()):
            dep.pop("description", None)
            dep.pop("dependency_id", None)
    if "dependencies" in data:
        data["dependencies"] = _ordered(data["dependencies"])
    if "terms" in data:
        _terms(data["terms"], economic)
    for component in data.get("components", ()):
        _project(component, economic)
    return data


def _definition(item, economic):
    if isinstance(item, InstrumentContract):
        data = item.to_dict(include_fingerprint=False)
    else:
        data = wire.serialise_instrument(item)
    return _project(_clean(data, economic), economic)


def fingerprint_instrument(instrument) -> InstrumentFingerprint:
    """Complete immutable definition, including its own IDs and version."""
    data = _definition(instrument, False)
    return _digest("definition", data, instrument_id=data.get("instrument_id"), version=data["version"])


def fingerprint_economic_definition(instrument) -> InstrumentFingerprint:
    """Contractual equivalence under the documented structural rules only."""
    return _digest("economic", _definition(instrument, True))


def fingerprint_terms(terms: InstrumentTerms) -> InstrumentFingerprint:
    """Economic terms including ordered legs, excluding term provenance."""
    data = wire.serialise_terms(terms)["payload"]
    return _digest("terms", _terms(_clean(data, True), True))


def fingerprint_legs(legs: Iterable[InstrumentLeg]) -> InstrumentFingerprint:
    """Include leg identifiers, direction, ratio, references and ordered children."""
    if isinstance(legs, (set, frozenset, Mapping)):
        raise TypeError("Leg order must be explicit")
    data = [wire.serialise_leg(leg)["payload"] for leg in legs]
    return _digest("legs", _clean(data, True))


def fingerprint_metadata(metadata: InstrumentMetadata) -> InstrumentFingerprint:
    """All recorded provenance and descriptive fields, excluding runtime data."""
    if not isinstance(metadata, InstrumentMetadata):
        raise TypeError("Expected InstrumentMetadata")
    return _digest("metadata", _clean(metadata.to_dict()))


def fingerprint_dependencies(target, *, context=None, providers=None, include_transitive=True) -> InstrumentFingerprint:
    """Hash unique (category, target ID, version) bindings, never provider objects.

    Supply a resolution report, an instrument with exact pins, or an instrument
    and providers. Unresolved mandatory versions fail closed. Unversioned live
    observation values are outside this identity.
    """
    if isinstance(target, DependencyResolutionReport):
        report = target
    elif providers is not None or context is not None:
        report = resolve_dependencies(target, context=context, providers=providers,
                                      include_transitive=include_transitive)
    else:
        report = None
    if report is not None:
        if report.incompatible:
            raise InstrumentDependencyError("Incompatible dependencies cannot establish a version fingerprint")
        bindings = [(r.dependency, r.resolved_version or r.dependency.version) for r in report.resolved]
        bindings.extend((r.dependency, None) for r in report.missing if r.dependency.required)
    else:
        bindings = [(dep, dep.version) for dep in get_dependencies(target, transitive=include_transitive)]

    versions = set()
    for dep, version in bindings:
        if version is None:
            if dep.required and dep.dependency_type != "observation":
                raise MissingInstrumentDependencyError(
                    f"Missing resolved version for {dep.dependency_type}:{dep.target_id}"
                )
            continue
        versions.add((dep.dependency_type, dep.target_id, str(version)))
    return _digest("dependencies", sorted(versions))


def fingerprint_snapshot(snapshot: InstrumentSnapshot) -> InstrumentFingerprint:
    """Verify the stored payload before hashing the captured resolution environment."""
    record = wire.to_dict(snapshot)["payload"]
    definition = record["payload"]
    definition.pop("fingerprint", None)
    metadata = _clean(record["metadata"])
    if metadata:
        attributes = metadata["attributes"]
        if isinstance(attributes.get("dependencies"), list):
            attributes["dependencies"] = _ordered(attributes["dependencies"])
    return _digest("snapshot", {
        "definition": _project(_clean(definition), False),
        "as_of": record["as_of"], "effective_date": record["effective_date"],
        "environment": metadata,
    }, instrument_id=snapshot.instrument_id, version=snapshot.version)


def compare_fingerprints(left: InstrumentFingerprint, right: InstrumentFingerprint) -> bool:
    """Compare like-for-like digests, including their domain and algorithm versions."""
    if not isinstance(left, InstrumentFingerprint) or not isinstance(right, InstrumentFingerprint):
        raise TypeError("Expected two InstrumentFingerprint values")
    return (left.kind == right.kind and left.algorithm == right.algorithm
            and left.canonicalisation_version == right.canonicalisation_version
            and left.schema_version == right.schema_version
            and compare_digest(left.digest, right.digest))


def is_economically_equivalent(left, right) -> bool:
    return compare_fingerprints(fingerprint_economic_definition(left), fingerprint_economic_definition(right))


def is_definition_equivalent(left, right) -> bool:
    return compare_fingerprints(fingerprint_instrument(left), fingerprint_instrument(right))

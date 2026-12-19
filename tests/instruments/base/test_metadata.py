"""Provenance, historical interpretation and backwards-compatible metadata."""

from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime, timezone

import pytest

from commodex.instruments.base.base import BaseInstrument
from commodex.instruments.base.context import InstrumentContext
from commodex.instruments.base.exceptions import InstrumentVersionError, InvalidInstrumentError
from commodex.instruments.base.metadata import (
    InstrumentMetadata, InstrumentSource, VerificationStatus, is_effective, is_known_as_of,
)
from commodex.instruments.base.normalisation import normalise_metadata
from commodex.instruments.base.serialisation import from_bytes, to_bytes
from commodex.instruments.base.types import InstrumentTerms
from commodex.instruments.base.validation import validate_instrument
from commodex.instruments.base.versioning import (
    InstrumentVersionStore, create_instrument_snapshot, get_instrument_changes, resolve_version_as_of,
)


def forward(metadata):
    return BaseInstrument(
        instrument_id="OTC.OIL", version="1", instrument_type="forward",
        specification_reference={"specification_id": "BILATERAL", "version": "1"},
        terms=InstrumentTerms(), metadata=metadata,
    )


def test_legacy_payload_and_default_status():
    historical = dict(source_type="internal", provider_id=None, description="Oil",
                      tags=["OTC"], external_references={"doc": "A"}, created_at=None, attributes={})
    metadata = InstrumentMetadata.from_dict(historical)
    assert metadata.verification_status is VerificationStatus.UNKNOWN
    assert metadata.to_dict() == historical
    assert not is_known_as_of(metadata, "2027-03-01T00:00:00Z")


def test_status_is_separate_from_contract_validity():
    metadata = InstrumentMetadata(source_type=InstrumentSource.USER_DEFINED,
                                  verification_status="user_defined", description="Bilateral OTC terms")
    assert validate_instrument(forward(metadata)).is_valid
    assert metadata.verification_status is VerificationStatus.USER_DEFINED
    assert replace(metadata, source_type="synthetic", verification_status="synthetic")
    assert InstrumentMetadata(provider_id="Vendor").verification_status is VerificationStatus.UNKNOWN


@pytest.mark.parametrize("fields", [
    {"verification_status": "independently_verified", "provider_id": "Vendor"},
    {"verification_status": "independently_verified", "verified_by": "Vendor",
     "provider_id": "vendor", "verification_reference": "report-1"},
    {"verification_status": "independently_verified", "verified_by": "reviewer"},
    {"verification_status": "externally_supplied"},
    {"verification_status": "user_defined", "source_type": "synthetic"},
    {"verification_status": "synthetic"},
    {"effective_from": "2027-03-01", "effective_to": "2027-03-01"},
])
def test_unsupported_claims_and_invalid_periods(fields):
    with pytest.raises(InvalidInstrumentError):
        InstrumentMetadata.from_dict(fields)


def test_verified_round_trip_and_alias_revision():
    aliases = {"vendor": "Oil-A"}
    metadata = normalise_metadata(dict(
        display_name="Oil forward", description="Cash settlement", source_type="EXTERNAL_PROVIDER",
        source_id="definition-12", provider_id="Vendor", provider_version="2027.1",
        created_at="2027-03-01T12:00:00+01:00", published_at="2027-03-15T12:00:00Z",
        recorded_at="2027-03-16T09:00:00Z", effective_from="2027-03-01", effective_to="2027-04-01",
        external_identifiers=aliases, verification_status="INDEPENDENTLY_VERIFIED",
        documentation_reference="document-5", verified_by="Independent reviewer",
        verification_reference="report-7", tags=["oil", "OTC", "oil"],
    ))
    aliases["vendor"] = "changed"
    assert metadata.external_identifiers["vendor"] == "Oil-A"
    assert metadata.tags == ("OTC", "oil")
    assert metadata.created_at.value == datetime(2027, 3, 1, 11, tzinfo=timezone.utc)
    assert metadata.verification_status is VerificationStatus.INDEPENDENTLY_VERIFIED
    with pytest.raises(TypeError):
        metadata.external_identifiers["vendor"] = "new"
    with pytest.raises(FrozenInstanceError):
        metadata.display_name = "updated"
    item = forward(metadata)
    assert from_bytes(to_bytes(item)) == item
    revised = forward(replace(metadata, display_name="Oil", external_identifiers={"vendor": "Oil-B"}))
    changes = get_instrument_changes(item, revised)
    assert changes["metadata.external_identifiers.vendor"]["kind"] == "identifier_mapping"
    assert changes["metadata.display_name"]["kind"] == "metadata"


def test_point_in_time_and_provider_history():
    metadata = InstrumentMetadata(
        source_type="external_provider", verification_status="externally_supplied",
        provider_id="P", provider_version="feed-4", effective_from=date(2027, 3, 1),
        effective_to=date(2027, 4, 1), published_at="2027-03-15T00:00:00Z",
        recorded_at="2027-03-16T00:00:00Z",
    )
    day = date(2027, 3, 10)
    early = "2027-03-15T23:59:59Z"
    late = "2027-03-16T00:00:00Z"
    assert is_effective(metadata, metadata.effective_from)
    assert not is_effective(metadata, metadata.effective_to)
    assert not is_known_as_of(metadata, early)
    assert is_known_as_of(metadata, late)
    item = forward(metadata)
    report = validate_instrument(item, context=InstrumentContext(as_of=early))
    assert "METADATA_NOT_KNOWN" in {i.code for i in report.errors}
    store = InstrumentVersionStore()
    entry = store.register_version(item)
    assert entry.provider_version == "feed-4"
    with pytest.raises(InstrumentVersionError):
        resolve_version_as_of(store, "OTC.OIL", day, early)
    with pytest.raises(InstrumentVersionError):
        create_instrument_snapshot(item, as_of=early)
    assert resolve_version_as_of(store, "OTC.OIL", day, late) is entry
    assert create_instrument_snapshot(entry, as_of=late).metadata.provider_version == "feed-4"

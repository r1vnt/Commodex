"""Provenance, confirmation references and source information (section 28).

Forwards use the shared immutable ``InstrumentMetadata`` and its provenance
rules. This module adds the forward vocabulary on top: where the definition
came from (:class:`SourceReference`), how and when it was confirmed
(:class:`ConfirmationReference`), and :func:`forward_metadata`, which writes
both into the shared record under fixed keys so that any Commodex tool can
read them back with :func:`provenance_of`.

Metadata never changes contractual meaning, and two forwards that differ only
in metadata have the same economic identity (see :mod:`.fingerprinting`).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime

from ...core.calendar.types import UTCTimestamp
from ..base.enums import VerificationStatus
from ..base.metadata import (
    is_effective,
    is_known_as_of,
    known_from,
    validate_provenance,
)
from ..base.types import InstrumentMetadata
from .exceptions import ForwardValidationError

ForwardMetadata = InstrumentMetadata

_CONFIRMATION = "forward.confirmation"
_SOURCE = "forward.source"


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ForwardValidationError(f"{name} must be non-empty text")
    return value.strip()


@dataclass(frozen=True, slots=True, kw_only=True)
class SourceReference:
    """The system and record a forward definition was taken from."""

    system: str
    record_id: str
    version: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "system", _text(self.system, "system"))
        object.__setattr__(self, "record_id", _text(self.record_id, "record_id"))
        if self.version is not None:
            object.__setattr__(self, "version", _text(self.version, "version"))

    @property
    def key(self) -> str:
        return f"{self.system}:{self.record_id}" + (f"@{self.version}" if self.version else "")


@dataclass(frozen=True, slots=True, kw_only=True)
class ConfirmationReference:
    """A confirmation of the contractual terms, as recorded by the confirming party or platform."""

    confirmation_id: str
    confirmed_at: datetime
    method: str = "electronic"
    confirmed_by: str | None = None
    document_reference: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "confirmation_id", _text(self.confirmation_id, "confirmation_id"))
        object.__setattr__(self, "method", _text(self.method, "method"))
        if not isinstance(self.confirmed_at, datetime) or self.confirmed_at.tzinfo is None:
            raise ForwardValidationError("confirmed_at must be a timezone-aware datetime")


@dataclass(frozen=True, slots=True)
class ForwardProvenance:
    source: SourceReference | None
    confirmation: ConfirmationReference | None
    verification: VerificationStatus
    recorded_at: datetime | None

    @property
    def confirmed(self) -> bool:
        return self.confirmation is not None


def forward_metadata(*, source: SourceReference | None = None, confirmation: ConfirmationReference | None = None,
                     recorded_at: datetime | None = None, base: InstrumentMetadata | None = None,
                     **fields) -> InstrumentMetadata:
    """Shared metadata carrying the forward's source and confirmation.

    A confirmation that names who confirmed it marks the definition as
    independently verified unless a verification status is given; the
    confirmation id becomes the verification reference.
    """
    metadata = base or InstrumentMetadata()
    references = dict(metadata.external_references)
    attributes = dict(metadata.attributes)
    changes = dict(fields)
    if source is not None:
        references[_SOURCE] = source.key
        changes.setdefault("source_id", source.record_id)
        changes.setdefault("provider_id", source.system)
        if source.version:
            changes.setdefault("provider_version", source.version)
    if confirmation is not None:
        references[_CONFIRMATION] = confirmation.confirmation_id
        attributes[_CONFIRMATION] = {
            "confirmed_at": confirmation.confirmed_at.isoformat(), "method": confirmation.method,
            "confirmed_by": confirmation.confirmed_by, "document_reference": confirmation.document_reference,
        }
        changes.setdefault("verification_reference", confirmation.confirmation_id)
        if confirmation.confirmed_by:  # only a named confirmer counts as independent verification
            changes.setdefault("verified_by", confirmation.confirmed_by)
            changes.setdefault("verification_status", VerificationStatus.INDEPENDENTLY_VERIFIED)
    if recorded_at is not None:
        changes["recorded_at"] = UTCTimestamp(recorded_at)
    result = replace(metadata, external_references=references, attributes=attributes, **changes)
    validate_provenance(result)
    return result


def provenance_of(item) -> ForwardProvenance:
    """Read the forward provenance back from a forward, contract or metadata record."""
    metadata = item if isinstance(item, InstrumentMetadata) else getattr(
        getattr(item, "instrument", item), "metadata", None)
    if metadata is None:
        return ForwardProvenance(None, None, VerificationStatus.UNKNOWN, None)
    source = None
    if metadata.provider_id and metadata.source_id:
        source = SourceReference(system=metadata.provider_id, record_id=metadata.source_id,
                                 version=metadata.provider_version)
    confirmation = None
    detail = metadata.attributes.get(_CONFIRMATION)
    if _CONFIRMATION in metadata.external_references and detail:
        confirmation = ConfirmationReference(
            confirmation_id=metadata.external_references[_CONFIRMATION],
            confirmed_at=datetime.fromisoformat(detail["confirmed_at"]), method=detail["method"],
            confirmed_by=detail.get("confirmed_by"), document_reference=detail.get("document_reference"))
    recorded = metadata.recorded_at.value if metadata.recorded_at is not None else None
    return ForwardProvenance(source, confirmation, metadata.verification_status, recorded)


__all__ = [
    "ConfirmationReference",
    "ForwardMetadata",
    "ForwardProvenance",
    "InstrumentMetadata",
    "SourceReference",
    "forward_metadata",
    "is_effective",
    "is_known_as_of",
    "known_from",
    "provenance_of",
    "validate_provenance",
]

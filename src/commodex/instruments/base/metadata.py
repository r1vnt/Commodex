"""Instrument provenance and historical visibility.

Verification describes supplied evidence. It does not certify an exchange rule
or determine whether a contract is structurally or economically valid.
"""

from __future__ import annotations

from datetime import date, datetime

from ...core.calendar.types import UTCTimestamp
from ..specifications.versioning import _effective_contains
from .enums import InstrumentSource, VerificationStatus
from .exceptions import InvalidInstrumentError
from .types import InstrumentMetadata, _coerce_date, _coerce_utc

__all__ = (
    "InstrumentMetadata", "InstrumentSource", "VerificationStatus",
    "validate_provenance", "known_from", "is_known_as_of", "is_effective",
)


def validate_provenance(metadata: InstrumentMetadata) -> None:
    """Check support for explicit labels without promoting unverified records."""
    if not isinstance(metadata, InstrumentMetadata):
        raise TypeError("Expected InstrumentMetadata")
    source = (metadata.source_type or "").casefold()
    status = metadata.verification_status
    if status is VerificationStatus.UNKNOWN:
        return
    if status in (VerificationStatus.SYNTHETIC, VerificationStatus.USER_DEFINED):
        if source != status.value:
            raise InvalidInstrumentError(
                f"{status.value} requires a matching source_type", field_path="metadata.source_type",
            )
    elif status is VerificationStatus.EXTERNALLY_SUPPLIED:
        if not (metadata.provider_id or metadata.source_id):
            raise InvalidInstrumentError("Externally supplied definitions require a provider_id or source_id")
        if source in (InstrumentSource.USER_DEFINED, InstrumentSource.SYNTHETIC, InstrumentSource.BUILTIN):
            raise InvalidInstrumentError("External supply conflicts with the declared source_type")
    elif status is VerificationStatus.INDEPENDENTLY_VERIFIED:
        if not metadata.verified_by or not (metadata.verification_reference or metadata.documentation_reference):
            raise InvalidInstrumentError("Independent verification requires verified_by and an evidence reference")
        if any(metadata.verified_by.casefold() == party.casefold()
               for party in (metadata.provider_id, metadata.source_id) if party):
            raise InvalidInstrumentError("The source or provider cannot be its own independent verifier")


def known_from(metadata: InstrumentMetadata) -> UTCTimestamp | None:
    """Earliest time all supplied provenance timestamps have been reached."""
    stamps = (metadata.created_at, metadata.published_at, metadata.recorded_at)
    return max((stamp for stamp in stamps if stamp is not None), key=lambda stamp: stamp.value, default=None)


def is_known_as_of(metadata: InstrumentMetadata, as_of: datetime | UTCTimestamp | str) -> bool:
    """Undated metadata alone cannot establish historical availability."""
    cutoff = _coerce_utc(as_of, "as_of")
    start = known_from(metadata)
    return cutoff is not None and start is not None and start.value <= cutoff.value


def is_effective(metadata: InstrumentMetadata, effective_date: date | str) -> bool:
    """Use the same inclusive start and exclusive end as specification histories."""
    day = _coerce_date(effective_date, "effective_date")
    if day is None:
        raise ValueError("An effective date is required")
    return _effective_contains(metadata.effective_from, metadata.effective_to, day)

"""Third-party quality, origin, and sustainability certification observations (Section 18.3)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ....core.calendar.types import UTCTimestamp
from .enums import CertificationStatus
from .types import CertificationObservation

__all__ = (
    "CertificationObservation",
    "create_certification_observation",
    "is_certification_valid_as_of",
)


def create_certification_observation(
    certificate_id: str,
    *,
    scheme: str,
    issuer: str,
    certification_status: CertificationStatus | str = CertificationStatus.CERTIFIED,
    **kwargs: Any,
) -> CertificationObservation:
    """Create an immutable :class:`CertificationObservation`."""
    return CertificationObservation(
        certificate_id=certificate_id,
        scheme=scheme,
        issuer=issuer,
        certification_status=certification_status,
        **kwargs,
    )


def is_certification_valid_as_of(cert: CertificationObservation, *, as_of: datetime | UTCTimestamp) -> bool:
    """Return ``True`` if ``cert`` is CERTIFIED and active at explicit ``as_of`` UTC timestamp."""
    if not isinstance(cert, CertificationObservation):
        raise TypeError("cert must be a CertificationObservation")
    as_of_utc = as_of.value if isinstance(as_of, UTCTimestamp) else UTCTimestamp(as_of).value
    if cert.certification_status is not CertificationStatus.CERTIFIED:
        return False
    if cert.issued_at is not None and as_of_utc < cert.issued_at:
        return False
    if cert.valid_until is not None and as_of_utc > cert.valid_until:
        return False
    return True

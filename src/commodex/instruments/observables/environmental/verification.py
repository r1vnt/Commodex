"""Third-party environmental verification and assurance observations (Section 25.2)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import (
    VerificationStatus,
    _freeze_meta,
    _non_negative_decimal,
    _opt_text,
    _opt_utc,
    _req_utc,
)

__all__ = (
    "VerificationObservation",
    "create_verification_observation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class VerificationObservation:
    """Immutable externally supplied third-party verification or assurance statement."""

    verification_id: str
    target_observation_reference: str
    verifier_reference: str
    verification_status: VerificationStatus | str
    verified_at: datetime
    accreditation_reference: str | None = None
    verification_standard: str | None = None
    verified_quantity: Decimal | None = None
    unit: str | None = None
    scheme_reference: str | None = None
    registry_reference: str | None = None
    report_reference: str | None = None
    qualifications_notes: str | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "verification_id", _text(self.verification_id, "verification_id"))
        object.__setattr__(
            self,
            "target_observation_reference",
            _text(self.target_observation_reference, "target_observation_reference"),
        )
        object.__setattr__(self, "verifier_reference", _text(self.verifier_reference, "verifier_reference"))
        object.__setattr__(
            self,
            "verification_status",
            self.verification_status
            if isinstance(self.verification_status, VerificationStatus)
            else VerificationStatus(str(self.verification_status).strip().lower()),
        )
        object.__setattr__(self, "verified_at", _req_utc(self.verified_at, "verified_at"))
        object.__setattr__(self, "accreditation_reference", _opt_text(self.accreditation_reference, "accreditation_reference"))
        object.__setattr__(self, "verification_standard", _opt_text(self.verification_standard, "verification_standard"))
        if self.verified_quantity is not None:
            object.__setattr__(self, "verified_quantity", _non_negative_decimal(self.verified_quantity, "verified_quantity"))
            object.__setattr__(self, "unit", _text(self.unit or "", "unit"))
        else:
            object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "scheme_reference", _opt_text(self.scheme_reference, "scheme_reference"))
        object.__setattr__(self, "registry_reference", _opt_text(self.registry_reference, "registry_reference"))
        object.__setattr__(self, "report_reference", _opt_text(self.report_reference, "report_reference"))
        object.__setattr__(self, "qualifications_notes", _opt_text(self.qualifications_notes, "qualifications_notes"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(
            self,
            "origin",
            self.origin if isinstance(self.origin, ObservationOrigin) else ObservationOrigin(str(self.origin)),
        )
        object.__setattr__(
            self,
            "status",
            self.status if isinstance(self.status, ObservationStatus) else ObservationStatus(str(self.status)),
        )
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


def create_verification_observation(
    verification_id: str,
    *,
    target_observation_reference: str,
    verifier_reference: str,
    verification_status: VerificationStatus | str,
    verified_at: datetime,
    **kwargs: Any,
) -> VerificationObservation:
    """Create an immutable :class:`VerificationObservation`."""
    return VerificationObservation(
        verification_id=verification_id,
        target_observation_reference=target_observation_reference,
        verifier_reference=verifier_reference,
        verification_status=verification_status,
        verified_at=verified_at,
        **kwargs,
    )

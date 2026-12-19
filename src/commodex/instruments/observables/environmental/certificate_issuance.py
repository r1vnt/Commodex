"""Energy attribute and renewable certificate issuance observations (Section 25.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from ..types import ObservationWindow
from .types import (
    CertificateKind,
    VerificationStatus,
    _freeze_meta,
    _non_negative_decimal,
    _opt_date,
    _opt_text,
    _opt_utc,
    _positive_decimal,
)

__all__ = (
    "CertificateIssuanceObservation",
    "create_certificate_issuance",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CertificateIssuanceObservation:
    """Immutable externally supplied registry issuance record for GOs, RECs, I-RECs, REGOs, etc."""

    issuance_id: str
    certificate_kind: CertificateKind | str
    scheme_reference: str
    registry_reference: str
    issued_quantity: Decimal
    unit: str = "certificate"
    energy_per_certificate: Decimal = Decimal("1")
    energy_unit: str = "MWh"
    facility_id: str | None = None
    production_period: ObservationWindow | None = None
    issuance_date: date | None = None
    expiry_date: date | None = None
    serial_number_range: str | None = None
    account_reference: str | None = None
    verification_status: VerificationStatus | str = VerificationStatus.VERIFIED
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "issuance_id", _text(self.issuance_id, "issuance_id"))
        object.__setattr__(
            self,
            "certificate_kind",
            self.certificate_kind
            if isinstance(self.certificate_kind, CertificateKind)
            else CertificateKind(str(self.certificate_kind).strip().lower()),
        )
        object.__setattr__(self, "scheme_reference", _text(self.scheme_reference, "scheme_reference"))
        object.__setattr__(self, "registry_reference", _text(self.registry_reference, "registry_reference"))
        object.__setattr__(self, "issued_quantity", _non_negative_decimal(self.issued_quantity, "issued_quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(
            self,
            "energy_per_certificate",
            _positive_decimal(self.energy_per_certificate, "energy_per_certificate"),
        )
        object.__setattr__(self, "energy_unit", _text(self.energy_unit, "energy_unit"))
        object.__setattr__(self, "facility_id", _opt_text(self.facility_id, "facility_id"))
        if self.production_period is not None and not isinstance(self.production_period, ObservationWindow):
            raise TypeError("production_period must be an ObservationWindow or None")
        iss_d = _opt_date(self.issuance_date, "issuance_date")
        exp_d = _opt_date(self.expiry_date, "expiry_date")
        if iss_d is not None and exp_d is not None and exp_d < iss_d:
            raise ValueError("expiry_date cannot precede issuance_date")
        object.__setattr__(self, "issuance_date", iss_d)
        object.__setattr__(self, "expiry_date", exp_d)
        object.__setattr__(self, "serial_number_range", _opt_text(self.serial_number_range, "serial_number_range"))
        object.__setattr__(self, "account_reference", _opt_text(self.account_reference, "account_reference"))
        object.__setattr__(
            self,
            "verification_status",
            self.verification_status
            if isinstance(self.verification_status, VerificationStatus)
            else VerificationStatus(str(self.verification_status).strip().lower()),
        )
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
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

    @property
    def total_energy_represented(self) -> Decimal:
        """Total physical energy represented by issued certificates (in ``energy_unit``)."""
        return self.issued_quantity * self.energy_per_certificate


def create_certificate_issuance(
    issuance_id: str,
    *,
    certificate_kind: CertificateKind | str,
    scheme_reference: str,
    registry_reference: str,
    issued_quantity: Decimal | int | str,
    **kwargs: Any,
) -> CertificateIssuanceObservation:
    """Create an immutable :class:`CertificateIssuanceObservation`."""
    return CertificateIssuanceObservation(
        issuance_id=issuance_id,
        certificate_kind=certificate_kind,
        scheme_reference=scheme_reference,
        registry_reference=registry_reference,
        issued_quantity=issued_quantity,  # type: ignore[arg-type]
        **kwargs,
    )

"""Observed transferable certificate entitlement records (GOs, RECs, RINs, origin certificates) (Section 26)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import (
    RegistryEntitlementStatus,
    _freeze_meta,
    _opt_date,
    _opt_text,
    _opt_utc,
    _positive_decimal,
)

__all__ = (
    "CertificateObservation",
    "create_certificate_observation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CertificateObservation:
    """Immutable externally supplied registry observation for transferable commodity/energy certificates."""

    certificate_id: str
    certificate_type: str
    scheme_reference: str
    registry_reference: str
    quantity: Decimal
    unit: str
    registry_status: RegistryEntitlementStatus | str = RegistryEntitlementStatus.ACTIVE
    serial_number_range: str | None = None
    issuing_body_reference: str | None = None
    production_facility_reference: str | None = None
    vintage_year: int | None = None
    issue_date: date | None = None
    expiry_date: date | None = None
    account_reference: str | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "certificate_id", _text(self.certificate_id, "certificate_id"))
        object.__setattr__(self, "certificate_type", _text(self.certificate_type, "certificate_type"))
        object.__setattr__(self, "scheme_reference", _text(self.scheme_reference, "scheme_reference"))
        object.__setattr__(self, "registry_reference", _text(self.registry_reference, "registry_reference"))
        object.__setattr__(self, "quantity", _positive_decimal(self.quantity, "quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(
            self,
            "registry_status",
            self.registry_status
            if isinstance(self.registry_status, RegistryEntitlementStatus)
            else RegistryEntitlementStatus(str(self.registry_status).strip().lower()),
        )
        object.__setattr__(self, "serial_number_range", _opt_text(self.serial_number_range, "serial_number_range"))
        object.__setattr__(self, "issuing_body_reference", _opt_text(self.issuing_body_reference, "issuing_body_reference"))
        object.__setattr__(self, "production_facility_reference", _opt_text(self.production_facility_reference, "production_facility_reference"))
        if self.vintage_year is not None:
            if isinstance(self.vintage_year, bool) or not isinstance(self.vintage_year, int) or self.vintage_year < 1990:
                raise ValueError("vintage_year must be a valid calendar year integer")
        iss = _opt_date(self.issue_date, "issue_date")
        exp = _opt_date(self.expiry_date, "expiry_date")
        if iss is not None and exp is not None and exp < iss:
            raise ValueError("expiry_date cannot precede issue_date")
        object.__setattr__(self, "issue_date", iss)
        object.__setattr__(self, "expiry_date", exp)
        object.__setattr__(self, "account_reference", _opt_text(self.account_reference, "account_reference"))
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


def create_certificate_observation(
    certificate_id: str,
    *,
    certificate_type: str,
    scheme_reference: str,
    registry_reference: str,
    quantity: Decimal | int | str,
    unit: str,
    **kwargs: Any,
) -> CertificateObservation:
    """Create an immutable :class:`CertificateObservation`."""
    return CertificateObservation(
        certificate_id=certificate_id,
        certificate_type=certificate_type,
        scheme_reference=scheme_reference,
        registry_reference=registry_reference,
        quantity=quantity,  # type: ignore[arg-type]
        unit=unit,
        **kwargs,
    )

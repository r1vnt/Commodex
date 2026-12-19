"""Carbon credit registry issuance observations (Section 25.1)."""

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
    CarbonCreditCategory,
    GwpBasis,
    VerificationStatus,
    _freeze_meta,
    _non_negative_decimal,
    _opt_date,
    _opt_text,
    _opt_utc,
)

__all__ = (
    "CarbonCreditIssuanceObservation",
    "create_carbon_credit_issuance",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CarbonCreditIssuanceObservation:
    """Immutable externally supplied carbon credit issuance record from a carbon registry."""

    issuance_id: str
    project_id: str
    scheme_reference: str
    registry_reference: str
    issued_quantity: Decimal
    unit: str = "tCO2e"
    credit_category: CarbonCreditCategory | str = CarbonCreditCategory.REDUCTION
    measurement_methodology: str
    gwp_basis: GwpBasis | str = GwpBasis.IPCC_AR5_100Y
    vintage_year: int | None = None
    monitoring_period: ObservationWindow | None = None
    issuance_date: date | None = None
    serial_number_range: str | None = None
    has_corresponding_adjustment: bool | None = None
    verifier_reference: str | None = None
    verification_status: VerificationStatus | str = VerificationStatus.VERIFIED
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "issuance_id", _text(self.issuance_id, "issuance_id"))
        object.__setattr__(self, "project_id", _text(self.project_id, "project_id"))
        object.__setattr__(self, "scheme_reference", _text(self.scheme_reference, "scheme_reference"))
        object.__setattr__(self, "registry_reference", _text(self.registry_reference, "registry_reference"))
        object.__setattr__(self, "issued_quantity", _non_negative_decimal(self.issued_quantity, "issued_quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(
            self,
            "credit_category",
            self.credit_category
            if isinstance(self.credit_category, CarbonCreditCategory)
            else CarbonCreditCategory(str(self.credit_category).strip().lower()),
        )
        object.__setattr__(self, "measurement_methodology", _text(self.measurement_methodology, "measurement_methodology"))
        object.__setattr__(
            self,
            "gwp_basis",
            self.gwp_basis if isinstance(self.gwp_basis, GwpBasis) else GwpBasis(str(self.gwp_basis).strip().lower()),
        )
        if self.vintage_year is not None:
            if isinstance(self.vintage_year, bool) or not isinstance(self.vintage_year, int) or self.vintage_year < 1990:
                raise ValueError("vintage_year must be a valid calendar year integer")
        if self.monitoring_period is not None and not isinstance(self.monitoring_period, ObservationWindow):
            raise TypeError("monitoring_period must be an ObservationWindow or None")
        object.__setattr__(self, "issuance_date", _opt_date(self.issuance_date, "issuance_date"))
        object.__setattr__(self, "serial_number_range", _opt_text(self.serial_number_range, "serial_number_range"))
        if self.has_corresponding_adjustment is not None and not isinstance(self.has_corresponding_adjustment, bool):
            raise TypeError("has_corresponding_adjustment must be a bool or None")
        object.__setattr__(self, "verifier_reference", _opt_text(self.verifier_reference, "verifier_reference"))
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


def create_carbon_credit_issuance(
    issuance_id: str,
    *,
    project_id: str,
    scheme_reference: str,
    registry_reference: str,
    issued_quantity: Decimal | int | str,
    measurement_methodology: str,
    **kwargs: Any,
) -> CarbonCreditIssuanceObservation:
    """Create an immutable :class:`CarbonCreditIssuanceObservation`."""
    return CarbonCreditIssuanceObservation(
        issuance_id=issuance_id,
        project_id=project_id,
        scheme_reference=scheme_reference,
        registry_reference=registry_reference,
        issued_quantity=issued_quantity,  # type: ignore[arg-type]
        measurement_methodology=measurement_methodology,
        **kwargs,
    )

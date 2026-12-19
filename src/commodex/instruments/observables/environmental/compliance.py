"""Environmental compliance obligation and position observations (Section 25.1)."""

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
    ComplianceStatus,
    VerificationStatus,
    _freeze_meta,
    _non_negative_decimal,
    _opt_date,
    _opt_text,
    _opt_utc,
)

__all__ = (
    "ComplianceObservation",
    "CompliancePositionSummary",
    "create_compliance_observation",
    "evaluate_compliance_position",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class ComplianceObservation:
    """Immutable externally supplied compliance period obligation and surrender record."""

    compliance_id: str
    entity_or_installation_id: str
    scheme_reference: str
    compliance_period: str
    obligated_quantity: Decimal
    surrendered_quantity: Decimal
    unit: str = "tCO2e"
    compliance_status: ComplianceStatus | str = ComplianceStatus.PENDING
    registry_reference: str | None = None
    surrender_deadline: date | None = None
    verification_status: VerificationStatus | str = VerificationStatus.UNVERIFIED
    as_of_date: date | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "compliance_id", _text(self.compliance_id, "compliance_id"))
        object.__setattr__(self, "entity_or_installation_id", _text(self.entity_or_installation_id, "entity_or_installation_id"))
        object.__setattr__(self, "scheme_reference", _text(self.scheme_reference, "scheme_reference"))
        object.__setattr__(self, "compliance_period", _text(self.compliance_period, "compliance_period"))
        object.__setattr__(self, "obligated_quantity", _non_negative_decimal(self.obligated_quantity, "obligated_quantity"))
        object.__setattr__(self, "surrendered_quantity", _non_negative_decimal(self.surrendered_quantity, "surrendered_quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(
            self,
            "compliance_status",
            self.compliance_status
            if isinstance(self.compliance_status, ComplianceStatus)
            else ComplianceStatus(str(self.compliance_status).strip().lower()),
        )
        object.__setattr__(self, "registry_reference", _opt_text(self.registry_reference, "registry_reference"))
        object.__setattr__(self, "surrender_deadline", _opt_date(self.surrender_deadline, "surrender_deadline"))
        object.__setattr__(
            self,
            "verification_status",
            self.verification_status
            if isinstance(self.verification_status, VerificationStatus)
            else VerificationStatus(str(self.verification_status).strip().lower()),
        )
        object.__setattr__(self, "as_of_date", _opt_date(self.as_of_date, "as_of_date"))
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


@dataclass(frozen=True, slots=True, kw_only=True)
class CompliancePositionSummary:
    """Numeric balance comparing surrendered vs obligated compliance quantities."""

    compliance_id: str
    scheme_reference: str
    obligated_quantity: Decimal
    surrendered_quantity: Decimal
    shortfall: Decimal
    surplus: Decimal
    unit: str


def create_compliance_observation(
    compliance_id: str,
    *,
    entity_or_installation_id: str,
    scheme_reference: str,
    compliance_period: str,
    obligated_quantity: Decimal | int | str,
    surrendered_quantity: Decimal | int | str,
    **kwargs: Any,
) -> ComplianceObservation:
    """Create an immutable :class:`ComplianceObservation`."""
    return ComplianceObservation(
        compliance_id=compliance_id,
        entity_or_installation_id=entity_or_installation_id,
        scheme_reference=scheme_reference,
        compliance_period=compliance_period,
        obligated_quantity=obligated_quantity,  # type: ignore[arg-type]
        surrendered_quantity=surrendered_quantity,  # type: ignore[arg-type]
        **kwargs,
    )


def evaluate_compliance_position(obs: ComplianceObservation) -> CompliancePositionSummary:
    """Compute shortfall or surplus between ``surrendered_quantity`` and ``obligated_quantity``."""
    if not isinstance(obs, ComplianceObservation):
        raise TypeError("obs must be a ComplianceObservation")
    diff = obs.surrendered_quantity - obs.obligated_quantity
    return CompliancePositionSummary(
        compliance_id=obs.compliance_id,
        scheme_reference=obs.scheme_reference,
        obligated_quantity=obs.obligated_quantity,
        surrendered_quantity=obs.surrendered_quantity,
        shortfall=-diff if diff < _ZERO else _ZERO,
        surplus=diff if diff > _ZERO else _ZERO,
        unit=obs.unit,
    )

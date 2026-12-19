"""Emissions intensity observations for carbon-adjusted commodity contracts (Section 25.1)."""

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
from .emissions import EmissionsObservation
from .types import (
    EmissionsScope,
    GreenhouseGasType,
    GwpBasis,
    VerificationStatus,
    _freeze_meta,
    _non_negative_decimal,
    _opt_date,
    _opt_text,
    _opt_utc,
    _positive_decimal,
)

__all__ = (
    "EmissionsIntensityObservation",
    "create_emissions_intensity_observation",
    "compute_emissions_intensity",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EmissionsIntensityObservation:
    """Immutable observed or calculated emissions intensity (emissions per unit physical output/activity)."""

    intensity_id: str
    intensity_value: Decimal
    emissions_unit: str
    activity_unit: str
    physical_activity_basis: str
    ghg_type: GreenhouseGasType | str
    measurement_scope: EmissionsScope | str
    measurement_methodology: str
    gwp_basis: GwpBasis | str = GwpBasis.NOT_APPLICABLE
    measurement_period: ObservationWindow | None = None
    commodity: str | None = None
    facility_or_entity_id: str | None = None
    scheme_reference: str | None = None
    verification_status: VerificationStatus | str = VerificationStatus.UNVERIFIED
    as_of_date: date | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "intensity_id", _text(self.intensity_id, "intensity_id"))
        object.__setattr__(self, "intensity_value", _non_negative_decimal(self.intensity_value, "intensity_value"))
        object.__setattr__(self, "emissions_unit", _text(self.emissions_unit, "emissions_unit"))
        object.__setattr__(self, "activity_unit", _text(self.activity_unit, "activity_unit"))
        object.__setattr__(self, "physical_activity_basis", _text(self.physical_activity_basis, "physical_activity_basis"))
        ghg = (
            self.ghg_type
            if isinstance(self.ghg_type, GreenhouseGasType)
            else GreenhouseGasType(str(self.ghg_type).strip().lower())
        )
        gwp = (
            self.gwp_basis
            if isinstance(self.gwp_basis, GwpBasis)
            else GwpBasis(str(self.gwp_basis).strip().lower())
        )
        if ghg is GreenhouseGasType.CO2E and gwp is GwpBasis.NOT_APPLICABLE:
            raise ValueError("CO2e emissions intensity requires an explicit gwp_basis")
        object.__setattr__(self, "ghg_type", ghg)
        object.__setattr__(
            self,
            "measurement_scope",
            self.measurement_scope
            if isinstance(self.measurement_scope, EmissionsScope)
            else EmissionsScope(str(self.measurement_scope).strip().lower()),
        )
        object.__setattr__(self, "measurement_methodology", _text(self.measurement_methodology, "measurement_methodology"))
        object.__setattr__(self, "gwp_basis", gwp)
        if self.measurement_period is not None and not isinstance(self.measurement_period, ObservationWindow):
            raise TypeError("measurement_period must be an ObservationWindow or None")
        object.__setattr__(self, "commodity", _opt_text(self.commodity, "commodity"))
        object.__setattr__(self, "facility_or_entity_id", _opt_text(self.facility_or_entity_id, "facility_or_entity_id"))
        object.__setattr__(self, "scheme_reference", _opt_text(self.scheme_reference, "scheme_reference"))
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

    @property
    def unit_label(self) -> str:
        return f"{self.emissions_unit}/{self.activity_unit}"


def create_emissions_intensity_observation(
    intensity_id: str,
    *,
    intensity_value: Decimal | int | str,
    emissions_unit: str,
    activity_unit: str,
    physical_activity_basis: str,
    ghg_type: GreenhouseGasType | str,
    measurement_scope: EmissionsScope | str,
    measurement_methodology: str,
    **kwargs: Any,
) -> EmissionsIntensityObservation:
    """Create an immutable :class:`EmissionsIntensityObservation`."""
    return EmissionsIntensityObservation(
        intensity_id=intensity_id,
        intensity_value=intensity_value,  # type: ignore[arg-type]
        emissions_unit=emissions_unit,
        activity_unit=activity_unit,
        physical_activity_basis=physical_activity_basis,
        ghg_type=ghg_type,
        measurement_scope=measurement_scope,
        measurement_methodology=measurement_methodology,
        **kwargs,
    )


def compute_emissions_intensity(
    emissions: EmissionsObservation,
    *,
    intensity_id: str,
    activity_quantity: Decimal | int | str,
    activity_unit: str,
    physical_activity_basis: str | None = None,
    commodity: str | None = None,
) -> EmissionsIntensityObservation:
    """Compute emissions intensity ``emissions.quantity / activity_quantity`` preserving measurement context."""
    if not isinstance(emissions, EmissionsObservation):
        raise TypeError("emissions must be an EmissionsObservation")
    act = _positive_decimal(activity_quantity, "activity_quantity")
    basis = physical_activity_basis or emissions.physical_activity_basis or f"per_{activity_unit}"
    return EmissionsIntensityObservation(
        intensity_id=intensity_id,
        intensity_value=emissions.quantity / act,
        emissions_unit=emissions.unit,
        activity_unit=activity_unit,
        physical_activity_basis=basis,
        ghg_type=emissions.ghg_type,
        measurement_scope=emissions.measurement_scope,
        measurement_methodology=emissions.measurement_methodology,
        gwp_basis=emissions.gwp_basis,
        measurement_period=emissions.measurement_period,
        commodity=commodity,
        facility_or_entity_id=emissions.facility_or_entity_id,
        scheme_reference=emissions.scheme_reference,
        verification_status=emissions.verification_status,
        as_of_date=emissions.as_of_date,
        origin=ObservationOrigin.CALCULATED,
        metadata={"source_emissions_id": emissions.emissions_id, "activity_quantity": str(act)},
    )

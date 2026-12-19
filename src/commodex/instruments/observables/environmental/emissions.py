"""CO2 and CO2-equivalent emissions observations and factor-based computation (Section 25.1 & 25.2)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from ..types import ObservationWindow
from .emissions_factor import EmissionsFactorObservation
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
    "EmissionsObservation",
    "create_emissions_observation",
    "compute_emissions_from_activity",
    "convert_ghg_to_co2e",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EmissionsObservation:
    """Immutable CO2 or multi-gas CO2-equivalent emissions observation preserving full Section 25.2 context."""

    emissions_id: str
    quantity: Decimal
    unit: str
    ghg_type: GreenhouseGasType | str
    measurement_scope: EmissionsScope | str
    measurement_methodology: str
    measurement_period: ObservationWindow | None = None
    emissions_factor_source: str | None = None
    gwp_basis: GwpBasis | str = GwpBasis.NOT_APPLICABLE
    scheme_reference: str | None = None
    registry_reference: str | None = None
    verification_status: VerificationStatus | str = VerificationStatus.UNVERIFIED
    physical_activity_basis: str | None = None
    facility_or_entity_id: str | None = None
    as_of_date: date | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "emissions_id", _text(self.emissions_id, "emissions_id"))
        object.__setattr__(self, "quantity", _non_negative_decimal(self.quantity, "quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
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
            raise ValueError("CO2e emissions observations must declare an explicit gwp_basis")
        object.__setattr__(self, "ghg_type", ghg)
        object.__setattr__(
            self,
            "measurement_scope",
            self.measurement_scope
            if isinstance(self.measurement_scope, EmissionsScope)
            else EmissionsScope(str(self.measurement_scope).strip().lower()),
        )
        object.__setattr__(self, "measurement_methodology", _text(self.measurement_methodology, "measurement_methodology"))
        if self.measurement_period is not None and not isinstance(self.measurement_period, ObservationWindow):
            raise TypeError("measurement_period must be an ObservationWindow or None")
        object.__setattr__(self, "emissions_factor_source", _opt_text(self.emissions_factor_source, "emissions_factor_source"))
        object.__setattr__(self, "gwp_basis", gwp)
        object.__setattr__(self, "scheme_reference", _opt_text(self.scheme_reference, "scheme_reference"))
        object.__setattr__(self, "registry_reference", _opt_text(self.registry_reference, "registry_reference"))
        object.__setattr__(
            self,
            "verification_status",
            self.verification_status
            if isinstance(self.verification_status, VerificationStatus)
            else VerificationStatus(str(self.verification_status).strip().lower()),
        )
        object.__setattr__(self, "physical_activity_basis", _opt_text(self.physical_activity_basis, "physical_activity_basis"))
        object.__setattr__(self, "facility_or_entity_id", _opt_text(self.facility_or_entity_id, "facility_or_entity_id"))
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


def create_emissions_observation(
    emissions_id: str,
    *,
    quantity: Decimal | int | str,
    unit: str,
    ghg_type: GreenhouseGasType | str,
    measurement_scope: EmissionsScope | str,
    measurement_methodology: str,
    **kwargs: Any,
) -> EmissionsObservation:
    """Create an immutable :class:`EmissionsObservation`."""
    return EmissionsObservation(
        emissions_id=emissions_id,
        quantity=quantity,  # type: ignore[arg-type]
        unit=unit,
        ghg_type=ghg_type,
        measurement_scope=measurement_scope,
        measurement_methodology=measurement_methodology,
        **kwargs,
    )


def compute_emissions_from_activity(
    *,
    emissions_id: str,
    activity_quantity: Decimal | int | str,
    activity_unit: str,
    emissions_factor: EmissionsFactorObservation,
    measurement_period: ObservationWindow | None = None,
    facility_or_entity_id: str | None = None,
    scheme_reference: str | None = None,
) -> EmissionsObservation:
    """Calculate emissions from physical activity multiplied by an externally supplied :class:`EmissionsFactorObservation`."""
    if not isinstance(emissions_factor, EmissionsFactorObservation):
        raise TypeError("emissions_factor must be an externally supplied EmissionsFactorObservation")
    act_val = _non_negative_decimal(activity_quantity, "activity_quantity")
    if activity_unit.strip().lower() != emissions_factor.activity_unit.strip().lower():
        q = convert_units(Quantity(act_val, activity_unit), emissions_factor.activity_unit)
        act_val = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))

    emitted = act_val * emissions_factor.factor_value
    return EmissionsObservation(
        emissions_id=emissions_id,
        quantity=emitted,
        unit=emissions_factor.emissions_unit,
        ghg_type=emissions_factor.ghg_type,
        measurement_scope=emissions_factor.measurement_scope,
        measurement_methodology=emissions_factor.measurement_methodology,
        measurement_period=measurement_period,
        emissions_factor_source=emissions_factor.emissions_factor_source,
        gwp_basis=emissions_factor.gwp_basis,
        scheme_reference=scheme_reference or emissions_factor.scheme_reference,
        physical_activity_basis=emissions_factor.physical_activity_basis,
        facility_or_entity_id=facility_or_entity_id,
        origin=ObservationOrigin.CALCULATED,
        metadata={
            "factor_id": emissions_factor.factor_id,
            "activity_quantity": str(act_val),
            "activity_unit": emissions_factor.activity_unit,
        },
    )


def convert_ghg_to_co2e(
    obs: EmissionsObservation,
    *,
    emissions_id: str,
    gwp_multiplier: Decimal | int | str,
    gwp_basis: GwpBasis | str,
    gwp_source: str,
) -> EmissionsObservation:
    """Convert a single-gas emissions observation to CO2e using an externally supplied GWP multiplier."""
    if not isinstance(obs, EmissionsObservation):
        raise TypeError("obs must be an EmissionsObservation")
    if obs.ghg_type is GreenhouseGasType.CO2E:
        raise ValueError("Observation is already expressed in CO2e")
    mult = _positive_decimal(gwp_multiplier, "gwp_multiplier")
    basis = gwp_basis if isinstance(gwp_basis, GwpBasis) else GwpBasis(str(gwp_basis).strip().lower())
    if basis is GwpBasis.NOT_APPLICABLE:
        raise ValueError("Converting to CO2e requires an explicit GWP basis")
    src = _text(gwp_source, "gwp_source")

    return EmissionsObservation(
        emissions_id=emissions_id,
        quantity=obs.quantity * mult,
        unit=obs.unit,
        ghg_type=GreenhouseGasType.CO2E,
        measurement_scope=obs.measurement_scope,
        measurement_methodology=obs.measurement_methodology,
        measurement_period=obs.measurement_period,
        emissions_factor_source=obs.emissions_factor_source or src,
        gwp_basis=basis,
        scheme_reference=obs.scheme_reference,
        registry_reference=obs.registry_reference,
        verification_status=obs.verification_status,
        physical_activity_basis=obs.physical_activity_basis,
        facility_or_entity_id=obs.facility_or_entity_id,
        as_of_date=obs.as_of_date,
        origin=ObservationOrigin.CALCULATED,
        metadata={
            "source_emissions_id": obs.emissions_id,
            "source_ghg_type": obs.ghg_type.value,
            "gwp_multiplier": str(mult),
            "gwp_source": src,
        },
    )

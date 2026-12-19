"""Metered renewable generation observations supporting certificate issuance (Section 25.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from ..types import ObservationWindow
from .types import (
    VerificationStatus,
    _freeze_meta,
    _non_negative_decimal,
    _opt_text,
    _opt_utc,
)

__all__ = (
    "RenewableEnergySource",
    "RenewableGenerationObservation",
    "create_renewable_generation_observation",
)


class RenewableEnergySource(StrEnum):
    """Renewable generation technology / primary energy source."""

    ONSHORE_WIND = "onshore_wind"
    OFFSHORE_WIND = "offshore_wind"
    SOLAR_PV = "solar_pv"
    CONCENTRATED_SOLAR = "concentrated_solar"
    HYDRO = "hydro"
    BIOMASS = "biomass"
    BIOGAS = "biogas"
    GEOTHERMAL = "geothermal"
    TIDAL_OR_WAVE = "tidal_or_wave"
    OTHER = "other"


@dataclass(frozen=True, slots=True, kw_only=True)
class RenewableGenerationObservation:
    """Immutable externally supplied metered renewable output eligible for certificate issuance."""

    generation_id: str
    facility_id: str
    energy_source: RenewableEnergySource | str
    metered_quantity: Decimal
    unit: str = "MWh"
    eligible_quantity: Decimal | None = None
    measurement_period: ObservationWindow | None = None
    scheme_reference: str | None = None
    registry_reference: str | None = None
    meter_reference: str | None = None
    grid_region: str | None = None
    verification_status: VerificationStatus | str = VerificationStatus.UNVERIFIED
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "generation_id", _text(self.generation_id, "generation_id"))
        object.__setattr__(self, "facility_id", _text(self.facility_id, "facility_id"))
        object.__setattr__(
            self,
            "energy_source",
            self.energy_source
            if isinstance(self.energy_source, RenewableEnergySource)
            else RenewableEnergySource(str(self.energy_source).strip().lower()),
        )
        metered = _non_negative_decimal(self.metered_quantity, "metered_quantity")
        object.__setattr__(self, "metered_quantity", metered)
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        if self.eligible_quantity is not None:
            elig = _non_negative_decimal(self.eligible_quantity, "eligible_quantity")
            if elig > metered:
                raise ValueError(f"eligible_quantity ({elig}) cannot exceed metered_quantity ({metered})")
            object.__setattr__(self, "eligible_quantity", elig)
        if self.measurement_period is not None and not isinstance(self.measurement_period, ObservationWindow):
            raise TypeError("measurement_period must be an ObservationWindow or None")
        object.__setattr__(self, "scheme_reference", _opt_text(self.scheme_reference, "scheme_reference"))
        object.__setattr__(self, "registry_reference", _opt_text(self.registry_reference, "registry_reference"))
        object.__setattr__(self, "meter_reference", _opt_text(self.meter_reference, "meter_reference"))
        object.__setattr__(self, "grid_region", _opt_text(self.grid_region, "grid_region"))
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


def create_renewable_generation_observation(
    generation_id: str,
    *,
    facility_id: str,
    energy_source: RenewableEnergySource | str,
    metered_quantity: Decimal | int | str,
    unit: str = "MWh",
    **kwargs: Any,
) -> RenewableGenerationObservation:
    """Create an immutable :class:`RenewableGenerationObservation`."""
    return RenewableGenerationObservation(
        generation_id=generation_id,
        facility_id=facility_id,
        energy_source=energy_source,
        metered_quantity=metered_quantity,  # type: ignore[arg-type]
        unit=unit,
        **kwargs,
    )

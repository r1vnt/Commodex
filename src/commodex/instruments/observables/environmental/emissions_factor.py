"""Externally supplied emissions factor observations and registry socket (Section 25.1 & 25.2).

No universal emissions factors are hardcoded in this module. All factors must be
externally supplied together with their measurement methodology, scope, and source context.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from threading import RLock
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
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
)

__all__ = (
    "EmissionsFactorObservation",
    "EmissionsFactorRegistry",
    "create_emissions_factor_observation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EmissionsFactorObservation:
    """Immutable externally supplied emissions factor (e.g. tCO2/MWh, tCO2e/GJ, kgCO2/bbl)."""

    factor_id: str
    factor_value: Decimal
    emissions_unit: str
    activity_unit: str
    physical_activity_basis: str
    ghg_type: GreenhouseGasType | str
    measurement_scope: EmissionsScope | str
    measurement_methodology: str
    emissions_factor_source: str
    gwp_basis: GwpBasis | str = GwpBasis.NOT_APPLICABLE
    commodity_or_fuel: str | None = None
    region_or_grid: str | None = None
    scheme_reference: str | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    verification_status: VerificationStatus | str = VerificationStatus.UNVERIFIED
    published_at: datetime | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "factor_id", _text(self.factor_id, "factor_id"))
        object.__setattr__(self, "factor_value", _non_negative_decimal(self.factor_value, "factor_value"))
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
            raise ValueError("CO2e emissions factors must specify a GWP basis (cannot be NOT_APPLICABLE)")
        object.__setattr__(self, "ghg_type", ghg)
        object.__setattr__(
            self,
            "measurement_scope",
            self.measurement_scope
            if isinstance(self.measurement_scope, EmissionsScope)
            else EmissionsScope(str(self.measurement_scope).strip().lower()),
        )
        object.__setattr__(self, "measurement_methodology", _text(self.measurement_methodology, "measurement_methodology"))
        object.__setattr__(self, "emissions_factor_source", _text(self.emissions_factor_source, "emissions_factor_source"))
        object.__setattr__(self, "gwp_basis", gwp)
        object.__setattr__(self, "commodity_or_fuel", _opt_text(self.commodity_or_fuel, "commodity_or_fuel"))
        object.__setattr__(self, "region_or_grid", _opt_text(self.region_or_grid, "region_or_grid"))
        object.__setattr__(self, "scheme_reference", _opt_text(self.scheme_reference, "scheme_reference"))
        eff_from = _opt_date(self.effective_from, "effective_from")
        eff_to = _opt_date(self.effective_to, "effective_to")
        if eff_from is not None and eff_to is not None and eff_to < eff_from:
            raise ValueError("effective_to cannot precede effective_from")
        object.__setattr__(self, "effective_from", eff_from)
        object.__setattr__(self, "effective_to", eff_to)
        object.__setattr__(
            self,
            "verification_status",
            self.verification_status
            if isinstance(self.verification_status, VerificationStatus)
            else VerificationStatus(str(self.verification_status).strip().lower()),
        )
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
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
        """Human-readable factor unit string (e.g. ``tCO2/MWh``)."""
        return f"{self.emissions_unit}/{self.activity_unit}"


class EmissionsFactorRegistry:
    """Thread-safe socket storing externally supplied :class:`EmissionsFactorObservation` definitions."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._factors: dict[str, EmissionsFactorObservation] = {}

    def register(self, factor: EmissionsFactorObservation, *, overwrite: bool = False) -> None:
        if not isinstance(factor, EmissionsFactorObservation):
            raise TypeError("factor must be an EmissionsFactorObservation")
        with self._lock:
            if not overwrite and factor.factor_id in self._factors:
                raise ValueError(f"Emissions factor {factor.factor_id!r} is already registered")
            self._factors[factor.factor_id] = factor

    def get(self, factor_id: str) -> EmissionsFactorObservation:
        key = _text(factor_id, "factor_id")
        with self._lock:
            if key not in self._factors:
                raise KeyError(f"Unknown emissions factor {key!r}")
            return self._factors[key]

    def list_factors(self, *, commodity_or_fuel: str | None = None) -> tuple[EmissionsFactorObservation, ...]:
        with self._lock:
            items = [self._factors[k] for k in sorted(self._factors)]
            if commodity_or_fuel is not None:
                needle = commodity_or_fuel.strip().lower()
                items = [f for f in items if f.commodity_or_fuel and f.commodity_or_fuel.lower() == needle]
            return tuple(items)


def create_emissions_factor_observation(
    factor_id: str,
    *,
    factor_value: Decimal | int | str,
    emissions_unit: str,
    activity_unit: str,
    physical_activity_basis: str,
    ghg_type: GreenhouseGasType | str,
    measurement_scope: EmissionsScope | str,
    measurement_methodology: str,
    emissions_factor_source: str,
    **kwargs: Any,
) -> EmissionsFactorObservation:
    """Create an immutable externally supplied :class:`EmissionsFactorObservation`."""
    return EmissionsFactorObservation(
        factor_id=factor_id,
        factor_value=factor_value,  # type: ignore[arg-type]
        emissions_unit=emissions_unit,
        activity_unit=activity_unit,
        physical_activity_basis=physical_activity_basis,
        ghg_type=ghg_type,
        measurement_scope=measurement_scope,
        measurement_methodology=measurement_methodology,
        emissions_factor_source=emissions_factor_source,
        **kwargs,
    )

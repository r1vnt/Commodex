"""Lifecycle Assessment (LCA) emissions observations with stage breakdowns (Section 25.1)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import (
    GreenhouseGasType,
    GwpBasis,
    LifecycleBoundary,
    VerificationStatus,
    _exact_decimal,
    _freeze_meta,
    _opt_date,
    _opt_text,
    _opt_utc,
)

__all__ = (
    "LifecycleStageEmissions",
    "LifecycleEmissionsObservation",
    "create_lifecycle_emissions_observation",
    "sum_lifecycle_stages",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class LifecycleStageEmissions:
    """Emissions contribution of a single LCA stage (e.g. extraction, liquefaction, shipping, regasification)."""

    stage_name: str
    value: Decimal
    unit: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "stage_name", _text(self.stage_name, "stage_name"))
        # Individual LCA stages (e.g. biogenic uptake / CCUS credit) may be negative
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))


@dataclass(frozen=True, slots=True, kw_only=True)
class LifecycleEmissionsObservation:
    """Immutable externally supplied lifecycle emissions (cradle-to-gate, well-to-wheel, well-to-wake)."""

    lca_id: str
    commodity: str
    total_emissions: Decimal
    unit: str
    boundary: LifecycleBoundary | str
    measurement_methodology: str
    ghg_type: GreenhouseGasType | str = GreenhouseGasType.CO2E
    gwp_basis: GwpBasis | str = GwpBasis.IPCC_AR6_100Y
    physical_activity_basis: str | None = None
    stages: tuple[LifecycleStageEmissions, ...] = ()
    scheme_reference: str | None = None
    emissions_factor_source: str | None = None
    verification_status: VerificationStatus | str = VerificationStatus.UNVERIFIED
    batch_or_cargo_reference: str | None = None
    as_of_date: date | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "lca_id", _text(self.lca_id, "lca_id"))
        object.__setattr__(self, "commodity", _text(self.commodity, "commodity"))
        object.__setattr__(self, "total_emissions", _exact_decimal(self.total_emissions, "total_emissions"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(
            self,
            "boundary",
            self.boundary if isinstance(self.boundary, LifecycleBoundary) else LifecycleBoundary(str(self.boundary).strip().lower()),
        )
        object.__setattr__(self, "measurement_methodology", _text(self.measurement_methodology, "measurement_methodology"))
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
            raise ValueError("CO2e lifecycle emissions require an explicit gwp_basis")
        object.__setattr__(self, "ghg_type", ghg)
        object.__setattr__(self, "gwp_basis", gwp)
        object.__setattr__(self, "physical_activity_basis", _opt_text(self.physical_activity_basis, "physical_activity_basis"))
        for s in self.stages:
            if not isinstance(s, LifecycleStageEmissions):
                raise TypeError("stages must contain LifecycleStageEmissions instances")
        object.__setattr__(self, "stages", tuple(self.stages))
        object.__setattr__(self, "scheme_reference", _opt_text(self.scheme_reference, "scheme_reference"))
        object.__setattr__(self, "emissions_factor_source", _opt_text(self.emissions_factor_source, "emissions_factor_source"))
        object.__setattr__(
            self,
            "verification_status",
            self.verification_status
            if isinstance(self.verification_status, VerificationStatus)
            else VerificationStatus(str(self.verification_status).strip().lower()),
        )
        object.__setattr__(self, "batch_or_cargo_reference", _opt_text(self.batch_or_cargo_reference, "batch_or_cargo_reference"))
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


def sum_lifecycle_stages(stages: Sequence[LifecycleStageEmissions], *, expected_unit: str) -> Decimal:
    """Sum stage emissions enforcing identical units."""
    total = _ZERO
    for s in stages:
        if not isinstance(s, LifecycleStageEmissions):
            raise TypeError("All stages must be LifecycleStageEmissions instances")
        if s.unit.strip().lower() != expected_unit.strip().lower():
            raise ValueError(f"Lifecycle stage {s.stage_name!r} unit ({s.unit!r}) != {expected_unit!r}")
        total += s.value
    return total


def create_lifecycle_emissions_observation(
    lca_id: str,
    *,
    commodity: str,
    unit: str,
    boundary: LifecycleBoundary | str,
    measurement_methodology: str,
    total_emissions: Decimal | int | str | None = None,
    stages: Sequence[LifecycleStageEmissions] = (),
    **kwargs: Any,
) -> LifecycleEmissionsObservation:
    """Create a :class:`LifecycleEmissionsObservation` (summing stages if ``total_emissions`` is omitted)."""
    stage_tuple = tuple(stages)
    if total_emissions is None:
        if not stage_tuple:
            raise ValueError("Provide total_emissions or non-empty stages")
        total = sum_lifecycle_stages(stage_tuple, expected_unit=unit)
    else:
        total = _exact_decimal(total_emissions, "total_emissions")
    return LifecycleEmissionsObservation(
        lca_id=lca_id,
        commodity=commodity,
        total_emissions=total,
        unit=unit,
        boundary=boundary,
        measurement_methodology=measurement_methodology,
        stages=stage_tuple,
        **kwargs,
    )

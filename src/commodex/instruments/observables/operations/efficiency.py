"""Operational facility efficiency and heat-rate observations (Section 23)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from ..types import ObservationWindow
from .types import (
    FacilityKind,
    _freeze_meta,
    _non_negative_decimal,
    _opt_text,
    _opt_utc,
    _positive_decimal,
    _unit_ratio,
)

__all__ = (
    "OperationalEfficiencyObservation",
    "create_efficiency_observation",
    "compute_efficiency_from_io",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class OperationalEfficiencyObservation:
    """Immutable externally supplied thermal/conversion/compressor operational efficiency observation."""

    efficiency_id: str
    facility_id: str
    efficiency_ratio: Decimal
    facility_kind: FacilityKind | str = FacilityKind.POWER_PLANT
    heat_rate: Decimal | None = None
    heat_rate_unit: str | None = None
    ambient_temperature_c: Decimal | None = None
    load_factor: Decimal | None = None
    unit_id: str | None = None
    interval: ObservationWindow | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "efficiency_id", _text(self.efficiency_id, "efficiency_id"))
        object.__setattr__(self, "facility_id", _text(self.facility_id, "facility_id"))
        object.__setattr__(self, "efficiency_ratio", _unit_ratio(self.efficiency_ratio, "efficiency_ratio"))
        object.__setattr__(
            self,
            "facility_kind",
            self.facility_kind if isinstance(self.facility_kind, FacilityKind) else FacilityKind(str(self.facility_kind)),
        )
        if self.heat_rate is not None:
            object.__setattr__(self, "heat_rate", _positive_decimal(self.heat_rate, "heat_rate"))
            object.__setattr__(self, "heat_rate_unit", _text(self.heat_rate_unit or "MMBtu/MWh", "heat_rate_unit"))
        else:
            object.__setattr__(self, "heat_rate_unit", _opt_text(self.heat_rate_unit, "heat_rate_unit"))
        if self.ambient_temperature_c is not None:
            from .types import _exact_decimal

            object.__setattr__(
                self,
                "ambient_temperature_c",
                _exact_decimal(self.ambient_temperature_c, "ambient_temperature_c"),
            )
        if self.load_factor is not None:
            object.__setattr__(self, "load_factor", _unit_ratio(self.load_factor, "load_factor"))
        object.__setattr__(self, "unit_id", _opt_text(self.unit_id, "unit_id"))
        if self.interval is not None and not isinstance(self.interval, ObservationWindow):
            raise TypeError("interval must be an ObservationWindow or None")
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


def create_efficiency_observation(
    efficiency_id: str,
    *,
    facility_id: str,
    efficiency_ratio: Decimal | int | str,
    **kwargs: Any,
) -> OperationalEfficiencyObservation:
    """Create an immutable :class:`OperationalEfficiencyObservation`."""
    return OperationalEfficiencyObservation(
        efficiency_id=efficiency_id,
        facility_id=facility_id,
        efficiency_ratio=efficiency_ratio,  # type: ignore[arg-type]
        **kwargs,
    )


def compute_efficiency_from_io(
    useful_output: Decimal | int | str,
    energy_input: Decimal | int | str,
) -> Decimal:
    """Compute dimensionless conversion efficiency ``useful_output / energy_input`` in ``[0, 1]``."""
    out = _non_negative_decimal(useful_output, "useful_output")
    inp = _positive_decimal(energy_input, "energy_input")
    if out > inp:
        raise ValueError(f"useful_output ({out}) cannot exceed energy_input ({inp}) in identical energy units")
    return out / inp

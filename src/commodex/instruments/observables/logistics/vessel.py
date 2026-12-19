"""Externally supplied vessel metadata observations (Section 22).

Represents nominated or reported vessel records only; live vessel tracking / AIS streaming is out of scope.
"""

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
from .types import _freeze_meta, _opt_text, _opt_utc, _positive_decimal

__all__ = (
    "VesselClass",
    "VesselObservation",
    "create_vessel_observation",
)


class VesselClass(StrEnum):
    """Standardised vessel / carrier size class reference."""

    VLCC = "vlcc"
    SUEZMAX = "suezmax"
    AFRAMAX = "aframax"
    PANAMAX = "panamax"
    CAPESIZE = "capesize"
    SUPRAMAX = "supramax"
    HANDYSIZE = "handysize"
    LNG_CARRIER = "lng_carrier"
    LPG_CARRIER = "lpg_carrier"
    PRODUCT_TANKER = "product_tanker"
    CHEMICAL_TANKER = "chemical_tanker"
    BARGE = "barge"
    OTHER = "other"


@dataclass(frozen=True, slots=True, kw_only=True)
class VesselObservation:
    """Immutable externally supplied vessel nomination or voyage-record metadata."""

    vessel_id: str
    vessel_name: str
    vessel_class: VesselClass | str = VesselClass.OTHER
    imo_number: str | None = None
    flag_state: str | None = None
    deadweight: Decimal | None = None
    deadweight_unit: str | None = None
    cargo_capacity: Decimal | None = None
    cargo_capacity_unit: str | None = None
    shipment_id: str | None = None
    voyage_number: str | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "vessel_id", _text(self.vessel_id, "vessel_id"))
        object.__setattr__(self, "vessel_name", _text(self.vessel_name, "vessel_name"))
        object.__setattr__(
            self,
            "vessel_class",
            self.vessel_class if isinstance(self.vessel_class, VesselClass) else VesselClass(str(self.vessel_class)),
        )
        object.__setattr__(self, "imo_number", _opt_text(self.imo_number, "imo_number"))
        object.__setattr__(self, "flag_state", _opt_text(self.flag_state, "flag_state"))
        if self.deadweight is not None:
            object.__setattr__(self, "deadweight", _positive_decimal(self.deadweight, "deadweight"))
            object.__setattr__(self, "deadweight_unit", _text(self.deadweight_unit or "t", "deadweight_unit"))
        else:
            object.__setattr__(self, "deadweight_unit", _opt_text(self.deadweight_unit, "deadweight_unit"))
        if self.cargo_capacity is not None:
            object.__setattr__(self, "cargo_capacity", _positive_decimal(self.cargo_capacity, "cargo_capacity"))
            object.__setattr__(self, "cargo_capacity_unit", _text(self.cargo_capacity_unit or "", "cargo_capacity_unit"))
        else:
            object.__setattr__(self, "cargo_capacity_unit", _opt_text(self.cargo_capacity_unit, "cargo_capacity_unit"))
        object.__setattr__(self, "shipment_id", _opt_text(self.shipment_id, "shipment_id"))
        object.__setattr__(self, "voyage_number", _opt_text(self.voyage_number, "voyage_number"))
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


def create_vessel_observation(
    vessel_id: str,
    *,
    vessel_name: str,
    vessel_class: VesselClass | str = VesselClass.OTHER,
    **kwargs: Any,
) -> VesselObservation:
    """Create an immutable externally supplied :class:`VesselObservation`."""
    return VesselObservation(
        vessel_id=vessel_id,
        vessel_name=vessel_name,
        vessel_class=vessel_class,
        **kwargs,
    )

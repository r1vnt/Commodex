"""Discharge commencement and completion observations (Section 22.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ....core.calendar.durations import elapsed_hours
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import (
    _freeze_meta,
    _non_negative_decimal,
    _opt_text,
    _opt_utc,
    _req_utc,
)

__all__ = (
    "DischargeObservation",
    "record_discharge_commencement",
    "record_discharge_completion",
    "compute_discharge_duration_hours",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DischargeObservation:
    """Immutable externally supplied cargo discharge milestone observation (commencement & completion)."""

    discharge_id: str
    shipment_id: str
    port_id: str
    terminal_id: str | None = None
    nor_tendered_at: datetime | None = None
    nor_accepted_at: datetime | None = None
    hoses_connected_at: datetime | None = None
    commenced_at: datetime | None = None
    completed_at: datetime | None = None
    hoses_disconnected_at: datetime | None = None
    discharged_quantity: Decimal | None = None
    unit: str | None = None
    cargo_reference: str | None = None
    vessel_reference: str | None = None
    outturn_certificate_reference: str | None = None
    statement_of_facts_reference: str | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    published_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "discharge_id", _text(self.discharge_id, "discharge_id"))
        object.__setattr__(self, "shipment_id", _text(self.shipment_id, "shipment_id"))
        object.__setattr__(self, "port_id", _text(self.port_id, "port_id"))
        object.__setattr__(self, "terminal_id", _opt_text(self.terminal_id, "terminal_id"))
        nor_t = _opt_utc(self.nor_tendered_at, "nor_tendered_at")
        nor_a = _opt_utc(self.nor_accepted_at, "nor_accepted_at")
        h_conn = _opt_utc(self.hoses_connected_at, "hoses_connected_at")
        commenced = _opt_utc(self.commenced_at, "commenced_at")
        completed = _opt_utc(self.completed_at, "completed_at")
        h_disc = _opt_utc(self.hoses_disconnected_at, "hoses_disconnected_at")
        if commenced is not None and completed is not None and completed < commenced:
            raise ValueError("completed_at cannot precede commenced_at")
        if nor_t is not None and nor_a is not None and nor_a < nor_t:
            raise ValueError("nor_accepted_at cannot precede nor_tendered_at")
        if h_conn is not None and h_disc is not None and h_disc < h_conn:
            raise ValueError("hoses_disconnected_at cannot precede hoses_connected_at")
        object.__setattr__(self, "nor_tendered_at", nor_t)
        object.__setattr__(self, "nor_accepted_at", nor_a)
        object.__setattr__(self, "hoses_connected_at", h_conn)
        object.__setattr__(self, "commenced_at", commenced)
        object.__setattr__(self, "completed_at", completed)
        object.__setattr__(self, "hoses_disconnected_at", h_disc)
        if self.discharged_quantity is not None:
            object.__setattr__(
                self,
                "discharged_quantity",
                _non_negative_decimal(self.discharged_quantity, "discharged_quantity"),
            )
            object.__setattr__(self, "unit", _text(self.unit or "", "unit"))
        else:
            object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "cargo_reference", _opt_text(self.cargo_reference, "cargo_reference"))
        object.__setattr__(self, "vessel_reference", _opt_text(self.vessel_reference, "vessel_reference"))
        object.__setattr__(
            self,
            "outturn_certificate_reference",
            _opt_text(self.outturn_certificate_reference, "outturn_certificate_reference"),
        )
        object.__setattr__(
            self,
            "statement_of_facts_reference",
            _opt_text(self.statement_of_facts_reference, "statement_of_facts_reference"),
        )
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
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


def record_discharge_commencement(
    discharge_id: str,
    *,
    shipment_id: str,
    port_id: str,
    commenced_at: datetime,
    **kwargs: Any,
) -> DischargeObservation:
    """Create a :class:`DischargeObservation` anchored at externally observed discharge commencement."""
    return DischargeObservation(
        discharge_id=discharge_id,
        shipment_id=shipment_id,
        port_id=port_id,
        commenced_at=_req_utc(commenced_at, "commenced_at"),
        **kwargs,
    )


def record_discharge_completion(
    discharge_id: str,
    *,
    shipment_id: str,
    port_id: str,
    completed_at: datetime,
    commenced_at: datetime | None = None,
    discharged_quantity: Decimal | int | str | None = None,
    unit: str | None = None,
    **kwargs: Any,
) -> DischargeObservation:
    """Create a :class:`DischargeObservation` anchored at externally observed discharge completion."""
    return DischargeObservation(
        discharge_id=discharge_id,
        shipment_id=shipment_id,
        port_id=port_id,
        commenced_at=commenced_at,
        completed_at=_req_utc(completed_at, "completed_at"),
        discharged_quantity=discharged_quantity,  # type: ignore[arg-type]
        unit=unit,
        **kwargs,
    )


def compute_discharge_duration_hours(obs: DischargeObservation) -> Decimal:
    """Compute exact elapsed hours between discharge commencement and completion."""
    if not isinstance(obs, DischargeObservation):
        raise TypeError("obs must be a DischargeObservation")
    if obs.commenced_at is None or obs.completed_at is None:
        raise ValueError("Both commenced_at and completed_at are required to compute discharge duration")
    return elapsed_hours(obs.commenced_at, obs.completed_at, as_decimal=True)

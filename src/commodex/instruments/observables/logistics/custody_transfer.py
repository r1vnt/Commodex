"""Physical custody, title, and risk transfer observations (Section 22)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import (
    CustodyTransferBasis,
    _freeze_meta,
    _non_negative_decimal,
    _opt_text,
    _opt_utc,
    _req_utc,
)

__all__ = (
    "CustodyTransferObservation",
    "create_custody_transfer_observation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CustodyTransferObservation:
    """Immutable externally supplied custody/title/risk transfer event record."""

    transfer_id: str
    shipment_id: str
    transfer_timestamp: datetime
    location_id: str
    commodity: str
    quantity: Decimal
    unit: str
    basis: CustodyTransferBasis | str = CustodyTransferBasis.SHIP_FLANGE
    transfers_title: bool = True
    transfers_risk: bool = True
    transferor_reference: str | None = None
    transferee_reference: str | None = None
    measurement_ticket_reference: str | None = None
    inspector_reference: str | None = None
    bol_reference: str | None = None
    contract_reference: str | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    published_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "transfer_id", _text(self.transfer_id, "transfer_id"))
        object.__setattr__(self, "shipment_id", _text(self.shipment_id, "shipment_id"))
        object.__setattr__(self, "transfer_timestamp", _req_utc(self.transfer_timestamp, "transfer_timestamp"))
        object.__setattr__(self, "location_id", _text(self.location_id, "location_id"))
        object.__setattr__(self, "commodity", _text(self.commodity, "commodity"))
        object.__setattr__(self, "quantity", _non_negative_decimal(self.quantity, "quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(
            self,
            "basis",
            self.basis if isinstance(self.basis, CustodyTransferBasis) else CustodyTransferBasis(str(self.basis)),
        )
        if not isinstance(self.transfers_title, bool):
            raise TypeError("transfers_title must be a bool")
        if not isinstance(self.transfers_risk, bool):
            raise TypeError("transfers_risk must be a bool")
        object.__setattr__(self, "transferor_reference", _opt_text(self.transferor_reference, "transferor_reference"))
        object.__setattr__(self, "transferee_reference", _opt_text(self.transferee_reference, "transferee_reference"))
        object.__setattr__(
            self,
            "measurement_ticket_reference",
            _opt_text(self.measurement_ticket_reference, "measurement_ticket_reference"),
        )
        object.__setattr__(self, "inspector_reference", _opt_text(self.inspector_reference, "inspector_reference"))
        object.__setattr__(self, "bol_reference", _opt_text(self.bol_reference, "bol_reference"))
        object.__setattr__(self, "contract_reference", _opt_text(self.contract_reference, "contract_reference"))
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


def create_custody_transfer_observation(
    transfer_id: str,
    *,
    shipment_id: str,
    transfer_timestamp: datetime,
    location_id: str,
    commodity: str,
    quantity: Decimal | int | str,
    unit: str,
    basis: CustodyTransferBasis | str = CustodyTransferBasis.SHIP_FLANGE,
    **kwargs: Any,
) -> CustodyTransferObservation:
    """Create an immutable :class:`CustodyTransferObservation`."""
    return CustodyTransferObservation(
        transfer_id=transfer_id,
        shipment_id=shipment_id,
        transfer_timestamp=transfer_timestamp,
        location_id=location_id,
        commodity=commodity,
        quantity=quantity,  # type: ignore[arg-type]
        unit=unit,
        basis=basis,
        **kwargs,
    )

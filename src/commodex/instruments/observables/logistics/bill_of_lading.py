"""Bill-of-lading observations providing documentary pricing and payment anchors (Section 22.1)."""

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
    BillOfLadingStatus,
    _freeze_meta,
    _non_negative_decimal,
    _opt_text,
    _opt_utc,
    _req_date,
)

__all__ = (
    "BillOfLadingObservation",
    "create_bill_of_lading_observation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class BillOfLadingObservation:
    """Immutable externally supplied Bill-of-Lading record anchoring pricing periods and payment due dates."""

    bol_id: str
    bol_number: str
    shipment_id: str
    bol_date: date
    commodity: str
    quantity: Decimal
    unit: str
    load_port_id: str
    discharge_port_id: str | None = None
    bol_status: BillOfLadingStatus | str = BillOfLadingStatus.CLEAN
    issued_at: datetime | None = None
    vessel_reference: str | None = None
    shipper_reference: str | None = None
    consignee_reference: str | None = None
    notify_party_reference: str | None = None
    cargo_reference: str | None = None
    contract_reference: str | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    published_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "bol_id", _text(self.bol_id, "bol_id"))
        object.__setattr__(self, "bol_number", _text(self.bol_number, "bol_number"))
        object.__setattr__(self, "shipment_id", _text(self.shipment_id, "shipment_id"))
        object.__setattr__(self, "bol_date", _req_date(self.bol_date, "bol_date"))
        object.__setattr__(self, "commodity", _text(self.commodity, "commodity"))
        object.__setattr__(self, "quantity", _non_negative_decimal(self.quantity, "quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "load_port_id", _text(self.load_port_id, "load_port_id"))
        object.__setattr__(self, "discharge_port_id", _opt_text(self.discharge_port_id, "discharge_port_id"))
        object.__setattr__(
            self,
            "bol_status",
            self.bol_status if isinstance(self.bol_status, BillOfLadingStatus) else BillOfLadingStatus(str(self.bol_status)),
        )
        object.__setattr__(self, "issued_at", _opt_utc(self.issued_at, "issued_at"))
        object.__setattr__(self, "vessel_reference", _opt_text(self.vessel_reference, "vessel_reference"))
        object.__setattr__(self, "shipper_reference", _opt_text(self.shipper_reference, "shipper_reference"))
        object.__setattr__(self, "consignee_reference", _opt_text(self.consignee_reference, "consignee_reference"))
        object.__setattr__(self, "notify_party_reference", _opt_text(self.notify_party_reference, "notify_party_reference"))
        object.__setattr__(self, "cargo_reference", _opt_text(self.cargo_reference, "cargo_reference"))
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


def create_bill_of_lading_observation(
    bol_id: str,
    *,
    bol_number: str,
    shipment_id: str,
    bol_date: date,
    commodity: str,
    quantity: Decimal | int | str,
    unit: str,
    load_port_id: str,
    **kwargs: Any,
) -> BillOfLadingObservation:
    """Create an immutable :class:`BillOfLadingObservation`."""
    return BillOfLadingObservation(
        bol_id=bol_id,
        bol_number=bol_number,
        shipment_id=shipment_id,
        bol_date=bol_date,
        commodity=commodity,
        quantity=quantity,  # type: ignore[arg-type]
        unit=unit,
        load_port_id=load_port_id,
        **kwargs,
    )

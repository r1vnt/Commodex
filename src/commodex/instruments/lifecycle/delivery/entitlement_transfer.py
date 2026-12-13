"""Non-transport physical entitlement transfers (warrants, vault accounts, receipts, environmental registries)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.delivery import PhysicalDeliveryMechanism
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import TemporalPoint
from .base import DeliveryActionResult, compute_delivery_progress
from .types import (
    DeliveryId,
    DeliveryLifecycleStatus,
    DeliveryObligationState,
    DeliveryRecord,
)

__all__ = (
    "EntitlementTransferKind",
    "record_entitlement_transfer",
)


class EntitlementTransferKind(StrEnum):
    """Non-transportation physical discharge entitlements (Section 10.3)."""

    WARRANT_TRANSFER = "warrant_transfer"
    WAREHOUSE_RECEIPT = "warehouse_receipt"
    VAULT_TRANSFER = "vault_transfer"
    ACCOUNT_TRANSFER = "account_transfer"
    BOOK_TRANSFER = "book_transfer"
    REGISTRY_TRANSFER = "registry_transfer"
    SURRENDER = "surrender"
    RETIREMENT = "retirement"


_KIND_TO_MECHANISM: dict[EntitlementTransferKind, PhysicalDeliveryMechanism] = {
    EntitlementTransferKind.WARRANT_TRANSFER: PhysicalDeliveryMechanism.WAREHOUSE_WARRANT_TRANSFER,
    EntitlementTransferKind.WAREHOUSE_RECEIPT: PhysicalDeliveryMechanism.WAREHOUSE_RECEIPT,
    EntitlementTransferKind.VAULT_TRANSFER: PhysicalDeliveryMechanism.VAULT_OR_ACCOUNT_TRANSFER,
    EntitlementTransferKind.ACCOUNT_TRANSFER: PhysicalDeliveryMechanism.VAULT_OR_ACCOUNT_TRANSFER,
    EntitlementTransferKind.BOOK_TRANSFER: PhysicalDeliveryMechanism.BOOK_TRANSFER,
    EntitlementTransferKind.REGISTRY_TRANSFER: PhysicalDeliveryMechanism.REGISTRY_TRANSFER,
    EntitlementTransferKind.SURRENDER: PhysicalDeliveryMechanism.REGISTRY_TRANSFER,
    EntitlementTransferKind.RETIREMENT: PhysicalDeliveryMechanism.REGISTRY_TRANSFER,
}


def record_entitlement_transfer(
    state: DeliveryObligationState,
    *,
    delivery_id: DeliveryId | str,
    transfer_kind: EntitlementTransferKind | str,
    quantity: Decimal | int,
    quantity_unit: str,
    registry_or_custodian: str,
    entitlement_reference: str,
    transferred_at: TemporalPoint | datetime,
    source_id: str,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> DeliveryActionResult:
    """Discharge delivery quantity via warrant, receipt, vault, book, or registry entitlement transfer."""
    kind = EntitlementTransferKind(transfer_kind)
    qty = Decimal(quantity) if isinstance(quantity, int) else quantity
    rec = DeliveryRecord(
        delivery_id=DeliveryId(delivery_id),
        instrument_id=state.instrument_id,
        quantity=qty,
        quantity_unit=quantity_unit,
        delivered_at=transferred_at,  # type: ignore[arg-type]
        delivery_location=_text(registry_or_custodian, "registry_or_custodian"),
        mechanism=_KIND_TO_MECHANISM[kind],
        accepted_quantity=qty,
        status=DeliveryLifecycleStatus.ACCEPTED,
        document_references=(_text(entitlement_reference, "entitlement_reference"),),
        source_id=_text(source_id, "source_id"),
        published_at=published_at,  # type: ignore[arg-type]
        recorded_at=recorded_at,  # type: ignore[arg-type]
        payload={"entitlement_transfer_kind": kind.value, "entitlement_reference": entitlement_reference},
    )
    tentative = replace(state, records=(*state.records, rec), entitlement_transferred=True)
    progress = compute_delivery_progress(tentative)
    updated = replace(tentative, status=progress.derived_status)
    ev = create_observed_event(
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.PHYSICAL_SETTLEMENT,
        occurred_at=transferred_at,
        source_id=_text(source_id, "source_id"),
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=state.specification_version,
        payload={
            "obligation_id": state.obligation_id,
            "delivery_id": str(rec.delivery_id),
            "entitlement_transfer_kind": kind.value,
            "registry_or_custodian": registry_or_custodian,
            "entitlement_reference": entitlement_reference,
            "outstanding_quantity": progress.outstanding_quantity,
        },
    ).to_lifecycle_event()
    return DeliveryActionResult(state=updated, event=ev)

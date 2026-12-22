"""Future warehouse delivery or title transfer by warrant, receipt or book entry.

The delivery is discharged by transferring an entitlement at the warehouse
rather than by physical movement. Recording goes through the shared
lifecycle entitlement transfer; title passes separately (see
:mod:`.title_transfer`) when the terms say it passes with the warrant.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ....core.conventions.delivery import PhysicalDeliveryMechanism
from ...lifecycle.delivery import EntitlementTransferKind, record_entitlement_transfer
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .physical import ForwardDelivery, ForwardDeliveryObligation
from .windows import DeliveryWindow

__all__ = ["WarehouseTerms", "record_warehouse_transfer", "warehouse_obligation"]

_KINDS = (EntitlementTransferKind.WARRANT_TRANSFER, EntitlementTransferKind.WAREHOUSE_RECEIPT,
          EntitlementTransferKind.BOOK_TRANSFER, EntitlementTransferKind.VAULT_TRANSFER)
_MECHANISMS = {
    EntitlementTransferKind.WARRANT_TRANSFER: PhysicalDeliveryMechanism.WAREHOUSE_WARRANT_TRANSFER,
    EntitlementTransferKind.WAREHOUSE_RECEIPT: PhysicalDeliveryMechanism.WAREHOUSE_RECEIPT,
    EntitlementTransferKind.BOOK_TRANSFER: PhysicalDeliveryMechanism.BOOK_TRANSFER,
    EntitlementTransferKind.VAULT_TRANSFER: PhysicalDeliveryMechanism.VAULT_OR_ACCOUNT_TRANSFER,
}


@dataclass(frozen=True, slots=True)
class WarehouseTerms:
    warehouse_id: str
    transfer_kind: EntitlementTransferKind = EntitlementTransferKind.WARRANT_TRANSFER
    approved_warehouses: frozenset[str] = frozenset()
    brand_or_grade: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "warehouse_id", _text(self.warehouse_id, "warehouse_id"))
        kind = EntitlementTransferKind(self.transfer_kind)
        if kind not in _KINDS:
            raise ForwardValidationError(f"{kind.value} is not a warehouse transfer")
        object.__setattr__(self, "transfer_kind", kind)
        object.__setattr__(self, "approved_warehouses", frozenset(self.approved_warehouses) | {self.warehouse_id})


def warehouse_obligation(obligation_id: str, instrument_id: str, quantity: QuantityAmount, window: DeliveryWindow,
                         terms: WarehouseTerms, **obligation_terms) -> ForwardDeliveryObligation:
    return ForwardDeliveryObligation(obligation_id, instrument_id, quantity, window, terms.warehouse_id,
                                     mechanism=_MECHANISMS[terms.transfer_kind], mode="entitlement",
                                     grade_id=terms.brand_or_grade, **obligation_terms)


def record_warehouse_transfer(delivery: ForwardDelivery, terms: WarehouseTerms, *, delivery_id: str,
                              entitlement_reference: str, quantity: QuantityAmount, transferred_at: datetime,
                              source_id: str, warehouse_id: str | None = None) -> ForwardDelivery:
    warehouse = warehouse_id or terms.warehouse_id
    if warehouse not in terms.approved_warehouses:
        raise ForwardValidationError(f"{warehouse} is not an approved warehouse")
    if not delivery.obligation.window.contains(transferred_at):
        raise ForwardValidationError("The transfer falls outside the delivery window")
    quantity = quantity.to(delivery.obligation.quantity.unit)
    return delivery.applied(record_entitlement_transfer(
        delivery.state, delivery_id=delivery_id, transfer_kind=terms.transfer_kind, quantity=quantity.magnitude,
        quantity_unit=quantity.unit, registry_or_custodian=warehouse, entitlement_reference=entitlement_reference,
        transferred_at=transferred_at, source_id=source_id))

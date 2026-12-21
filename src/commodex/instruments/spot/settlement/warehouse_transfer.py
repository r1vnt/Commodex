"""Warehouse receipts and legal title are separate supplied facts."""

from ..contracts import WarehouseReceiptTransfer
from ..delivery import DeliveryLocations, create_delivery_obligation
from ..enums import DeliveryMechanism
from ..exceptions import SpotValidationError


def warehouse_obligation(contract, *, obligation_id, **options):
    transfer = contract.transfer
    if not isinstance(transfer, WarehouseReceiptTransfer):
        raise SpotValidationError("Expected a warehouse receipt transfer")
    options.setdefault("locations", DeliveryLocations(commercial=transfer.warehouse))
    return create_delivery_obligation(contract, obligation_id=obligation_id,
                                      mechanism=DeliveryMechanism.WAREHOUSE_TITLE_TRANSFER, **options)


def record_warehouse_title(plan, *, title_reference, **evidence):
    transfer = plan.contract.transfer
    if not isinstance(transfer, WarehouseReceiptTransfer) or title_reference != transfer.title_reference:
        raise SpotValidationError("Title evidence differs from the warehouse agreement")
    parties = plan.contract.parties
    documents = (*evidence.pop("document_references", ()), title_reference)
    action = plan.delivery.record_title(from_party=parties.seller.party_id, to_party=parties.buyer.party_id,
                                        document_references=documents, **evidence)
    return plan.with_delivery(action)

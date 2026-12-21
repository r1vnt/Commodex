"""Map commercial mechanisms to Lifecycle operations without guessing cargo milestones."""

from ....core.conventions.delivery import PhysicalDeliveryMechanism as CoreMethod
from ...lifecycle.delivery import EntitlementTransferKind
from ..enums import DeliveryMechanism
from ..exceptions import SpotValidationError

_METHODS = {
    DeliveryMechanism.PIPELINE: CoreMethod.PIPELINE_DELIVERY,
    DeliveryMechanism.GRID: CoreMethod.GRID_DELIVERY,
    DeliveryMechanism.TRUCK: CoreMethod.TRUCK_DELIVERY,
    DeliveryMechanism.RAIL: CoreMethod.RAIL_DELIVERY,
    DeliveryMechanism.CARGO_LOADING: CoreMethod.VESSEL_LOADING,
    DeliveryMechanism.CARGO_DISCHARGE: CoreMethod.VESSEL_DISCHARGE,
    DeliveryMechanism.TERMINAL_TRANSFER: CoreMethod.TERMINAL_TRANSFER,
    DeliveryMechanism.WAREHOUSE_TITLE_TRANSFER: CoreMethod.WAREHOUSE_RECEIPT,
    DeliveryMechanism.REGISTRY: CoreMethod.REGISTRY_TRANSFER,
    DeliveryMechanism.BOOK_ENTRY: CoreMethod.BOOK_TRANSFER,
    DeliveryMechanism.ALLOCATED_BULLION: CoreMethod.VAULT_OR_ACCOUNT_TRANSFER,
    DeliveryMechanism.UNALLOCATED_BULLION: CoreMethod.VAULT_OR_ACCOUNT_TRANSFER,
}

TRANSFER_KINDS = {
    DeliveryMechanism.WAREHOUSE_TITLE_TRANSFER: EntitlementTransferKind.WAREHOUSE_RECEIPT,
    DeliveryMechanism.REGISTRY: EntitlementTransferKind.REGISTRY_TRANSFER,
    DeliveryMechanism.BOOK_ENTRY: EntitlementTransferKind.BOOK_TRANSFER,
    DeliveryMechanism.ALLOCATED_BULLION: EntitlementTransferKind.VAULT_TRANSFER,
    DeliveryMechanism.UNALLOCATED_BULLION: EntitlementTransferKind.ACCOUNT_TRANSFER,
}


def resolve_delivery_method(contracted: str | None, selected: DeliveryMechanism) -> CoreMethod | str:
    selected = DeliveryMechanism(selected)
    method = _METHODS.get(selected, selected.value)
    allowed = {selected.value, str(method)}
    if selected in (DeliveryMechanism.CARGO_LOADING, DeliveryMechanism.CARGO_DISCHARGE):
        allowed.add("cargo")
    if selected in (DeliveryMechanism.WAREHOUSE_COLLECTION, DeliveryMechanism.WAREHOUSE_TITLE_TRANSFER):
        allowed.add("warehouse")
    if contracted and contracted not in allowed:
        raise SpotValidationError("Delivery mechanism conflicts with the contract")
    return method

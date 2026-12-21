"""Reuse validated registry confirmations without treating purchase as retirement."""

from dataclasses import replace

from ..contracts import CertificateTransfer
from ..delivery import DeliveryLocations, create_delivery_obligation
from ..enums import DeliveryMechanism
from ..environmental import RegistrySettlement
from ..exceptions import SpotValidationError
from ..references import LocationReference


def registry_obligation(contract, *, obligation_id, **options):
    if not isinstance(contract.transfer, CertificateTransfer):
        raise SpotValidationError("Expected certificate transfer terms")
    options.setdefault("locations", DeliveryLocations(commercial=LocationReference(location_id=contract.transfer.registry_id)))
    return create_delivery_obligation(contract, obligation_id=obligation_id, mechanism=DeliveryMechanism.REGISTRY, **options)


def link_registry_settlement(plan, registry: RegistrySettlement):
    if (registry.spot.contract != plan.contract or registry.obligation_id != plan.delivery.state.obligation_id
            or len(plan.payments) != 1):
        raise SpotValidationError("Registry settlement belongs to another contract or obligation")
    due = plan.payments[0].obligation
    cash = registry.payment
    if (cash.obligation_id, cash.amount, cash.currency, cash.payer_id, cash.receiver_id, cash.due_date) != (
        due.obligation_id, due.due_amount, due.currency, due.payer.party_id, due.receiver.party_id, due.due_date
    ):
        raise SpotValidationError("Registry payment differs from contractual consideration")
    if registry.events[:len(plan.events)] != plan.events:
        raise SpotValidationError("Cannot replace earlier registry evidence")
    return replace(plan, delivery=registry.delivery, events=registry.events)

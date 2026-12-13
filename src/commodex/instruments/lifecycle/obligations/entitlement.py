"""Entitlements use Core physical obligations with an explicit transfer mechanism."""

from ....core.conventions.settlement.physical import PhysicalDeliveryMechanism, PhysicalDischargeMode
from .creation import link_obligation


def link_entitlement(state, obligation, *, event, mechanism, condition_id=None):
    transfer = PhysicalDeliveryMechanism(mechanism)
    if transfer.discharge_mode != PhysicalDischargeMode.ENTITLEMENT_OR_TITLE_TRANSFER:
        raise ValueError("Expected a title or entitlement transfer")
    return link_obligation(state, obligation, event=event, mechanism=transfer, condition_id=condition_id)

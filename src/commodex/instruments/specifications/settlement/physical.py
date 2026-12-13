"""Classify Core delivery mechanisms without performing a transfer."""

from .enums import (
    AlternativeSettlementMechanism, PhysicalDeliveryMechanism, PhysicalDischargeMode,
    SettlementOutcome,
)

DeliveryMechanism = PhysicalDeliveryMechanism | AlternativeSettlementMechanism


def physical_outcome(mechanism: DeliveryMechanism | None) -> SettlementOutcome:
    if isinstance(mechanism, AlternativeSettlementMechanism):
        if mechanism is AlternativeSettlementMechanism.BOOK_TRANSFER:
            return SettlementOutcome.COMMODITY_ENTITLEMENT_TRANSFER
        if mechanism not in (
            AlternativeSettlementMechanism.EXCHANGE_FOR_PHYSICAL,
            AlternativeSettlementMechanism.ALTERNATIVE_DELIVERY_PROCEDURE,
            AlternativeSettlementMechanism.MUTUALLY_AGREED_ALTERNATIVE_DELIVERY,
        ):
            raise ValueError("Expected a physical alternative settlement mechanism")
    elif mechanism is not None:
        if not isinstance(mechanism, PhysicalDeliveryMechanism):
            raise TypeError("Expected a Core delivery mechanism")
        if mechanism.discharge_mode is PhysicalDischargeMode.ENTITLEMENT_OR_TITLE_TRANSFER:
            return SettlementOutcome.COMMODITY_ENTITLEMENT_TRANSFER
    return SettlementOutcome.PHYSICAL_DELIVERY

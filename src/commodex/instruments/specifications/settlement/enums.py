"""Core settlement classifications and possible contractual results."""

from enum import StrEnum

from ....core.conventions.settlement import (
    AlternativeSettlementMechanism, PhysicalDeliveryMechanism, PhysicalDischargeMode,
    SettlementEvent, SettlementMethod,
)
from ..enums import SettlementType


class SettlementOutcome(StrEnum):
    CASH_OBLIGATION = "cash_obligation"
    PHYSICAL_DELIVERY = "physical_delivery"
    COMMODITY_ENTITLEMENT_TRANSFER = "commodity_entitlement_transfer"
    FUTURES_POSITION_CREATION = "futures_position_creation"
    MULTIPLE_OBLIGATIONS = "multiple_obligations"
    CONDITIONAL_ELECTION = "conditional_election"
    PROVISIONAL_PAYMENT = "provisional_payment"
    FINAL_PAYMENT_ADJUSTMENT = "final_payment_adjustment"

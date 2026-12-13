"""Enumerated vocabularies for contractual commercial term specifications."""

from __future__ import annotations

from enum import StrEnum

from ....core.conventions.contract.enums import (
    ExtensionType,
    MakeUpPricingBasis,
    NoticeDayCountUnit,
    NoticeType,
    OptionHolder,
    SwingPeriodUnit,
    TakeOrPayShortfallTreatment,
    TerminationTriggerType,
)
from ....core.conventions.delivery.enums import (
    BilateralDeliveryTermType,
    DocumentCategory,
    Incoterm2020,
    LocationType,
    PartyRole,
    RiskTransferTrigger,
    TitleTransferTrigger,
)
from ....core.conventions.payment.enums import (
    PaymentAnchorType,
    PaymentLagUnit,
    PaymentTermType,
)
from ....core.conventions.settlement.exceptions_policy import (
    DisruptionResponseAction,
    SettlementDisruptionType,
)
from ....core.conventions.settlement.physical import PhysicalDeliveryMechanism

__all__ = [
    "BilateralDeliveryTermType",
    "CapacityFirmness",
    "CapacityType",
    "CarryForwardDirection",
    "DisruptionResponseAction",
    "DocumentCategory",
    "ExtensionType",
    "Incoterm2020",
    "LocationType",
    "MakeUpPricingBasis",
    "NoticeDayCountUnit",
    "NoticeType",
    "OptionHolder",
    "PartyRole",
    "PaymentAnchorType",
    "PaymentLagUnit",
    "PaymentTermType",
    "PhysicalDeliveryMechanism",
    "RiskTransferTrigger",
    "SettlementDisruptionType",
    "StorageFacilityType",
    "SwingPeriodUnit",
    "TakeOrPayShortfallTreatment",
    "TerminationTriggerType",
    "TitleTransferTrigger",
]


class CarryForwardDirection(StrEnum):
    """Permitted temporal direction for quantity carry-forward rights."""

    FORWARD = "forward"
    BACKWARD = "backward"
    BOTH = "both"


class StorageFacilityType(StrEnum):
    """Physical commodity storage facility categories."""

    UNDERGROUND_GAS = "underground_gas"
    DEPLETED_FIELD = "depleted_field"
    SALT_CAVERN = "salt_cavern"
    AQUIFER = "aquifer"
    TANK_FARM = "tank_farm"
    LNG_TANK = "lng_tank"
    WAREHOUSE = "warehouse"
    SILO = "silo"
    BATTERY = "battery"
    HYDRO_RESERVOIR = "hydro_reservoir"
    CUSTOM = "custom"


class CapacityType(StrEnum):
    """Contractual transport or infrastructure capacity categories."""

    TRANSPORTATION = "transportation"
    PIPELINE = "pipeline"
    TRANSMISSION = "transmission"
    TERMINAL = "terminal"
    LNG_REGASIFICATION = "lng_regasification"
    LNG_LIQUEFACTION = "lng_liquefaction"
    INTERCONNECTOR = "interconnector"
    SHIPPING_CHARTER = "shipping_charter"
    RAIL_CAPACITY = "rail_capacity"
    CUSTOM = "custom"


class CapacityFirmness(StrEnum):
    """Firmness and curtailment priority of contracted infrastructure capacity."""

    FIRM = "firm"
    INTERRUPTIBLE = "interruptible"
    CONDITIONAL_FIRM = "conditional_firm"
    BACKHAUL = "backhaul"
    DAY_AHEAD_FIRM = "day_ahead_firm"

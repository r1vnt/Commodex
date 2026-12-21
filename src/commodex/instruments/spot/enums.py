"""Independent spot classifications. Provisional pricing is a separate flag on PricingTerms."""

from enum import StrEnum
from typing import Literal, TypeAlias

from ...core.conventions.trade.enums import ExecutionMethod, TradeDirection
from ..base.enums import PriceType
from ..specifications.enums import CommoditySector, MarketType

# Industrial groups several narrower sectors in the Specifications taxonomy.
SpotSector: TypeAlias = CommoditySector | Literal["industrial"]


class SpotContractType(StrEnum):
    PHYSICAL = "physical"
    CERTIFICATE = "certificate"
    WAREHOUSE_RECEIPT = "warehouse_receipt"
    SERVICE = "service"
    CUSTOM = "custom"


class SettlementMethod(StrEnum):
    PHYSICAL_DELIVERY = "physical_delivery"
    TITLE_TRANSFER = "title_transfer"
    REGISTRY_TRANSFER = "registry_transfer"
    WAREHOUSE_TRANSFER = "warehouse_transfer"


class DeliveryMechanism(StrEnum):
    CARGO_LOADING = "cargo_loading"
    CARGO_DISCHARGE = "cargo_discharge"
    WAREHOUSE_COLLECTION = "warehouse_collection"
    WAREHOUSE_TITLE_TRANSFER = "warehouse_title_transfer"
    TANK_TO_TANK = "tank_to_tank"
    TERMINAL_TRANSFER = "terminal_transfer"
    ALLOCATED_BULLION = "allocated_bullion"
    UNALLOCATED_BULLION = "unallocated_bullion"
    DIRECT_HANDOVER = "direct_handover"
    CARGO = "cargo"
    PIPELINE = "pipeline"
    GRID = "grid"
    WAREHOUSE = "warehouse"
    TRUCK = "truck"
    RAIL = "rail"
    REGISTRY = "registry"
    BOOK_ENTRY = "book_entry"
    SERVICE = "service"
    CUSTOM = "custom"


class DeliveryTiming(StrEnum):
    IMMEDIATE = "immediate"
    SAME_DAY = "same_day"
    WITHIN_DAY = "within_day"
    NEXT_DAY = "next_day"
    DAY_AHEAD = "day_ahead"
    WEEKEND = "weekend"
    NEXT_BUSINESS_DAY = "next_business_day"
    PROMPT = "prompt"
    ROLLING_SPOT = "rolling_spot"
    CARGO_WINDOW = "cargo_window"
    CUSTOM = "custom"


class QuantityBasis(StrEnum):
    FIXED = "fixed"
    NOMINATED = "nominated"
    METERED = "metered"
    MEASURED = "measured"
    ACCEPTED = "accepted"
    DELIVERED = "delivered"
    PAYABLE = "payable"


class PaymentMethod(StrEnum):
    ADVANCE = "advance"
    DELIVERY = "delivery"
    INVOICE = "invoice"
    DEFERRED = "deferred"


__all__ = [
    "TradeDirection", "PriceType", "CommoditySector", "SpotSector", "MarketType", "SpotContractType",
    "ExecutionMethod", "SettlementMethod", "DeliveryMechanism", "DeliveryTiming", "QuantityBasis", "PaymentMethod",
]

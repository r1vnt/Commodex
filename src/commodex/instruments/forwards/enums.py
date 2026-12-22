"""Independent forward classifications shared with Base and Core where applicable."""

from enum import StrEnum

from ...core.conventions.trade.enums import PositionDirection, TradeDirection
from ..base.enums import InstrumentType, PriceType
from ..specifications.enums import MarketType


class ForwardContractType(StrEnum):
    """Structural form of a commitment, independent of its settlement mechanism."""

    OUTRIGHT = "outright"
    STRIP = "strip"
    SPREAD = "spread"
    LINKED = "linked"
    MULTI_LEG = "multi_leg"


class ForwardSettlementMethod(StrEnum):
    PHYSICAL = "physical"
    CASH = "cash"
    NON_DELIVERABLE = "non_deliverable"
    REGISTRY = "registry"


class PriceDetermination(StrEnum):
    AT_EXECUTION = "at_execution"
    FUTURE_FIXING = "future_fixing"
    AVERAGE = "average"
    PROVISIONAL = "provisional"


class ForwardQuantityBasis(StrEnum):
    FIXED = "fixed"
    VARIABLE = "variable"
    NOMINATED = "nominated"
    SCHEDULED = "scheduled"
    METERED = "metered"


class ForwardDeliveryType(StrEnum):
    SINGLE_DATE = "single_date"
    INTERVAL = "interval"
    CARGO_WINDOW = "cargo_window"
    MULTI_PERIOD = "multi_period"


class ForwardExecutionMethod(StrEnum):
    BILATERAL = "bilateral"
    BROKERED = "brokered"
    ELECTRONIC = "electronic"
    ORGANISED_MARKET = "organised_market"


class ClearingMethod(StrEnum):
    UNCLEARED = "uncleared"
    CENTRALLY_CLEARED = "centrally_cleared"


class ForwardFlexibility(StrEnum):
    FIRM = "firm"
    CONDITIONAL = "conditional"
    INTERRUPTIBLE = "interruptible"
    ELECTIVE = "elective"


class ForwardCurrencyBasis(StrEnum):
    SINGLE_CURRENCY = "single_currency"
    FOREIGN_CURRENCY = "foreign_currency"
    MULTI_CURRENCY = "multi_currency"


ForwardPricingMethod = PriceType
ForwardStructure = ForwardContractType

__all__ = [
    "InstrumentType", "MarketType", "PositionDirection", "TradeDirection", "ForwardPricingMethod",
    "ForwardContractType", "ForwardStructure", "ForwardSettlementMethod", "PriceDetermination",
    "ForwardQuantityBasis", "ForwardDeliveryType", "ForwardExecutionMethod", "ClearingMethod",
    "ForwardFlexibility", "ForwardCurrencyBasis",
]

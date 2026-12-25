"""Futures enumerations: the classification dimensions and the states of trades, holdings and delivery."""

from __future__ import annotations

from enum import StrEnum

from ..base.enums import InstrumentType

__all__ = [
    "AccountType",
    "AdjustmentMethod",
    "AssignmentMethod",
    "ContractSizeClass",
    "ContractVariant",
    "DeliveryStage",
    "DeliveryStyle",
    "DifferentialBasis",
    "FinalPriceSource",
    "FinalSettlementStyle",
    "FuturesStructure",
    "HoldingStatus",
    "InstrumentType",
    "LimitMeasure",
    "LimitScope",
    "ListingStatus",
    "LotMethod",
    "MaturityType",
    "PinnedPrice",
    "PositionEffect",
    "PositionEventKind",
    "TradeSide",
    "VariationFrequency",
    "VariationTreatment",
]


class FinalSettlementStyle(StrEnum):
    PHYSICAL = "physical"
    CASH = "cash"
    ELECTIVE = "elective"  # the holder elects physical or cash under the rules


class VariationTreatment(StrEnum):
    SETTLED_TO_MARKET = "settled_to_market"  # variation settles the exposure; the position is reset daily
    COLLATERALISED_TO_MARKET = "collateralised_to_market"  # variation is collateral; the exposure stays open


class FinalPriceSource(StrEnum):
    EXCHANGE_SETTLEMENT = "exchange_settlement"
    INDEX_FIXING = "index_fixing"
    PERIOD_AVERAGE = "period_average"
    AUCTION = "auction"


class MaturityType(StrEnum):
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    SEASONAL = "seasonal"
    ANNUAL = "annual"
    WEEKLY = "weekly"
    DAILY = "daily"
    DAILY_PROMPT = "daily_prompt"  # e.g. LME prompt dates


class DeliveryStyle(StrEnum):
    SINGLE_WINDOW = "single_window"
    FULL_PERIOD = "full_period"  # delivery across the whole period, e.g. power and gas
    WARRANT_TRANSFER = "warrant_transfer"
    REGISTRY_TRANSFER = "registry_transfer"


class ContractSizeClass(StrEnum):
    STANDARD = "standard"
    MINI = "mini"
    MICRO = "micro"


class FuturesStructure(StrEnum):
    OUTRIGHT = "outright"
    SPREAD = "spread"
    STRIP = "strip"
    MULTI_LEG = "multi_leg"


class ListingStatus(StrEnum):
    PROJECTED = "projected"  # expected under the listing rules, not yet listed
    LISTED = "listed"  # listed, trading not yet open
    TRADING = "trading"
    SUSPENDED = "suspended"
    EXPIRED = "expired"
    DELISTED = "delisted"


class HoldingStatus(StrEnum):
    OPEN = "open"
    FLAT = "flat"  # offset to zero before expiry
    IN_DELIVERY = "in_delivery"  # physical contracts held through expiry, awaiting delivery
    EXPIRED = "expired"  # closed at expiry by final settlement


class DeliveryStage(StrEnum):
    NONE = "none"
    NOTICE = "notice"
    INTENTION = "intention"
    ASSIGNED = "assigned"
    TENDERED = "tendered"
    DELIVERED = "delivered"
    INVOICED = "invoiced"
    COMPLETED = "completed"
    FAILED = "failed"


class AdjustmentMethod(StrEnum):
    """How a continuous series bridges the gap at each roll."""

    UNADJUSTED = "unadjusted"
    BACKWARD_DIFFERENCE = "backward_difference"
    BACKWARD_RATIO = "backward_ratio"
    FORWARD_DIFFERENCE = "forward_difference"
    FORWARD_RATIO = "forward_ratio"


class TradeSide(StrEnum):
    BUY = "buy"
    SELL = "sell"

    @property
    def sign(self) -> int:
        return 1 if self is TradeSide.BUY else -1


class VariationFrequency(StrEnum):
    DAILY = "daily"
    INTRADAY_AND_DAILY = "intraday_and_daily"


class ContractVariant(StrEnum):
    """The contract variants of ``futures.contracts``; one contract may combine several."""

    PHYSICAL = "physical"
    CASH_SETTLED = "cash_settled"
    AVERAGE_PRICE = "average_price"
    DIFFERENTIAL = "differential"
    DELIVERY_PERIOD = "delivery_period"
    DAILY_PROMPT = "daily_prompt"
    SIZE_VARIANT = "size_variant"


class AssignmentMethod(StrEnum):
    """How the clearing house matches tendered deliveries to long holdings."""

    PRO_RATA = "pro_rata"
    OLDEST_LONG = "oldest_long"  # longest-held open long position first
    RANDOM = "random"
    CLEARING_HOUSE_ALLOCATION = "clearing_house_allocation"  # under the clearing house's own published method


class PinnedPrice(StrEnum):
    """Which price of a pinned reference contract is used."""

    FINAL_SETTLEMENT = "final_settlement"
    DAILY_SETTLEMENT = "daily_settlement"


class DifferentialBasis(StrEnum):
    """What a differential contract is a spread for."""

    LOCATION = "location"
    GRADE = "grade"
    TIME = "time"
    PRICING_METHOD = "pricing_method"


class AccountType(StrEnum):
    NET = "net"  # a purchase offsets an open short, and vice versa
    GROSS = "gross"  # long and short contracts are held together until explicitly offset


class PositionEventKind(StrEnum):
    TRADE = "trade"
    REVERSAL = "reversal"  # undoes an earlier event (bust, or the first half of a correction)
    TRANSFER_OUT = "transfer_out"
    TRANSFER_IN = "transfer_in"
    EXCHANGE_FOR_RELATED = "exchange_for_related"
    OFFSET = "offset"  # gross account: long and short closed together
    DELIVERY_ASSIGNMENT = "delivery_assignment"
    OPTION_EXERCISE = "option_exercise"
    CASH_EXPIRY = "cash_expiry"
    CASCADE_OUT = "cascade_out"  # parent contracts closed at expiry by a cascade
    CASCADE_IN = "cascade_in"  # child contracts opened by a cascade, at the parent's final price
    EARLY_TERMINATION = "early_termination"  # closed before expiry at a supplied price


class PositionEffect(StrEnum):
    OPEN = "open"
    CLOSE = "close"


class LotMethod(StrEnum):
    FIFO = "fifo"
    LIFO = "lifo"
    AVERAGE = "average"
    SPECIFIED = "specified"


class LimitScope(StrEnum):
    SPOT_MONTH = "spot_month"
    SINGLE_MONTH = "single_month"
    ALL_MONTHS = "all_months"


class LimitMeasure(StrEnum):
    NET = "net"  # |long - short|
    EACH_SIDE = "each_side"  # long and short compared separately

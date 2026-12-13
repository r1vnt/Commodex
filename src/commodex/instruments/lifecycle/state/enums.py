"""Independent instrument state dimensions."""

from enum import StrEnum, auto

from ..trading.trading_status import TradingLifecycleStatus as TradingState


class StateDimension(StrEnum):
    CONTRACTUAL = auto()
    LISTING = auto()
    TRADING = auto()
    EXERCISE = auto()
    PRICING = auto()
    DELIVERY = auto()
    SETTLEMENT = auto()
    PAYMENT = auto()
    OBLIGATION = auto()
    RECORD = auto()


class ContractualState(StrEnum):
    CREATED = auto()
    EFFECTIVE = auto()
    MATURED = auto()
    TERMINATED = auto()


class ListingState(StrEnum):
    UNLISTED = auto()
    LISTED = auto()
    SUSPENDED = auto()
    DELISTED = auto()


class ExerciseState(StrEnum):
    NOT_APPLICABLE = auto()
    PENDING = auto()
    ELIGIBLE = auto()
    EXERCISED = auto()
    LAPSED = auto()


class PricingState(StrEnum):
    NOT_STARTED = auto()
    IN_PROGRESS = auto()
    PROVISIONAL = auto()
    FINALISED = auto()
    NOT_APPLICABLE = auto()


class DeliveryState(StrEnum):
    NOT_APPLICABLE = auto()
    PENDING = auto()
    IN_PROGRESS = auto()
    PARTIAL = auto()
    COMPLETE = auto()


class SettlementState(StrEnum):
    PENDING = auto()
    PROVISIONAL = auto()
    DUE = auto()
    PARTIAL = auto()
    COMPLETE = auto()
    NOT_APPLICABLE = auto()


class PaymentState(StrEnum):
    PENDING = auto()
    DUE = auto()
    PARTIAL = auto()
    OVERDUE = auto()
    PAID = auto()
    NOT_APPLICABLE = auto()


class ObligationState(StrEnum):
    CONTINGENT = auto()
    OUTSTANDING = auto()
    DISCHARGED = auto()


class RecordState(StrEnum):
    ACTIVE = auto()
    SUPERSEDED = auto()
    ARCHIVED = auto()


STATE_TYPES = {
    StateDimension.CONTRACTUAL: ContractualState,
    StateDimension.LISTING: ListingState,
    StateDimension.TRADING: TradingState,
    StateDimension.EXERCISE: ExerciseState,
    StateDimension.PRICING: PricingState,
    StateDimension.DELIVERY: DeliveryState,
    StateDimension.SETTLEMENT: SettlementState,
    StateDimension.PAYMENT: PaymentState,
    StateDimension.OBLIGATION: ObligationState,
    StateDimension.RECORD: RecordState,
}

"""Enumerations for reusable contractual convention attributes."""

from __future__ import annotations

from enum import StrEnum

__all__ = [
    "ExerciseMethod",
    "ExerciseOutcomeType",
    "ExerciseStyle",
    "ExpiryRuleType",
    "ExtensionType",
    "MakeUpPricingBasis",
    "NoticeDayCountUnit",
    "NoticeType",
    "OptionHolder",
    "SwingPeriodUnit",
    "TakeOrPayShortfallTreatment",
    "TerminationTriggerType",
]


class ExerciseStyle(StrEnum):
    """Contractual timing rule governing when an option may be exercised."""

    AMERICAN = "american"
    EUROPEAN = "european"
    BERMUDAN = "bermudan"
    CUSTOM = "custom"


class ExerciseMethod(StrEnum):
    """Mechanism by which an option exercise instruction is triggered."""

    MANUAL = "manual"
    AUTOMATIC = "automatic"
    CONDITIONAL = "conditional"


class ExerciseOutcomeType(StrEnum):
    """Contractual obligation or position generated upon valid exercise."""

    CASH_PAYMENT = "cash_payment"
    PHYSICAL_OBLIGATION = "physical_obligation"
    FUTURES_POSITION = "futures_position"
    FORWARD_POSITION = "forward_position"
    SWAP_POSITION = "swap_position"
    CUSTOM = "custom"


class ExpiryRuleType(StrEnum):
    """Contract-specific expiry definition family (dates resolved by Calendar)."""

    FIXED_DATE = "fixed_date"
    RELATIVE_TO_DELIVERY_MONTH = "relative_to_delivery_month"
    RELATIVE_TO_DELIVERY_START = "relative_to_delivery_start"
    LAST_TRADING_DAY = "last_trading_day"
    BUSINESS_DAY_OFFSET = "business_day_offset"
    EXCHANGE_SCHEDULE = "exchange_schedule"
    CUSTOM = "custom"


class NoticeType(StrEnum):
    """Category of contractual notice required during the contract lifecycle."""

    FIRST_NOTICE = "first_notice"
    LAST_NOTICE = "last_notice"
    DELIVERY_NOTICE = "delivery_notice"
    EXERCISE_NOTICE = "exercise_notice"
    TERMINATION_NOTICE = "termination_notice"
    EXTENSION_NOTICE = "extension_notice"
    OPTIONALITY_ELECTION = "optionality_election"
    SWING_NOMINATION = "swing_nomination"
    MAKE_UP_NOTICE = "make_up_notice"
    CUSTOM = "custom"


class NoticeDayCountUnit(StrEnum):
    """Time unit used to express contractual notice and expiry offsets."""

    CALENDAR_DAYS = "calendar_days"
    BUSINESS_DAYS = "business_days"
    HOURS = "hours"


class TerminationTriggerType(StrEnum):
    """Contractual basis on which a contract may terminate."""

    MATURITY = "maturity"
    MUTUAL_TERMINATION = "mutual_termination"
    CONTRACTUAL_EARLY_TERMINATION = "contractual_early_termination"
    OPTIONAL_BREAK_CLAUSE = "optional_break_clause"
    EVENT_OF_DEFAULT = "event_of_default"
    FORCE_MAJEURE = "force_majeure"
    ILLEGALITY_OR_REGULATORY = "illegality_or_regulatory"
    CUSTOM = "custom"


class ExtensionType(StrEnum):
    """Contractual renewal or extension convention."""

    NONE = "none"
    MUTUAL_EXTENSION = "mutual_extension"
    AUTO_RENEWAL = "auto_renewal"
    EVERGREEN = "evergreen"
    BUYER_OPTION = "buyer_option"
    SELLER_OPTION = "seller_option"
    CUSTOM = "custom"


class OptionHolder(StrEnum):
    """Contractual party holding an election, notice, or optionality right."""

    BUYER = "buyer"
    SELLER = "seller"
    MUTUAL = "mutual"
    EITHER_PARTY = "either_party"
    HOLDER = "holder"
    WRITER = "writer"


class TakeOrPayShortfallTreatment(StrEnum):
    """Contractual treatment of quantities taken below the take-or-pay minimum."""

    CASH_SHORTFALL_PAYMENT = "cash_shortfall_payment"
    DEFERRED_MAKE_UP_CREDIT = "deferred_make_up_credit"
    COMBINED_PAYMENT_AND_MAKE_UP = "combined_payment_and_make_up"
    CONTRACTUAL_PENALTY = "contractual_penalty"
    CUSTOM = "custom"


class MakeUpPricingBasis(StrEnum):
    """Contractual pricing convention applied when make-up volumes are taken."""

    ORIGINAL_CONTRACT_PRICE = "original_contract_price"
    CURRENT_PERIOD_PRICE = "current_period_price"
    PRICE_DIFFERENTIAL_TRUE_UP = "price_differential_true_up"
    FORMULA_REFERENCE = "formula_reference"
    CUSTOM = "custom"


class SwingPeriodUnit(StrEnum):
    """Delivery period granularity for swing, take-or-pay, and make-up rights."""

    HOURLY = "hourly"
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    SEASONAL = "seasonal"
    ANNUAL = "annual"
    CONTRACT_PERIOD = "contract_period"

"""Swap enumerations: the classification dimensions, leg kinds, and contract and period states.

A swap's contract state is deliberately simple (created, active, terminated,
completed). Fixing, determination and payment progress live on each leg
period instead, because a monthly swap routinely has February fixings in
progress while January's payment is still due.
"""

from __future__ import annotations

from enum import StrEnum

from ..base.enums import InstrumentType

__all__ = [
    "AmendmentKind",
    "AmountStatus",
    "ClearingStatus",
    "CommonPricing",
    "ConfirmationStatus",
    "ContractState",
    "CurrencyTreatment",
    "FeatureKind",
    "FeeKind",
    "FxApplication",
    "FxConversionKind",
    "InstrumentType",
    "LegKind",
    "LegStructure",
    "NetRounding",
    "PartlyFixedTreatment",
    "PaymentClass",
    "PaymentMethod",
    "PaymentTiming",
    "PeriodChange",
    "PeriodDeterminationState",
    "PeriodFixingState",
    "PeriodPaymentState",
    "PriceDetermination",
    "QuantityKind",
    "RateBasis",
    "ReferenceType",
    "RoundingPoint",
    "SettlementStyle",
    "SwapPeriodState",
]


class AmountStatus(StrEnum):
    """How final a calculated amount is. Only ``RESOLVED`` amounts are payable as final."""

    RESOLVED = "resolved"  # every input known
    PROVISIONAL = "provisional"  # an estimate from partial inputs (a partial average); never final
    UNRESOLVED = "unresolved"  # an input is missing; no amount
    CONTINGENT = "contingent"  # payable only if an event occurs (a termination fee)


class LegKind(StrEnum):
    """What one payment stream pays, read from its price rule."""

    FIXED = "fixed"  # an agreed price or rate
    FLOATING = "floating"  # one or more benchmarks, observed per period
    FORMULA = "formula"  # a contractual expression over several inputs
    TOTAL_RETURN = "total_return"  # the change in an index or price level
    FINANCING = "financing"  # interest on a notional: fixed rate, or a rate benchmark plus a spread


class LegStructure(StrEnum):
    """Classification: how the legs combine."""

    FIXED_FLOATING = "fixed_floating"
    FLOATING_FLOATING = "floating_floating"
    RETURN_FINANCING = "return_financing"
    FORMULA = "formula"
    FIXED_FIXED = "fixed_fixed"  # e.g. a cross-currency exchange of two fixed streams


class ReferenceType(StrEnum):
    """Classification: what the floating side refers to."""

    NONE = "none"  # every leg is fixed
    SINGLE_BENCHMARK = "single_benchmark"
    BASKET = "basket"  # several benchmarks, positive weights
    SPREAD = "spread"  # benchmarks with offsetting signs
    INDEX = "index"  # a published index (total return)


class PriceDetermination(StrEnum):
    """Classification: how a floating price is determined."""

    NONE = "none"  # fixed price only
    SINGLE_FIXING = "single_fixing"
    AVERAGE = "average"
    WEIGHTED_AVERAGE = "weighted_average"
    LAGGED_AVERAGE = "lagged_average"


class QuantityKind(StrEnum):
    CONSTANT = "constant"  # the same quantity every period
    SCHEDULED = "scheduled"  # a stated quantity per period (step, seasonal, amortising)
    RATE_BASED = "rate_based"  # a rate (per day, per hour) times the period's qualifying count
    PRODUCTION_LINKED = "production_linked"  # a share of supplied production, unknown until reported
    NOTIONAL = "notional"  # a money amount (return and financing legs); no physical quantity


class RateBasis(StrEnum):
    """What a rate-based quantity is multiplied by."""

    CALENDAR_DAYS = "calendar_days"
    BUSINESS_DAYS = "business_days"
    HOURS = "hours"  # delivery hours from the leg's day boundary (23 or 25 on a clock-change day)


class SettlementStyle(StrEnum):
    CASH = "cash"
    HYBRID = "hybrid"  # cash for some legs, a linked physical exchange for others
    LINKED_PHYSICAL = "linked_physical"  # cash settlement tied to a separate physical exchange


class PaymentMethod(StrEnum):
    NET = "net"  # legs paying on the same date, in the same currency, between the same parties, net
    GROSS = "gross"  # every leg pays in full


class PaymentClass(StrEnum):
    """Classification: the net/gross method, or upfront or deferred timing where that applies."""

    NET = "net"
    GROSS = "gross"
    UPFRONT = "upfront"
    DEFERRED = "deferred"


class PaymentTiming(StrEnum):
    IN_ARREARS = "in_arrears"  # after each period
    UPFRONT = "upfront"  # one leg paid at the start (prepaid swaps)
    DEFERRED = "deferred"  # payments held to a later date


class CurrencyTreatment(StrEnum):
    """Classification: how currencies relate across legs."""

    SINGLE = "single"
    QUANTO = "quanto"  # a price in one currency paid in another at a fixed contractual rate
    CONVERTED = "converted"  # converted at a floating FX fixing
    CROSS_CURRENCY = "cross_currency"  # legs pay different currencies


class FxConversionKind(StrEnum):
    QUANTO_FIXED = "quanto_fixed"  # a fixed rate stated in the terms
    FLOATING_FIXING = "floating_fixing"  # an FX fixing observed per period


class ClearingStatus(StrEnum):
    BILATERAL = "bilateral"
    CLEARED = "cleared"


class FeatureKind(StrEnum):
    """Contractual features. Their valuation belongs to Options."""

    BOUNDED = "bounded"  # a cap, floor or collar on the floating price
    EXTENDIBLE = "extendible"
    CANCELLABLE = "cancellable"
    VOLUME_RIGHTS = "volume_rights"  # a party may change the quantity within limits
    PARTICIPATION = "participation"  # a share of a price move


class FeeKind(StrEnum):
    UPFRONT = "upfront"
    BROKERAGE = "brokerage"
    CLEARING = "clearing"
    AMENDMENT = "amendment"
    TERMINATION = "termination"
    OTHER = "other"


class ContractState(StrEnum):
    """The whole contract's state. Period progress is tracked per period."""

    CREATED = "created"
    ACTIVE = "active"
    TERMINATED = "terminated"
    COMPLETED = "completed"


class PeriodFixingState(StrEnum):
    NOT_REQUIRED = "not_required"  # a fixed leg needs no fixing
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"  # some fixings known
    FIXED = "fixed"  # every fixing known
    CORRECTED = "corrected"  # a fixing was revised after the period fixed


class PeriodDeterminationState(StrEnum):
    UNDETERMINED = "undetermined"
    PROVISIONAL = "provisional"  # an estimate, e.g. from a partial average; never payable as final
    DETERMINED = "determined"
    REVISED = "revised"  # redetermined after a correction


class PeriodPaymentState(StrEnum):
    NOT_DUE = "not_due"
    DUE = "due"
    PAID = "paid"
    PARTIALLY_PAID = "partially_paid"
    CANCELLED = "cancelled"  # the period was terminated before payment


class CommonPricing(StrEnum):
    """How a swap with several averaged references chooses its pricing days. A required term."""

    APPLIES = "common_pricing"  # only days when every reference is published
    DOES_NOT_APPLY = "separate_pricing"  # each reference averaged over its own publication days


class FxApplication(StrEnum):
    """Where a floating FX conversion is applied to an averaged price."""

    PERIOD_AVERAGE = "period_average"  # convert the period amount once, at the FX fixing for the period
    DAILY_FIXING = "daily_fixing"  # convert each daily fixing at that day's FX rate, then average


class RoundingPoint(StrEnum):
    """Where in a calculation a contract may round."""

    FIXING = "fixing"
    AVERAGE = "average"
    CONVERTED_PRICE = "converted_price"
    LEG_AMOUNT = "leg_amount"
    NET_AMOUNT = "net_amount"


class NetRounding(StrEnum):
    """Whether a net payment is the sum of rounded leg amounts, or the rounded sum of unrounded ones."""

    LEGS_THEN_NET = "legs_then_net"  # each leg amount rounded, the net is their sum
    NET_ONLY = "net_only"  # leg amounts kept unrounded, only the net is rounded


class SwapPeriodState(StrEnum):
    """Where one leg period is, from first fixing to payment. Periods move independently."""

    SCHEDULED = "scheduled"  # no fixing has occurred
    FIXING = "fixing"  # some inputs are known
    DETERMINED = "determined"  # every input is final; the amount is not yet due to be determined
    PAYABLE = "payable"  # determined, and due on a known payment date
    PARTLY_PAID = "partly_paid"
    PAID = "paid"
    CORRECTED = "corrected"  # a later revision applies to a determined or paid period


class AmendmentKind(StrEnum):
    """What a new contract version records. Every lifecycle change creates one."""

    ORIGINAL = "original"
    VOLUME = "volume"  # new quantities for future periods
    PRICE = "price"  # new fixed price for future periods
    BLEND_AND_EXTEND = "blend_and_extend"
    PARTIAL_TERMINATION = "partial_termination"
    FULL_TERMINATION = "full_termination"
    NOVATION = "novation"
    CLEARING = "clearing"  # replaced by cleared swaps with the clearing house
    COMPRESSION = "compression"  # replaced, with others, by fewer swaps
    BENCHMARK_TRANSITION = "benchmark_transition"
    CONVERSION_TO_FUTURES = "conversion_to_futures"


class PartlyFixedTreatment(StrEnum):
    """How an amendment treats a period that is partly fixed or partly elapsed. Always stated."""

    COMPLETE_ON_OLD_TERMS = "complete_on_old_terms"
    SPLIT = "split"  # old terms before a stated date, new terms from it


class PeriodChange(StrEnum):
    """What a version did to one leg period."""

    AMENDED = "amended"  # new terms apply to the whole period
    SPLIT = "split"  # old terms before the split date, new terms from it
    KEPT_ON_OLD_TERMS = "kept_on_old_terms"  # partly fixed, completes on the old terms
    ADDED = "added"  # a new period, e.g. from an extension
    CANCELLED = "cancelled"  # ends unpaid; any value is in the termination payment
    TRANSFERRED = "transferred"  # now settles with a replacement party or contract


class ConfirmationStatus(StrEnum):
    UNCONFIRMED = "unconfirmed"  # no confirmation supplied yet
    MATCHED = "matched"
    MISMATCHED = "mismatched"

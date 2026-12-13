"""Enumerated vocabularies for contractual commodity pricing conventions."""

from __future__ import annotations

from enum import StrEnum

__all__ = [
    "CostPlusMarginMode",
    "EscalationMechanism",
    "PriceLimitKind",
    "PricingFallbackAction",
    "PricingMethod",
    "PricingWindowAnchor",
    "TierPricingMode",
    "WindowBoundStyle",
    "WindowOffsetUnit",
]


class PricingMethod(StrEnum):
    """Contractual methodology for constructing a commodity price."""

    FIXED_PRICE = "fixed_price"
    """Agreed outright price."""

    FLOATING_PRICE = "floating_price"
    """External market reference price."""

    BENCHMARK_PLUS_DIFFERENTIAL = "benchmark_plus_differential"
    """Reference benchmark price plus or minus contractual adjustments."""

    AVERAGE_PRICE = "average_price"
    """Average of eligible reference observations over a pricing period."""

    FORMULA_PRICE = "formula_price"
    """Contractual combination of multiple pricing inputs."""

    INDEX_LINKED_PRICE = "index_linked_price"
    """External index reference price."""

    ESCALATING_PRICE = "escalating_price"
    """Base price adjusted via an agreed escalation mechanism."""

    LAGGED_INDEX_PRICE = "lagged_index_price"
    """Reference price observed from an earlier lagged period."""

    PROVISIONAL_PRICE = "provisional_price"
    """Preliminary contractual price subject to later finalisation."""

    TIERED_PRICE = "tiered_price"
    """Unit price determined by applicable quantity tier."""

    CAPPED_PRICE = "capped_price"
    """Price subject to a contractual maximum (cap)."""

    FLOORED_PRICE = "floored_price"
    """Price subject to a contractual minimum (floor)."""

    COLLARED_PRICE = "collared_price"
    """Price bounded by both a contractual floor and cap."""

    COST_PLUS_PRICE = "cost_plus_price"
    """Defined cost components plus a contractual margin."""

    CUSTOM_PRICE = "custom_price"
    """User-defined contractual pricing formula."""


class PricingWindowAnchor(StrEnum):
    """Contractual event or period relative to which pricing dates are anchored.

    Pricing conventions define this relationship; the Calendar subsystem
    calculates the concrete dates.
    """

    TRADE_DATE = "trade_date"
    DELIVERY_MONTH = "delivery_month"
    SHIPMENT_MONTH = "shipment_month"
    LOADING_DATE = "loading_date"
    DISCHARGE_DATE = "discharge_date"
    BILL_OF_LADING_DATE = "bill_of_lading_date"
    FIRST_NOTICE_DATE = "first_notice_date"
    EXPIRY_DATE = "expiry_date"
    INVOICE_DATE = "invoice_date"
    ASSESSMENT_PUBLICATION_DATE = "assessment_publication_date"
    CUSTOM_EVENT = "custom_event"


class WindowOffsetUnit(StrEnum):
    """Unit in which pricing-window offsets or lags are expressed."""

    PRICING_DAYS = "pricing_days"
    BUSINESS_DAYS = "business_days"
    CALENDAR_DAYS = "calendar_days"
    MONTHS = "months"
    QUARTERS = "quarters"


class WindowBoundStyle(StrEnum):
    """Relationship between an anchor date/period and the pricing observation window."""

    SYMMETRIC_AROUND_ANCHOR = "symmetric_around_anchor"
    BEFORE_ANCHOR = "before_anchor"
    AFTER_ANCHOR = "after_anchor"
    FULL_PERIOD = "full_period"
    LAGGED_PERIOD = "lagged_period"
    EXPLICIT_DATES = "explicit_dates"


class EscalationMechanism(StrEnum):
    """Contractual mechanism governing price escalation over time."""

    FIXED_RATE = "fixed_rate"
    """Compound fixed escalation rate per period."""

    FIXED_AMOUNT = "fixed_amount"
    """Fixed monetary increment added per period."""

    INDEX_RATIO = "index_ratio"
    """Base price scaled by the ratio of current to base index value."""

    STEPPED_SCHEDULE = "stepped_schedule"
    """Explicit dated schedule of contractual prices."""


class PriceLimitKind(StrEnum):
    """Contractual price ceiling/floor structure."""

    CAP = "cap"
    FLOOR = "floor"
    COLLAR = "collar"


class TierPricingMode(StrEnum):
    """How quantity tiers map to a contractual unit price."""

    MARGINAL = "marginal"
    """Each incremental block of quantity is priced at its own tier rate (blended average)."""

    ALL_IN_VOLUME = "all_in_volume"
    """Entire quantity is priced at the single tier matching total quantity."""


class CostPlusMarginMode(StrEnum):
    """How contractual margin is added to defined cost components."""

    ADDITIVE_PER_UNIT = "additive_per_unit"
    """Total unit cost plus fixed per-unit margin."""

    PERCENTAGE_MARKUP = "percentage_markup"
    """Total unit cost multiplied by ``(1 + margin_rate)``."""


class PricingFallbackAction(StrEnum):
    """Contractual response when a required pricing input is unavailable."""

    ERROR = "error"
    CARRY_FORWARD = "carry_forward"
    SUBSTITUTE_BENCHMARK = "substitute_benchmark"
    DEFER = "defer"
    PROVISIONAL = "provisional"
    CUSTOM_FALLBACK = "custom_fallback"

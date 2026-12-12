"""Enumerations for contract listing cycles, listing status, horizons, and events."""

from __future__ import annotations

from ..enums import CalendarEnum


class CycleType(CalendarEnum):
    """Classification of contract listing cycle pattern."""

    ALL_MONTHS = "all_months"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    BIMONTHLY = "bimonthly"
    SEMI_ANNUAL = "semi_annual"
    ANNUAL = "annual"
    AGRICULTURAL = "agricultural"
    SEASONAL = "seasonal"
    CUSTOM_MONTHLY = "custom_monthly"
    CONSECUTIVE_DAILY = "consecutive_daily"
    CONSECUTIVE_WEEKLY = "consecutive_weekly"
    SERIAL = "serial"
    DEFERRED = "deferred"
    HYBRID = "hybrid"
    ROLLING_HORIZON = "rolling_horizon"
    FIXED_HORIZON = "fixed_horizon"
    EVENT_TRIGGERED = "event_triggered"
    STAGGERED = "staggered"
    IRREGULAR = "irregular"
    AUCTION_LINKED = "auction_linked"
    EXPLICIT_LISTING = "explicit_listing"
    CONDITIONAL = "conditional"


class ListingStatus(CalendarEnum):
    """Formal lifecycle status of a contract tenor for a product/exchange."""

    VALID = "valid"
    ELIGIBLE = "eligible"
    LISTED = "listed"
    ACTIVE = "active"
    TRADABLE = "tradable"
    EXPIRED = "expired"
    SUSPENDED = "suspended"
    PROJECTED = "projected"
    DELISTED = "delisted"
    WITHDRAWN = "withdrawn"


class ListingHorizonType(CalendarEnum):
    """Measurement basis for how far forward contracts are listed."""

    CALENDAR_MONTHS = "calendar_months"
    ELIGIBLE_CONTRACTS = "eligible_contracts"
    CALENDAR_YEARS = "calendar_years"
    ROLLING_ELAPSED = "rolling_elapsed"
    FIXED_TERMINAL_DATE = "fixed_terminal_date"
    PRODUCT_MATURITY = "product_maturity"
    EVENT_DEPENDENT = "event_dependent"
    OFFICIAL_INVENTORY = "official_inventory"


class ListingEventType(CalendarEnum):
    """Point-in-time historical contract listing or cycle lifecycle event."""

    PRODUCT_INTRODUCTION = "product_introduction"
    INITIAL_CONTRACT_LISTING = "initial_contract_listing"
    ADDITIONAL_MATURITY_LISTING = "additional_maturity_listing"
    LISTING_HORIZON_EXTENSION = "listing_horizon_extension"
    LISTING_HORIZON_REDUCTION = "listing_horizon_reduction"
    CONTRACT_CYCLE_AMENDMENT = "contract_cycle_amendment"
    CONTRACT_SUSPENSION = "contract_suspension"
    CONTRACT_RESUMPTION = "contract_resumption"
    INDIVIDUAL_MATURITY_DELISTING = "individual_maturity_delisting"
    PRODUCT_DISCONTINUATION = "product_discontinuation"
    EXCHANGE_TRANSFER = "exchange_transfer"
    PROMPT_DATE_AMENDMENT = "prompt_date_amendment"
    SEASONAL_DEFINITION_CHANGE = "seasonal_definition_change"
    NOTATION_PROFILE_CHANGE = "notation_profile_change"
    EXCEPTIONAL_CONTRACT_LISTING = "exceptional_contract_listing"


class ContractSelectionPolicy(CalendarEnum):
    """Rule selecting contracts along a product's ordered contract chain."""

    EARLIEST_ELIGIBLE = "earliest_eligible"
    EARLIEST_LISTED = "earliest_listed"
    EARLIEST_ACTIVE = "earliest_active"
    EARLIEST_TRADABLE = "earliest_tradable"
    NEAREST_DELIVERY = "nearest_delivery"
    NEAREST_PROMPT = "nearest_prompt"
    EXCLUDE_DELIVERY_PERIOD = "exclude_delivery_period"
    EXCLUDE_NOTICE_PERIOD = "exclude_notice_period"
    MINIMUM_TIME_REMAINING = "minimum_time_remaining"
    EXPLICIT_CONTRACT_SET = "explicit_contract_set"


__all__ = (
    "ContractSelectionPolicy",
    "CycleType",
    "ListingEventType",
    "ListingHorizonType",
    "ListingStatus",
)

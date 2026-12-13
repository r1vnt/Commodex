"""Enumerated vocabularies for instrument pricing specifications."""

from __future__ import annotations

from enum import StrEnum

from ....core.conventions.pricing.enums import (
    CostPlusMarginMode,
    EscalationMechanism,
    PriceLimitKind,
    PricingFallbackAction,
    PricingMethod,
    TierPricingMode,
    WindowBoundStyle,
    WindowOffsetUnit,
)
from ....core.conventions.settlement.averaging import (
    AveragingMethod,
    GeometricDomainPolicy,
)
from ....core.conventions.settlement.differential import (
    DifferentialCategory,
    DifferentialMode,
)

__all__ = [
    "AveragingMethod",
    "CostPlusMarginMode",
    "DifferentialCategory",
    "DifferentialMode",
    "DisruptionTrigger",
    "EscalationMechanism",
    "GeometricDomainPolicy",
    "ObservationSelection",
    "PriceLimitKind",
    "PricingFallbackAction",
    "PricingMethod",
    "PricingPeriodAnchor",
    "PricingSpecificationScope",
    "TierPricingMode",
    "WeightBasis",
    "WindowBoundStyle",
    "WindowOffsetUnit",
]


class PricingSpecificationScope(StrEnum):
    """Distinguishes reusable product-level templates from trade/contract-bound terms."""

    PRODUCT = "product"
    """Reusable exchange or market product specification (declares structure, not trade price)."""

    TRADE = "trade"
    """Individual contract or trade instance carrying trade-specific pricing amounts."""


class PricingPeriodAnchor(StrEnum):
    """Contractual event or period anchoring a pricing observation window.

    All concrete date generation delegates to :mod:`commodex.core.calendar`.
    """

    CONTRACT_MONTH = "contract_month"
    DELIVERY_PERIOD = "delivery_period"
    SHIPMENT_PERIOD = "shipment_period"
    LOADING_DATE = "loading_date"
    DISCHARGE_DATE = "discharge_date"
    BILL_OF_LADING_DATE = "bill_of_lading_date"
    NOMINATION_DATE = "nomination_date"
    TRADE_DATE = "trade_date"
    INVOICE_DATE = "invoice_date"
    EXPIRY_DATE = "expiry_date"
    BENCHMARK_PUBLICATION_DATE = "benchmark_publication_date"
    FIRST_NOTICE_DATE = "first_notice_date"
    CUSTOM_EVENT = "custom_event"


class ObservationSelection(StrEnum):
    """Which published price observation is selected on each fixing date."""

    SETTLEMENT = "settlement"
    CLOSE = "close"
    OPEN = "open"
    MID = "mid"
    BID = "bid"
    ASK = "ask"
    MEAN = "mean"
    HIGH = "high"
    LOW = "low"
    SINGLE_FIXING = "single_fixing"
    VWAP = "vwap"
    TWAP = "twap"


class WeightBasis(StrEnum):
    """Weighting basis for averaged pricing specifications."""

    EQUAL = "equal"
    DELIVERY_QUANTITY = "delivery_quantity"
    MARKET_VOLUME = "market_volume"
    TIME_INTERVAL = "time_interval"
    DELIVERY_HOURS = "delivery_hours"
    CUSTOM_WEIGHTS = "custom_weights"


class DisruptionTrigger(StrEnum):
    """Market or benchmark disruption conditions activating fallback pricing rules."""

    MISSING_FIXING = "missing_fixing"
    BENCHMARK_DISCONTINUED = "benchmark_discontinued"
    EXCHANGE_CLOSURE = "exchange_closure"
    PRICE_SOURCE_DISRUPTION = "price_source_disruption"
    MATERIAL_FORMULA_CHANGE = "material_formula_change"
    PUBLICATION_DELAY = "publication_delay"

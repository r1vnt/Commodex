"""Enumerated vocabularies for commodity price observables (Section 7)."""

from __future__ import annotations

from enum import StrEnum

from ....core.conventions.quotation.enums import NegativePricePolicy

__all__ = (
    "PriceType",
    "SettlementClassification",
    "PriceSourceKind",
    "ContractualFixingEligibility",
    "NegativePricePolicy",
)


class PriceType(StrEnum):
    """Financial and physical commodity price quotation types (Section 7.2)."""

    SPOT = "spot"
    FORWARD = "forward"
    FUTURES = "futures"
    OPTION_PREMIUM = "option_premium"
    SETTLEMENT = "settlement"
    DAILY_SETTLEMENT = "daily_settlement"
    FINAL_SETTLEMENT = "final_settlement"
    OPENING = "opening"
    CLOSING = "closing"
    LAST_TRADED = "last_traded"
    BID = "bid"
    ASK = "ask"
    MIDPOINT = "midpoint"
    INDICATIVE = "indicative"
    ASSESSMENT = "assessment"
    AUCTION_CLEARING = "auction_clearing"
    BALANCING = "balancing"
    IMBALANCE = "imbalance"
    PHYSICAL = "physical"
    PROVISIONAL = "provisional"
    DIFFERENTIAL = "differential"
    CLEARING = "clearing"
    CAPACITY = "capacity"


class SettlementClassification(StrEnum):
    """Distinguishes settlement publication classes (e.g., CME preliminary/final/actual/theoretical)."""

    PRELIMINARY = "preliminary"
    FINAL = "final"
    ACTUAL = "actual"
    THEORETICAL = "theoretical"
    ESTIMATED = "estimated"
    PROVISIONAL = "provisional"


class PriceSourceKind(StrEnum):
    """Distinguishes observed/official market prices from indicative and model-derived prices (Section 7.4)."""

    EXCHANGE_OFFICIAL = "exchange_official"
    MARKET_OBSERVED = "market_observed"
    EXTERNAL_ASSESSMENT = "external_assessment"
    BILATERAL_TRANSACTION = "bilateral_transaction"
    AUCTION_OFFICIAL = "auction_official"
    DERIVED = "derived"
    INDICATIVE_QUOTE = "indicative_quote"
    MODEL_DERIVED = "model_derived"


class ContractualFixingEligibility(StrEnum):
    """Whether a price observation may serve as an official contractual settlement fixing."""

    OFFICIAL_ELIGIBLE = "official_eligible"
    PROVISIONAL_ONLY = "provisional_only"
    INDICATIVE_ONLY = "indicative_only"
    INELIGIBLE = "ineligible"

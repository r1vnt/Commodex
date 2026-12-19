"""Market quote observables package (Section 8).

Represents top-of-book market quotations, last trades, OHLC summaries, volume,
open interest, quote conditions, timestamps, and lightweight liquidity snapshots
without becoming a full order-book or tick-database system.
"""

from __future__ import annotations

from .bid_ask import (
    compute_midpoint,
    create_bid_ask_quote,
    is_complete_pair,
    is_crossed_market,
    is_locked_market,
)
from .indicative import (
    create_indicative_quote,
    ensure_executable_quote,
    is_indicative_quote,
)
from .last_trade import create_last_trade_quote
from .liquidity import summarize_liquidity
from .ohlc import create_ohlc_quote, is_ohlc_consistent, ohlc_range
from .open_interest import create_open_interest_observation
from .quote_size import QuoteSize
from .quote_status import (
    QuoteCondition,
    QuoteValidationPolicy,
    is_crossed_or_locked_condition,
    is_executable_condition,
    is_indicative_condition,
)
from .spread import compute_bid_ask_spread
from .timestamps import QuoteTimestamps, is_stale_quote, quote_age
from .types import (
    BidAskSpread,
    LastTradeQuote,
    LiquiditySnapshot,
    MarketQuoteRecord,
    OHLCQuote,
    OpenInterestObservation,
    VolumeObservation,
)
from .validation import (
    QuoteValidationIssue,
    QuoteValidationResult,
    validate_market_quote,
    validate_ohlc_quote,
)
from .volume import create_volume_observation

__all__ = (
    # Types & statuses
    "QuoteCondition",
    "QuoteValidationPolicy",
    "QuoteSize",
    "QuoteTimestamps",
    "MarketQuoteRecord",
    "BidAskSpread",
    "LastTradeQuote",
    "OHLCQuote",
    "VolumeObservation",
    "OpenInterestObservation",
    "LiquiditySnapshot",
    "QuoteValidationIssue",
    "QuoteValidationResult",
    # Status & timestamp helpers
    "is_executable_condition",
    "is_indicative_condition",
    "is_crossed_or_locked_condition",
    "quote_age",
    "is_stale_quote",
    # Bid/ask, spread & midpoint
    "create_bid_ask_quote",
    "is_complete_pair",
    "is_crossed_market",
    "is_locked_market",
    "compute_midpoint",
    "compute_bid_ask_spread",
    # Indicative & executability
    "create_indicative_quote",
    "is_indicative_quote",
    "ensure_executable_quote",
    # Trades, OHLC, volume, open interest & liquidity
    "create_last_trade_quote",
    "create_ohlc_quote",
    "is_ohlc_consistent",
    "ohlc_range",
    "create_volume_observation",
    "create_open_interest_observation",
    "summarize_liquidity",
    # Validation
    "validate_market_quote",
    "validate_ohlc_quote",
)

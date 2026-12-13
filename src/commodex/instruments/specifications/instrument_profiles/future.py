"""Exchange-traded futures instrument structure profile."""

from __future__ import annotations

from ..enums import InstrumentType, MarketType
from .base import InstrumentProfile, make_instrument_profile

FUTURE_PROFILE: InstrumentProfile = make_instrument_profile(
    profile_id="INSTRUMENT.FUTURE",
    instrument_family="future",
    default_instrument_type=InstrumentType.FUTURE,
    description="Listed commodity futures contract structure (venue, lot size, tick size, listing cycle, expiry).",
    attributes=(
        ("venue", "Listing exchange or trading venue identifier", "trading", ("venue_id",)),
        ("lot_size", "Standardised contract lot size", "quantity", ("contract_size",)),
        ("tick_size", "Minimum price fluctuation increment", "quotation", ("tick_table", "minimum_price_increment")),
        ("listing_cycle", "Contract maturity listing cycle rule", "lifecycle", ("contract_cycle", "months")),
        ("expiry", "Last trading day / expiry rule reference", "lifecycle", ("expiry_rule", "last_trading_day")),
    ),
    supported_markets=frozenset({MarketType.EXCHANGE}),
    required_sections=frozenset({"quotation", "quantity", "lifecycle", "settlement"}),
)

__all__ = ["FUTURE_PROFILE"]

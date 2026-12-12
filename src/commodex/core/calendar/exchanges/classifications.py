"""Market identity, economic relationship and schedule-coverage classifications."""

from ..enums import CalendarEnum


class MarketType(CalendarEnum):
    FUTURES_EXCHANGE = "futures_exchange"
    OPTIONS_EXCHANGE = "options_exchange"
    ELECTRONIC_VENUE = "electronic_venue"
    OPEN_OUTCRY_VENUE = "open_outcry_venue"
    PHYSICAL_SPOT = "physical_spot"
    PHYSICAL_AUCTION = "physical_auction"
    PHYSICAL_OTC = "physical_otc"
    OTC_DERIVATIVES = "otc_derivatives"
    CLEARING_FACILITY = "clearing_facility"
    POWER_MARKET = "power_market"
    GAS_MARKET = "gas_market"
    FREIGHT_MARKET = "freight_market"
    PROCUREMENT_MARKET = "procurement_market"
    ENVIRONMENTAL_MARKET = "environmental_market"
    BENCHMARK_PROVIDER = "benchmark_provider"
    MARKET_ACCESS_PROVIDER = "market_access_provider"
    HISTORICAL_VENUE = "historical_venue"


class MarketRelationship(CalendarEnum):
    DIRECT_UNDERLYING = "direct_underlying"
    GRADE_SPECIFIC = "grade_specific"
    BENCHMARK_LINKED = "benchmark_linked"
    BASIS_DIFFERENTIAL = "basis_differential"
    PROXY_HEDGE = "proxy_hedge"
    PHYSICAL_SPOT = "physical_spot"
    PHYSICAL_AUCTION = "physical_auction"
    PHYSICAL_OTC = "physical_otc"
    PROCUREMENT = "procurement"
    TENDER = "tender"
    ASSESSMENT_ONLY = "assessment_only"
    HISTORICAL_LISTING = "historical_listing"
    NOT_INDEPENDENTLY_TRADABLE = "not_independently_tradable"
    UNVERIFIED = "unverified"


class CoverageState(CalendarEnum):
    DISCOVERED = "discovered"
    REGISTERED = "registered"
    BASIC = "basic"
    HOLIDAY_AWARE = "holiday_aware"
    PRODUCT_SPECIFIC = "product_specific"
    OFFICIALLY_VERIFIED = "officially_verified"
    HISTORICALLY_VERIFIED = "historically_verified"
    PROJECTED = "projected"
    PARTIAL = "partial"
    UNSUPPORTED = "unsupported"
    RETIRED = "retired"


class ActivityType(CalendarEnum):
    ORDER_ENTRY = "order_entry"
    ORDER_MODIFICATION = "order_modification"
    ORDER_CANCELLATION = "order_cancellation"
    ORDER_MATCHING = "order_matching"
    TRADE_EXECUTION = "trade_execution"
    AUCTION_PARTICIPATION = "auction_participation"
    TAS = "trade_at_settlement"
    TAM = "trade_at_marker"
    BLOCK_TRADE_REPORTING = "block_trade_reporting"
    TRADE_REGISTRATION = "trade_registration"
    CLEARING = "clearing"
    SETTLEMENT_OBSERVATION = "settlement_observation"
    PRICE_ASSESSMENT = "price_assessment"
    PRICE_PUBLICATION = "price_publication"
    PRICE_CORRECTION = "price_correction"
    EXERCISE_SUBMISSION = "exercise_submission"
    ASSIGNMENT = "assignment"
    PROCUREMENT_SUBMISSION = "procurement_submission"
    TENDER_SUBMISSION = "tender_submission"
    NOMINATION = "nomination"
    RENOMINATION = "renomination"
    CERTIFICATE_TRANSFER = "certificate_transfer"
    CERTIFICATE_ISSUANCE = "certificate_issuance"
    CERTIFICATE_RETIREMENT = "certificate_retirement"


class AuctionEventType(CalendarEnum):
    ANNOUNCEMENT = "announcement"
    REGISTRATION_OPEN = "registration_open"
    REGISTRATION_CLOSE = "registration_close"
    BIDDING_OPEN = "bidding_open"
    BIDDING_CLOSE = "bidding_close"
    MATCHING = "matching"
    PRELIMINARY_RESULTS = "preliminary_results"
    FINAL_RESULTS = "final_results"
    CORRECTION = "correction"
    CANCELLATION = "cancellation"
    RESCHEDULED = "rescheduled"


class MarketSessionState(CalendarEnum):
    CLOSED = "closed"
    PRE_OPEN = "pre_open"
    PRE_CLOSE = "pre_close"
    POST_CLOSE = "post_close"
    OPENING_AUCTION = "opening_auction"
    CLOSING_AUCTION = "closing_auction"
    INTRADAY_AUCTION = "intraday_auction"
    CALL_AUCTION = "call_auction"
    CONTINUOUS_TRADING = "continuous_trading"
    EXTENDED_TRADING = "extended_trading"
    ORDER_ENTRY_ONLY = "order_entry_only"
    CANCEL_ONLY = "cancel_only"
    BREAK = "break"
    MAINTENANCE = "maintenance"
    RESERVED = "reserved"
    PAUSED = "paused"
    HALTED = "halted"
    SUSPENDED = "suspended"
    RECOVERY = "recovery"
    UNKNOWN = "unknown"


class TimeBasis(CalendarEnum):
    LOCAL = "local"
    UTC = "utc"
    FIXED_OFFSET = "fixed_offset"


# The exchange facade's richer state vocabulary is independent of the scalar
# session engine's backwards-compatible state enum.
SessionState = MarketSessionState


__all__ = (
    "ActivityType",
    "AuctionEventType",
    "CoverageState",
    "MarketRelationship",
    "MarketSessionState",
    "MarketType",
    "SessionState",
    "TimeBasis",
)

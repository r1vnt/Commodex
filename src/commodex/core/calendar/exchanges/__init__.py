"""Exchange identities, product mappings and auditable calendar resolution."""

from importlib import import_module

_MODULES = {
    "registry": (
        "MarketRegistry",
        "MarketRegistrySnapshot",
        "MarketCalendarError",
        "MissingMarketCalendarError",
        "UnknownTradingPermissionError",
        "load_market_registry",
        "export_market_registry",
    ),
    "types": (
        "ReferenceMetadata",
        "MarketDefinition",
        "ProductDefinition",
        "CalendarAssignment",
        "CommodityMarketMapping",
        "TradingPermissions",
        "ActivityWindow",
        "SessionEvent",
        "SessionInterval",
        "TradingSession",
        "TradingSchedule",
        "AssessmentSchedule",
        "GateClosureRule",
    ),
    "classifications": (
        "MarketType",
        "MarketRelationship",
        "CoverageState",
        "ActivityType",
        "AuctionEventType",
        "MarketSessionState",
        "SessionState",
        "TimeBasis",
    ),
    "base": (
        "resolve_exchange_calendar",
        "resolve_venue_calendar",
        "resolve_product_group_calendar",
        "resolve_product_calendar",
        "explain_calendar_resolution",
        "trace_calendar_resolution",
    ),
    "session_templates": (
        "resolve_session_template",
        "RelativeSessionTemplate",
        "materialise_session_template",
    ),
    "trade_dates": ("resolve_trade_date_rule",),
    "product_overrides": (
        "resolve_product_overrides",
        "resolve_contract_overrides",
        "resolve_holiday_overrides",
    ),
    "historical": ("resolve_historical_calendar", "resolve_calendar_as_of"),
}
__all__ = tuple(name for names in _MODULES.values() for name in names)


def __getattr__(name):
    for module, names in _MODULES.items():
        if name in names:
            value = getattr(import_module("." + module, __name__), name)
            globals()[name] = value
            return value
    raise AttributeError(name)

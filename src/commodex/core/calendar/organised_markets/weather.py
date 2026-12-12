"""Weather operational vocabulary; all dates require supplied versioned rules.

This module declares architectural support, not verified market coverage. Use
minimum_verification="unverified" only for explicitly synthetic research rules.
"""

from ..physical_markets.base import PhysicalMarketRegistry, market_rule_id

FAMILY_ID = "weather"
DOMAIN = "organised"
SUPPORTED_OPERATIONS = frozenset(
    (
        "observation",
        "heating_degree_days",
        "cooling_degree_days",
        "cumulative_temperature",
        "rainfall",
        "seasonal_observation",
        "station_reporting",
        "publication",
        "final_observation",
        "settlement",
    )
)


def get_calendar(
    registry: PhysicalMarketRegistry, market_id: str, *, on_date, as_of, **query
):
    """Resolve a dated, scoped market convention using the shared operational engine."""
    if not isinstance(registry, PhysicalMarketRegistry):
        raise TypeError("Supply a caller-owned PhysicalMarketRegistry.")
    return registry.resolve(
        FAMILY_ID,
        market_id,
        on_date=on_date,
        as_of=as_of,
        supported_operations=SUPPORTED_OPERATIONS,
        domain=DOMAIN,
        **query,
    )


def rule_id(market_id: str):
    """Canonical entity identity for caller-supplied reference records."""
    return market_rule_id(FAMILY_ID, market_id, domain=DOMAIN)


__all__ = ("DOMAIN", "FAMILY_ID", "SUPPORTED_OPERATIONS", "get_calendar", "rule_id")

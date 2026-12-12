"""Renewable fuel credits operational vocabulary; all dates require supplied versioned rules.

This module declares architectural support, not verified market coverage. Use
minimum_verification="unverified" only for explicitly synthetic research rules.
"""

from ..physical_markets.base import PhysicalMarketRegistry, market_rule_id

FAMILY_ID = "renewable_fuel_credits"
DOMAIN = "environmental"
SUPPORTED_OPERATIONS = frozenset(
    (
        "generation",
        "vintage",
        "reporting",
        "verification",
        "compliance",
        "retirement",
        "surrender",
        "banking",
        "carry_forward",
        "settlement",
    )
)


def get_calendar(
    registry: PhysicalMarketRegistry,
    market_id: str,
    *,
    on_date,
    as_of,
    scheme_id: str,
    vintage: int,
    **query,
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
        scheme_id=scheme_id,
        vintage=vintage,
        **query,
    )


def rule_id(market_id: str, *, scheme_id: str, vintage: int):
    """Canonical entity identity for caller-supplied reference records."""
    return market_rule_id(
        FAMILY_ID, market_id, domain=DOMAIN, scheme_id=scheme_id, vintage=vintage
    )


__all__ = ("DOMAIN", "FAMILY_ID", "SUPPORTED_OPERATIONS", "get_calendar", "rule_id")

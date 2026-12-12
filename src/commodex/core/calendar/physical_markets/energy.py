"""Energy operational vocabulary; all dates require supplied versioned rules.

This module declares architectural support, not verified market coverage. Use
minimum_verification="unverified" only for explicitly synthetic research rules.
"""

from ..physical.gas_days import resolve_gas_period
from ..physical.nominations import (
    nomination_schedule,
    renomination_deadlines,
    resolve_nomination_deadline,
)
from ..physical.power_delivery import resolve_power_delivery
from .base import PhysicalMarketRegistry, market_rule_id

FAMILY_ID = "energy"
DOMAIN = "physical"
SUPPORTED_OPERATIONS = frozenset(
    (
        "delivery",
        "nomination",
        "renomination",
        "balancing",
        "storage_injection",
        "storage_withdrawal",
        "loading",
        "discharge",
        "laycan",
        "pricing",
        "inspection",
        "settlement",
        "gate_closure",
        "gas_year",
        "summer",
        "winter",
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

# Actual labelled power/gas intervals and operator nomination cycles reuse the
# established engines; callers supply independently scoped delivery conventions.

__all__ += (
    "nomination_schedule",
    "renomination_deadlines",
    "resolve_gas_period",
    "resolve_nomination_deadline",
    "resolve_power_delivery",
)

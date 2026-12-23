"""Market conventions: commercial practice for each way of trading a forward.

========================  ==========================================================
Convention                Practice
========================  ==========================================================
:data:`BILATERAL`         Negotiated directly, uncleared, master agreement, T+2 days
:data:`BROKERED`          Broker-arranged, broker on record, recap within a day
:data:`CLEARED`           Off-book, novated to a clearing house, same-day confirmation
:data:`ELECTRONIC`        Platform-executed, venue on record, confirmed within an hour
:data:`ORGANISED`         Venue-traded, standard lots, always cleared
:data:`OTC`               Any off-exchange execution; the broad default
========================  ==========================================================

Apply one with ``convention.apply(instrument)`` (or ``ForwardFactory.create(...,
market_convention=...)``) and check against it with
``validate_forward(..., market_convention=...)``; a forward whose conventions
already reference one of these is checked against it automatically.
"""

from __future__ import annotations

from types import MappingProxyType

from .bilateral import BILATERAL
from .brokered import BROKERED
from .cleared import CLEARED
from .common import (
    BROKER_KEYS,
    VENUE_KEYS,
    AgreementRequirement,
    ConfirmationDeadline,
    ConfirmationMethod,
    MarketConvention,
)
from .electronic import ELECTRONIC
from .organised import ORGANISED
from .otc import OTC

__all__ = [
    "BILATERAL",
    "BROKERED",
    "BROKER_KEYS",
    "CLEARED",
    "ELECTRONIC",
    "MARKET_CONVENTIONS",
    "ORGANISED",
    "OTC",
    "VENUE_KEYS",
    "AgreementRequirement",
    "ConfirmationDeadline",
    "ConfirmationMethod",
    "MarketConvention",
    "convention_for",
    "market_convention",
]

MARKET_CONVENTIONS = MappingProxyType({c.convention_id: c for c in (BILATERAL, BROKERED, CLEARED, ELECTRONIC,
                                                                   ORGANISED, OTC)})


def market_convention(identifier) -> MarketConvention:
    """A built-in convention by id (``"forwards.market.cleared"``) or short name (``"cleared"``)."""
    from ..exceptions import UnsupportedForwardConventionError

    if isinstance(identifier, MarketConvention):
        return identifier
    key = str(identifier)
    found = MARKET_CONVENTIONS.get(key) or MARKET_CONVENTIONS.get(f"forwards.market.{key}")
    if found is None:
        raise UnsupportedForwardConventionError(f"No market convention {key!r}")
    return found


def convention_for(instrument, *, conventions=MARKET_CONVENTIONS) -> MarketConvention | None:
    """The known market convention a forward's conventions reference, or None.

    Referencing two different market conventions is contradictory and raises.
    """
    from ..exceptions import ForwardValidationError

    found = {r.convention_id for r in instrument.conventions.references if r.convention_id in conventions}
    if len(found) > 1:
        raise ForwardValidationError(f"The forward references several market conventions: {sorted(found)}")
    return conventions[found.pop()] if found else None

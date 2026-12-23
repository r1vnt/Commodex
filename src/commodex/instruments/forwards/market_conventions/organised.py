"""Forwards on an organised market: standardised, venue-traded and always cleared.

Contracts trade in whole standard lots, which differ by product: use
``ORGANISED.with_lot(...)`` to state a product's lot. The clearing house
confirms the same day and its rulebook replaces a master agreement. Organised
markets settle physically or in cash.
"""

from __future__ import annotations

from ..enums import ClearingMethod, ForwardExecutionMethod, ForwardSettlementMethod
from .common import (
    AgreementRequirement,
    ConfirmationDeadline,
    ConfirmationMethod,
    MarketConvention,
)

__all__ = ["ORGANISED"]

ORGANISED = MarketConvention(
    convention_id="forwards.market.organised",
    description="Standardised forward traded on an organised market and centrally cleared",
    permitted_execution=frozenset({ForwardExecutionMethod.ORGANISED_MARKET}),
    execution=ForwardExecutionMethod.ORGANISED_MARKET,
    permitted_clearing=frozenset({ClearingMethod.CENTRALLY_CLEARED}),
    clearing=ClearingMethod.CENTRALLY_CLEARED,
    agreement=AgreementRequirement.NOT_REQUIRED,
    confirmation_deadline=ConfirmationDeadline(business_days=0),
    confirmation_methods=frozenset({ConfirmationMethod.CLEARING_HOUSE, ConfirmationMethod.PLATFORM}),
    permitted_settlement=frozenset({ForwardSettlementMethod.PHYSICAL, ForwardSettlementMethod.CASH}),
    clearing_house_required=True,
    venue_required=True,
    whole_lots_required=True,
)

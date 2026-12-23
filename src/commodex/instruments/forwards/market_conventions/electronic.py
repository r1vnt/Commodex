"""Electronically executed forwards: traded on a platform outside an organised market.

The platform is recorded as the venue and confirms the trade almost at once
(within an hour). Platform trades may be cleared; uncleared, they still rest
on a master agreement between the counterparties.
"""

from __future__ import annotations

from datetime import timedelta

from ..enums import ClearingMethod, ForwardExecutionMethod
from .common import (
    AgreementRequirement,
    ConfirmationDeadline,
    ConfirmationMethod,
    MarketConvention,
)

__all__ = ["ELECTRONIC"]

ELECTRONIC = MarketConvention(
    convention_id="forwards.market.electronic",
    description="Forward executed on an electronic trading platform",
    permitted_execution=frozenset({ForwardExecutionMethod.ELECTRONIC}),
    execution=ForwardExecutionMethod.ELECTRONIC,
    permitted_clearing=frozenset(ClearingMethod),
    clearing=ClearingMethod.UNCLEARED,
    agreement=AgreementRequirement.UNCLEARED_ONLY,
    confirmation_deadline=ConfirmationDeadline(within=timedelta(hours=1)),
    confirmation_methods=frozenset({ConfirmationMethod.PLATFORM, ConfirmationMethod.ELECTRONIC,
                                    ConfirmationMethod.CLEARING_HOUSE}),
    venue_required=True,
)

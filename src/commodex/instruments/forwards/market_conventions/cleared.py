"""Cleared forwards: executed off a central order book but novated to a clearing house.

The clearing house confirms the trade on the day of execution, its rulebook
takes the place of a bilateral master agreement, and initial and variation
margin are exchanged with the clearing house. Margin amounts are always
supplied externally; nothing here calculates them.
"""

from __future__ import annotations

from ..enums import ClearingMethod, ForwardExecutionMethod
from .common import (
    AgreementRequirement,
    ConfirmationDeadline,
    ConfirmationMethod,
    MarketConvention,
)

__all__ = ["CLEARED"]

CLEARED = MarketConvention(
    convention_id="forwards.market.cleared",
    description="Off-book forward novated to a clearing house",
    permitted_execution=frozenset({ForwardExecutionMethod.BILATERAL, ForwardExecutionMethod.BROKERED,
                                   ForwardExecutionMethod.ELECTRONIC}),
    permitted_clearing=frozenset({ClearingMethod.CENTRALLY_CLEARED}),
    clearing=ClearingMethod.CENTRALLY_CLEARED,
    agreement=AgreementRequirement.NOT_REQUIRED,
    confirmation_deadline=ConfirmationDeadline(business_days=0),
    confirmation_methods=frozenset({ConfirmationMethod.CLEARING_HOUSE}),
    clearing_house_required=True,
)

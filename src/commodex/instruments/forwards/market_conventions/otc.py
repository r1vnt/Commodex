"""Generic over-the-counter forwards: any off-exchange execution.

The broad default when the precise market segment is not recorded: bilateral,
brokered or platform execution, uncleared by default but clearable, confirmed
within three days, and under a master agreement when uncleared. Use a more
specific convention when the segment is known.
"""

from __future__ import annotations

from ..enums import ClearingMethod, ForwardExecutionMethod
from .common import AgreementRequirement, ConfirmationDeadline, MarketConvention

__all__ = ["OTC"]

OTC = MarketConvention(
    convention_id="forwards.market.otc",
    description="Over-the-counter forward of any off-exchange execution",
    permitted_execution=frozenset({ForwardExecutionMethod.BILATERAL, ForwardExecutionMethod.BROKERED,
                                   ForwardExecutionMethod.ELECTRONIC}),
    permitted_clearing=frozenset(ClearingMethod),
    clearing=ClearingMethod.UNCLEARED,
    agreement=AgreementRequirement.UNCLEARED_ONLY,
    confirmation_deadline=ConfirmationDeadline(business_days=3),
)

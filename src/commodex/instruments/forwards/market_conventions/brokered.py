"""Brokered forwards: arranged by an intermediary broker between two principals.

The broker is recorded on the forward (the broker adapter stores it in the
external references) and its recap is an accepted confirmation, due within
one day. A brokered trade may be given up for clearing; uncleared, it needs a
master agreement between the principals.
"""

from __future__ import annotations

from ..enums import ClearingMethod, ForwardExecutionMethod
from .common import (
    AgreementRequirement,
    ConfirmationDeadline,
    ConfirmationMethod,
    MarketConvention,
)

__all__ = ["BROKERED"]

BROKERED = MarketConvention(
    convention_id="forwards.market.brokered",
    description="Broker-arranged forward between principals, optionally given up for clearing",
    permitted_execution=frozenset({ForwardExecutionMethod.BROKERED}),
    execution=ForwardExecutionMethod.BROKERED,
    permitted_clearing=frozenset(ClearingMethod),
    clearing=ClearingMethod.UNCLEARED,
    agreement=AgreementRequirement.UNCLEARED_ONLY,
    confirmation_deadline=ConfirmationDeadline(business_days=1),
    confirmation_methods=frozenset({ConfirmationMethod.BROKER_RECAP, ConfirmationMethod.ELECTRONIC,
                                    ConfirmationMethod.WRITTEN, ConfirmationMethod.CLEARING_HOUSE}),
    broker_required=True,
)

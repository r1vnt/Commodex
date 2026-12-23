"""Bilateral forwards: negotiated directly between two parties and not cleared.

They rest on a master agreement, are confirmed by the parties themselves
within two days of execution, and may use any settlement method.
"""

from __future__ import annotations

from ..enums import ClearingMethod, ForwardExecutionMethod
from .common import (
    AgreementRequirement,
    ConfirmationDeadline,
    ConfirmationMethod,
    MarketConvention,
)

__all__ = ["BILATERAL"]

BILATERAL = MarketConvention(
    convention_id="forwards.market.bilateral",
    description="Directly negotiated, uncleared forward under a master agreement",
    permitted_execution=frozenset({ForwardExecutionMethod.BILATERAL}),
    execution=ForwardExecutionMethod.BILATERAL,
    permitted_clearing=frozenset({ClearingMethod.UNCLEARED}),
    clearing=ClearingMethod.UNCLEARED,
    agreement=AgreementRequirement.REQUIRED,
    confirmation_deadline=ConfirmationDeadline(business_days=2),
    confirmation_methods=frozenset({ConfirmationMethod.ELECTRONIC, ConfirmationMethod.WRITTEN}),
)

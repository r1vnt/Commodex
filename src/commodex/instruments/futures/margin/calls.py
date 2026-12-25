"""Margin calls against supplied requirements.

A call is triggered when the balance falls below the maintenance level and
asks for the balance to be restored to the *restoration level*. That level is
configurable because clearing members differ: the initial margin (the usual
exchange rule), the maintenance level, or a stated level or multiple of
initial margin.

With initial margin of 6,000, maintenance of 5,500 and a balance of 5,100,
restoring to initial calls 900; restoring to maintenance would call 400.

Minimum transfer amounts and rounding come from the core collateral
convention. Calls are issued as the shared ``MarginCallRecord``, so payments,
disputes and deadlines are tracked in one place.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum

from ....core.conventions.collateral.minimum_transfer import (
    MinimumTransferAmountConvention,
)
from ...cashflows.margin.classification import MarginTypeKind
from ...cashflows.margin.margin_calls import (
    MarginCallRecord,
    MarginCallStatus,
    issue_margin_call,
)
from ...cashflows.references import PartyReference
from ..exceptions import FuturesValidationError
from ..types import exact_decimal
from .account import MarginAccount, MarginBalance
from .requirements import MarginRequirementBook, RequirementTotal

__all__ = [
    "CallEvaluation",
    "CallPolicy",
    "CallTrigger",
    "RestorationLevel",
    "call_position",
    "evaluate_call",
    "issue_call",
]


class RestorationLevel(StrEnum):
    INITIAL = "initial"
    MAINTENANCE = "maintenance"
    STATED = "stated"  # a fixed amount
    MULTIPLE_OF_INITIAL = "multiple_of_initial"


class CallTrigger(StrEnum):
    BELOW_MAINTENANCE = "below_maintenance"  # exchange practice
    BELOW_INITIAL = "below_initial"  # some clearing members call on any shortfall to initial


@dataclass(frozen=True, slots=True, kw_only=True)
class CallPolicy:
    """How a clearing member calls margin. Defaults follow common exchange practice."""

    restoration: RestorationLevel = RestorationLevel.INITIAL
    stated_level: Decimal | None = None
    multiple: Decimal | None = None
    trigger: CallTrigger = CallTrigger.BELOW_MAINTENANCE
    minimum_transfer: MinimumTransferAmountConvention | None = None
    deadline: timedelta = timedelta(hours=1)
    source: str = "default exchange practice"

    def __post_init__(self):
        object.__setattr__(self, "restoration", RestorationLevel(self.restoration))
        object.__setattr__(self, "trigger", CallTrigger(self.trigger))
        if (self.restoration is RestorationLevel.STATED) != (self.stated_level is not None):
            raise FuturesValidationError("stated_level is given exactly when restoring to a stated level")
        if (self.restoration is RestorationLevel.MULTIPLE_OF_INITIAL) != (self.multiple is not None):
            raise FuturesValidationError("multiple is given exactly when restoring to a multiple of initial margin")
        if self.stated_level is not None:
            object.__setattr__(self, "stated_level", exact_decimal(self.stated_level, "stated_level"))
        if self.multiple is not None:
            multiple = exact_decimal(self.multiple, "multiple")
            if multiple <= 0:
                raise FuturesValidationError("multiple is positive")
            object.__setattr__(self, "multiple", multiple)
        if self.deadline <= timedelta(0):
            raise FuturesValidationError("A call deadline is after the call")

    def restoration_level(self, requirement: RequirementTotal) -> Decimal:
        if self.restoration is RestorationLevel.INITIAL:
            return requirement.initial
        if self.restoration is RestorationLevel.MAINTENANCE:
            return requirement.maintenance
        level = self.stated_level if self.restoration is RestorationLevel.STATED \
            else requirement.initial * self.multiple
        if level < requirement.maintenance:
            raise FuturesValidationError(f"Restoration level {level} is below the maintenance level "
                                         f"{requirement.maintenance}")
        return level

    def threshold(self, requirement: RequirementTotal) -> Decimal:
        return requirement.maintenance if self.trigger is CallTrigger.BELOW_MAINTENANCE else requirement.initial


@dataclass(frozen=True, slots=True, kw_only=True)
class CallEvaluation:
    account_id: str
    at: datetime
    balance: MarginBalance
    requirement: RequirementTotal
    policy: CallPolicy
    triggered: bool
    restoration_level: Decimal
    shortfall: Decimal  # restoration level minus balance, when triggered
    call_amount: Decimal  # after minimum transfer and rounding
    excess: Decimal  # balance above initial margin (withdrawable), never negative

    @property
    def calls(self) -> bool:
        return self.call_amount > 0


def evaluate_call(account: MarginAccount, requirements: MarginRequirementBook, at: datetime, *,
                  policy: CallPolicy | None = None, known_at: datetime | None = None) -> CallEvaluation:
    """Whether a call is due at ``at`` and for how much.

    Refused when the requirement is missing or in another currency, or when
    non-cash collateral is unvalued: a call must not rest on a guessed balance.
    """
    policy = policy or CallPolicy()
    requirement = requirements.in_force(account.account_id, at, known_at=known_at)
    if requirement is None:
        raise FuturesValidationError(f"No margin requirement is in force for {account.account_id} at {at.isoformat()}")
    if requirement.currency != account.currency:
        raise FuturesValidationError("The requirement and the account are in different currencies")
    balance = account.balance(at, known_at=known_at)
    if not balance.complete:
        raise FuturesValidationError(f"Collateral {', '.join(balance.unvalued_assets)} has no valuation")
    level = policy.restoration_level(requirement)
    triggered = balance.total < policy.threshold(requirement)
    shortfall = max(level - balance.total, Decimal(0)) if triggered else Decimal(0)
    amount = shortfall
    if amount and policy.minimum_transfer is not None:
        amount = policy.minimum_transfer.rounded_transfer_amount(amount)
    return CallEvaluation(account_id=str(account.account_id), at=at, balance=balance, requirement=requirement,
                          policy=policy, triggered=triggered, restoration_level=level, shortfall=shortfall,
                          call_amount=amount, excess=max(balance.total - requirement.initial, Decimal(0)))


def issue_call(evaluation: CallEvaluation, *, call_id: str, instrument_id: str, caller: PartyReference,
               responder: PartyReference, issued_at: datetime | None = None) -> MarginCallRecord:
    """The shared margin call record for an evaluation that calls."""
    if not evaluation.calls:
        raise FuturesValidationError("The evaluation does not call margin")
    issued = issued_at or evaluation.at
    margin_type = MarginTypeKind.MAINTENANCE_MARGIN if evaluation.policy.trigger is CallTrigger.BELOW_MAINTENANCE \
        else MarginTypeKind.INITIAL_MARGIN
    return issue_margin_call(call_id=call_id, instrument_id=instrument_id, margin_type=margin_type, caller=caller,
                             responder=responder, call_currency=evaluation.balance.currency,
                             called_amount=evaluation.call_amount, issued_at=issued,
                             deadline_at=issued + evaluation.policy.deadline)


def call_position(call: MarginCallRecord, at: datetime) -> tuple[MarginCallStatus, Decimal, bool]:
    """(status, amount still owed, overdue) for a call at ``at``."""
    return call.status, call.remaining_amount, call.is_overdue(at)

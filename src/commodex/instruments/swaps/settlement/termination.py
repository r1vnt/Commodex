"""Termination payments: what settles when a swap ends early.

On an early termination date:

* periods that ended before it stay owed exactly as determined, paid or not;
* periods that start on or after it are cancelled;
* a period running across it is neither paid nor cancelled by default: the
  agreed closeout amount normally covers it, and any other treatment must be
  stated;
* the closeout amount is supplied (agreed, or determined by the calculation
  agent or a valuation process outside this package) and recorded with its
  source;
* a termination fee becomes payable.

Nothing here values the swap. Lifecycle records (who agreed, notices) stay
with the lifecycle package.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ...base.parties import PartyRole
from ..enums import FeeKind, PeriodPaymentState
from ..exceptions import InvalidSwapTermsError
from ..identifiers import CurrencyCode
from ..legs.fees import FeeAmount, fee_amounts
from .determination import PeriodStatus

__all__ = ["CloseoutAmount", "StraddlingTreatment", "TerminationSettlement", "terminate"]


class StraddlingTreatment(StrEnum):
    """What happens to a period that runs across the termination date."""

    IN_CLOSEOUT = "in_closeout"  # covered by the closeout amount (the default)
    SETTLE_IN_FULL = "settle_in_full"  # the period still settles as scheduled
    CANCEL = "cancel"


@dataclass(frozen=True, slots=True, kw_only=True)
class CloseoutAmount:
    """A supplied termination amount: who pays whom, how much, and on whose determination."""

    payer: PartyRole
    receiver: PartyRole
    amount: Decimal
    currency: CurrencyCode
    payment_date: date
    source: str  # "agreed", "calculation agent", a valuation reference...

    def __post_init__(self):
        object.__setattr__(self, "payer", PartyRole(self.payer))
        object.__setattr__(self, "receiver", PartyRole(self.receiver))
        if self.payer is self.receiver:
            raise InvalidSwapTermsError("A closeout amount is paid from one party to the other")
        if isinstance(self.amount, (bool, float)):
            raise InvalidSwapTermsError("A closeout amount is exact")
        object.__setattr__(self, "amount", Decimal(str(self.amount)))
        if self.amount < 0:
            raise InvalidSwapTermsError("State a closeout amount as positive, from its payer to its receiver")
        object.__setattr__(self, "currency", CurrencyCode(self.currency))
        if type(self.payment_date) is not date:
            raise InvalidSwapTermsError("payment_date must be a date")
        if not isinstance(self.source, str) or not self.source.strip():
            raise InvalidSwapTermsError("A closeout amount states who determined it")


@dataclass(frozen=True, slots=True, kw_only=True)
class TerminationSettlement:
    """Everything an early termination settles, kept apart by kind."""

    termination_date: date
    owed: tuple[PeriodStatus, ...]  # ended before termination; settle as determined
    unpaid: tuple[PeriodStatus, ...]  # of those, not yet paid in full
    straddling: tuple[PeriodStatus, ...]
    cancelled: tuple[PeriodStatus, ...]
    closeout: CloseoutAmount | None
    termination_fees: tuple[FeeAmount, ...]
    straddling_treatment: StraddlingTreatment

    @property
    def cancelled_states(self) -> dict[tuple[str, str], PeriodPaymentState]:
        return {(str(s.leg_id), str(s.period_id)): PeriodPaymentState.CANCELLED for s in self.cancelled}


def terminate(instrument, statuses: Iterable[PeriodStatus], *, termination_date: date,
              closeout: CloseoutAmount | None = None,
              straddling: StraddlingTreatment | str = StraddlingTreatment.IN_CLOSEOUT) -> TerminationSettlement:
    """Split every period at ``termination_date`` and record the closeout amount and termination fees.

    ``statuses`` come from :func:`.determination.determine_periods`. A
    period ends before termination when its calculation end is before the
    termination date; one starting on or after it is cancelled.
    """
    straddling = StraddlingTreatment(straddling)
    if not instrument.effective_date <= termination_date <= instrument.termination_date:
        raise InvalidSwapTermsError(f"{termination_date} is outside the swap's life "
                                    f"({instrument.effective_date} to {instrument.termination_date})")
    if closeout is not None and {closeout.payer, closeout.receiver} != instrument.roles:
        raise InvalidSwapTermsError("The closeout amount is paid between the swap's two parties")
    periods = {(leg.leg_id, p.period_id): p for leg in instrument.legs for p in instrument.periods(leg.leg_id)}
    owed, straddles, cancelled = [], [], []
    for status in statuses:
        period = periods.get((status.leg_id, status.period_id))
        if period is None:
            raise InvalidSwapTermsError(f"{status.leg_id}/{status.period_id} is not a period of this swap")
        if period.accrual_end < termination_date:
            owed.append(status)
        elif period.accrual_start >= termination_date:
            cancelled.append(status)
        else:
            straddles.append(status)
    if straddling is StraddlingTreatment.SETTLE_IN_FULL:
        owed, straddles = owed + straddles, []
    elif straddling is StraddlingTreatment.CANCEL:
        cancelled, straddles = cancelled + straddles, []
    unpaid = tuple(s for s in owed if s.payment_state is not PeriodPaymentState.PAID)
    fees = tuple(f for f in fee_amounts(instrument, terminated_on=termination_date)
                 if f.kind is FeeKind.TERMINATION)
    return TerminationSettlement(termination_date=termination_date, owed=tuple(owed), unpaid=unpaid,
                                 straddling=tuple(straddles), cancelled=tuple(cancelled), closeout=closeout,
                                 termination_fees=fees, straddling_treatment=straddling)

"""Outstanding exposure of a swap at a cutoff, by kind (section 16).

Each unpaid leg period is placed in exactly one state:

* **undetermined** - its price or volume is still open: commodity exposure
  (the unfixed quantity, by benchmark) plus currency exposure of unknown amount;
* **determined but unpaid** - currency exposure for the amount owed and
  credit exposure to whoever owes it, with no commodity exposure, because no
  price can change it any more;
* **paid or cancelled** - nothing.

The credit record is from ``perspective``'s side: the counterparty role that
owes it money. A period ``perspective`` owes is a payable, reported in
currency exposure but not as credit exposure.

Credit is reported two ways. ``credit`` is per leg, before netting: what each
leg's payer owes. ``net_credit`` runs the unpaid determined amounts through
the swap payment engine, so where the agreement nets payments on a shared
date the credit is the net amount actually owed (a fixed-floating month
owing 780,000 one way and 700,000 the other is 80,000 of credit, not
780,000). Without netting the two views agree.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from ...base.parties import PartyRole
from ..base import SwapInstrument
from ..enums import PeriodDeterminationState, PeriodPaymentState
from ..legs.base import LegInputs
from ..pricing.common_pricing import pricing_inputs
from ..pricing.futures_based import PinnedSchedule
from ..settlement.determination import PaymentRecord, determine_periods
from ..settlement.netting import netting_groups
from .currency import CurrencyExposure, FxExposure, currency_exposures, fx_exposures
from .fixing import SwapFixingSplit, fixing_splits
from .volume import VolumeExposure, leg_sign, remaining_volumes

__all__ = ["CreditExposure", "NetCreditExposure", "OutstandingExposure", "outstanding_exposure"]

_DETERMINED = (PeriodDeterminationState.DETERMINED, PeriodDeterminationState.REVISED)
_CLOSED = (PeriodPaymentState.PAID, PeriodPaymentState.CANCELLED)


@dataclass(frozen=True, slots=True, kw_only=True)
class CreditExposure:
    """A determined amount the counterparty still owes ``perspective``."""

    instrument_id: str
    leg_id: str
    period_id: str
    perspective: str
    counterparty: str  # the role that owes the amount
    currency: str
    amount: Decimal  # positive: owed to perspective
    payment_date: date
    overdue: bool

    @property
    def exposure_id(self) -> str:
        return f"{self.instrument_id}:{self.leg_id}:{self.period_id}:credit"


@dataclass(frozen=True, slots=True, kw_only=True)
class NetCreditExposure:
    """What a counterparty owes ``perspective`` on one payment date after the agreed netting."""

    instrument_id: str
    perspective: str  # the party id (or role, without a trade)
    counterparty: str
    currency: str
    amount: Decimal  # positive: owed to perspective
    payment_date: date
    netted: bool  # False when the agreement does not net, so this is one gross payment
    lines: tuple[tuple[str, str], ...]  # (leg_id, period_id) of every amount it settles
    overdue: bool

    @property
    def exposure_id(self) -> str:
        return f"{self.instrument_id}:{self.payment_date.isoformat()}:{self.currency}:{self.counterparty}:net_credit"


@dataclass(frozen=True, slots=True, kw_only=True)
class OutstandingExposure:
    """Everything a swap still commits ``perspective`` to at ``as_of``, separated by kind."""

    instrument_id: str
    perspective: str
    as_of: date
    commodity: tuple[SwapFixingSplit, ...]  # unfixed quantity of undetermined periods
    volumes: tuple[VolumeExposure, ...]  # remaining volume, fixed and floating legs alike
    currency: tuple[CurrencyExposure, ...]
    fx: tuple[FxExposure, ...]
    credit: tuple[CreditExposure, ...]  # per leg, before netting
    net_credit: tuple[NetCreditExposure, ...] = ()  # after the agreed netting

    def for_period(self, leg_id: str, period_id: str) -> dict[str, tuple]:
        key = (str(leg_id), str(period_id))
        pick = lambda records: tuple(r for r in records if (r.leg_id, r.period_id) == key)
        return {"commodity": pick(self.commodity), "volumes": pick(self.volumes), "currency": pick(self.currency),
                "fx": pick(self.fx), "credit": pick(self.credit)}


def outstanding_exposure(instrument: SwapInstrument, *, as_of: date, perspective: PartyRole | str,
                         inputs: LegInputs | None = None, payments: Iterable[PaymentRecord] = (),
                         expected_volumes: Mapping[str, object] | None = None,
                         pinned: Mapping[tuple[str, str], PinnedSchedule] | None = None,
                         trade=None, convention=None, calendar=None) -> OutstandingExposure:
    """The swap's commodity, volume, currency, FX and credit exposure at ``as_of``.

    ``inputs`` should hold only what was known at the cutoff; ``payments``
    are the payments made by then. ``trade`` names the real parties and
    ``convention`` the netting rules used for ``net_credit``.
    """
    role = PartyRole(perspective)
    inputs = pricing_inputs(instrument, inputs or LegInputs())
    statuses = determine_periods(instrument, inputs, as_of=as_of, payments=payments, calendar=calendar)
    by_key = {(str(s.leg_id), str(s.period_id)): s for s in statuses}
    open_keys = {k for k, s in by_key.items()
                 if s.payment_state not in _CLOSED and s.determination_state not in _DETERMINED}
    commodity = tuple(s for s in fixing_splits(instrument, as_of=as_of, perspective=role, inputs=inputs,
                                               expected_volumes=expected_volumes, pinned=pinned, calendar=calendar)
                      if (s.leg_id, s.period_id) in open_keys)
    volumes = tuple(v for v in remaining_volumes(instrument, as_of=as_of, perspective=role, inputs=inputs,
                                                 expected_volumes=expected_volumes, statuses=statuses,
                                                 calendar=calendar)
                    if by_key[(v.leg_id, v.period_id)].payment_state not in _CLOSED)
    credit = []
    for s in statuses:
        if s.payment_state in _CLOSED or s.determination_state not in _DETERMINED or s.amount.amount is None:
            continue
        leg = instrument.leg(s.leg_id)
        if leg_sign(leg, role) < 0:
            continue
        owed = s.amount.amount - s.paid
        if owed <= 0:
            continue
        credit.append(CreditExposure(
            instrument_id=str(instrument.instrument_id), leg_id=str(s.leg_id), period_id=str(s.period_id),
            perspective=role.value, counterparty=leg.payer.value, currency=str(leg.payment_currency), amount=owed,
            payment_date=s.payment_date, overdue=s.payment_date < as_of))
    return OutstandingExposure(
        instrument_id=str(instrument.instrument_id), perspective=role.value, as_of=as_of, commodity=commodity,
        volumes=volumes, currency=currency_exposures(instrument, statuses, perspective=role),
        fx=fx_exposures(instrument, statuses), credit=tuple(credit),
        net_credit=_net_credit(instrument, statuses, inputs, role, trade, convention, as_of, calendar))


def _net_credit(instrument, statuses, inputs, role, trade, convention, as_of, calendar):
    unpaid = []
    for s in statuses:
        if s.payment_state in _CLOSED or s.determination_state not in _DETERMINED or s.amount.amount is None:
            continue
        owed = s.amount.amount - s.paid
        if owed:
            unrounded = None if s.amount.unrounded_amount is None else s.amount.unrounded_amount - s.paid
            unpaid.append(replace(s.amount, amount=owed, unrounded_amount=unrounded))
    if not unpaid:
        return ()
    me = role.value if trade is None else str(trade.parties[role].party_id)
    found = []
    for group in netting_groups(instrument, inputs, trade=trade, convention=convention, amounts=unpaid,
                                calendar=calendar):
        if not group.payable:
            continue
        for payment in group.payments:
            if payment.receiver != me:
                continue
            found.append(NetCreditExposure(
                instrument_id=str(instrument.instrument_id), perspective=me, counterparty=payment.payer,
                currency=payment.currency, amount=payment.amount, payment_date=payment.payment_date,
                netted=group.netted, lines=payment.lines, overdue=payment.payment_date < as_of))
    return tuple(found)

"""Novation and clearing: a party replaced from an effective date.

These record supplied legal outcomes. Whether a novation is valid, or
whether consent was required, is for the parties and their agreement; the
library records the consent references it is given.

* :func:`novate` replaces one party. Periods paid before the effective date
  stay with the outgoing party; later ones move to the incoming party. The
  swap keeps its identity and terms; its trade record changes.
* :func:`clear` replaces a bilateral swap with two cleared swaps facing the
  clearing house. The bilateral swap ends with links to both.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime

from ...base.parties import PartyRole
from ...base.types import PartyReference
from ..base import SwapTrade
from ..enums import AmendmentKind, PeriodChange, PeriodPaymentState
from ..exceptions import InvalidSwapLifecycleError
from ..settlement.determination import PeriodStatus
from .amendments import AffectedPeriod, PeriodKey, SwapVersion, SwapVersionHistory
from .termination import _ending_version

__all__ = [
    "ClearingResult",
    "NovationRecord",
    "clear",
    "novate",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class NovationRecord:
    novation_id: str
    effective_date: date
    recorded_at: datetime
    role: PartyRole
    outgoing: PartyReference
    incoming: PartyReference
    remaining: PartyReference
    before: SwapTrade
    after: SwapTrade
    outgoing_periods: tuple[PeriodKey, ...]  # settle with the outgoing party
    incoming_periods: tuple[PeriodKey, ...]  # settle with the incoming party
    consent_references: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class ClearingResult:
    history: SwapVersionHistory  # the bilateral swap, ended by its clearing version
    bilateral: SwapTrade
    cleared: tuple[SwapTrade, SwapTrade]  # each original party facing the clearing house
    cleared_histories: tuple[SwapVersionHistory, SwapVersionHistory]


def _trade(history: SwapVersionHistory, trade: SwapTrade | None) -> SwapTrade:
    trade = trade or history.trade
    if trade is None:
        raise InvalidSwapLifecycleError("A party change needs the trade record")
    if trade.instrument.instrument_id != history.instrument.instrument_id:
        raise InvalidSwapLifecycleError("The trade is for a different swap")
    return trade


def novate(history: SwapVersionHistory, statuses: Sequence[PeriodStatus], *, role: PartyRole | str,
           incoming: PartyReference, effective_date: date, recorded_at: datetime, novation_id: str,
           trade: SwapTrade | None = None, consent_references: Sequence[str] = (),
           new_trade_id: str | None = None) -> tuple[SwapVersionHistory, NovationRecord]:
    """Replace the party in ``role`` with ``incoming`` from ``effective_date``.

    Periods whose payment date is before the effective date, or that are
    already paid, stay with the outgoing party.
    """
    before = _trade(history, trade)
    role = PartyRole(role)
    if role not in before.parties:
        raise InvalidSwapLifecycleError(f"The swap has no {role.value} role")
    outgoing = before.party(role)
    remaining = next(p for r, p in before.parties.items() if r is not role)
    if incoming.party_id in (outgoing.party_id, remaining.party_id):
        raise InvalidSwapLifecycleError("The incoming party must be new to the swap")
    instrument = history.instrument
    version = history.next_version()
    new_instrument = replace(instrument, version=version)
    after = replace(before, trade_id=new_trade_id or f"{before.trade_id}-NOV-{novation_id}", instrument=new_instrument,
                    parties={**before.parties, role: incoming}, executed_at=recorded_at)
    periods = {PeriodKey(leg.leg_id, p.period_id): p for leg in instrument.legs for p in instrument.periods(leg.leg_id)}
    status_by = {PeriodKey(s.leg_id, s.period_id): s for s in statuses}
    stays, moves = [], []
    for key, p in periods.items():
        status = status_by.get(key)
        if status is None:
            raise InvalidSwapLifecycleError(f"No status for period {key}")
        paid = status.payment_state is PeriodPaymentState.PAID
        (stays if p.payment_date < effective_date or paid else moves).append(key)
    record = NovationRecord(novation_id=novation_id, effective_date=effective_date, recorded_at=recorded_at, role=role,
                            outgoing=outgoing, incoming=incoming, remaining=remaining, before=before, after=after,
                            outgoing_periods=tuple(stays), incoming_periods=tuple(moves),
                            consent_references=tuple(map(str, consent_references)))
    new_history = history.append(SwapVersion(
        version=version, instrument=new_instrument, kind=AmendmentKind.NOVATION, effective_date=effective_date,
        recorded_at=recorded_at, amendment_id=novation_id,
        affected=tuple(AffectedPeriod(leg_id=k.leg_id, period_id=k.period_id, change=PeriodChange.TRANSFERRED,
                                      before=outgoing.party_id, after=incoming.party_id) for k in moves),
        trade=after, details={"role": role.value, "outgoing": outgoing.party_id, "incoming": incoming.party_id,
                              "consent_references": ",".join(record.consent_references)}))
    return new_history, record


def clear(history: SwapVersionHistory, statuses: Sequence[PeriodStatus], *, clearing_house: PartyReference,
          effective_date: date, recorded_at: datetime, clearing_id: str, trade: SwapTrade | None = None,
          cleared_instrument_ids: tuple[str, str] | None = None) -> ClearingResult:
    """Replace the bilateral swap with two cleared swaps facing ``clearing_house``.

    Each cleared swap has the same economic terms and one original party;
    the clearing house takes the other role. Unsettled periods from the
    effective date move to the cleared swaps; settled ones stay bilateral.
    """
    bilateral = _trade(history, trade)
    if bilateral.cleared_with is not None:
        raise InvalidSwapLifecycleError("The swap is already cleared")
    if clearing_house.party_id in {p.party_id for p in bilateral.parties.values()}:
        raise InvalidSwapLifecycleError("The clearing house is not one of the original parties")
    instrument = history.instrument
    roles = sorted(bilateral.parties, key=lambda r: r.value)
    ids = cleared_instrument_ids or tuple(f"{instrument.instrument_id}-CCP-{r.value}" for r in roles)
    if len(set(ids)) != 2:
        raise InvalidSwapLifecycleError("The two cleared swaps need different ids")
    cleared, histories = [], []
    for kept_role, new_id in zip(roles, ids, strict=True):
        other = next(r for r in roles if r is not kept_role)
        inst = replace(instrument, instrument_id=new_id, version=1,
                       conventions=replace(instrument.conventions, clearing_house=clearing_house))
        t = SwapTrade(trade_id=f"{bilateral.trade_id}-{clearing_id}-{kept_role.value}", instrument=inst,
                      executed_at=recorded_at, parties={kept_role: bilateral.party(kept_role), other: clearing_house},
                      agreement=bilateral.agreement, cleared_with=clearing_house)
        cleared.append(t)
        histories.append(SwapVersionHistory.start(inst, recorded_at=recorded_at, trade=t, amendment_id=clearing_id))
    version = _ending_version(history, statuses, kind=AmendmentKind.CLEARING, effective_date=effective_date,
                              recorded_at=recorded_at, amendment_id=clearing_id, change=PeriodChange.TRANSFERRED,
                              replaced_by=ids, details={"clearing_house": clearing_house.party_id})
    return ClearingResult(history=history.append(version), bilateral=bilateral, cleared=tuple(cleared),
                          cleared_histories=tuple(histories))

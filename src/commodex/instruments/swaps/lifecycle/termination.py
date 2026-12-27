"""Partial and full termination, and conversion to futures.

Termination amounts are supplied, never calculated here (that is valuation).
:mod:`commodex.instruments.cashflows.derivatives.closeout` turns them into
cash flows. Settled periods stay owed: termination cancels only what has not
settled. A swap converted to futures by its clearing house ends, with a
link to the futures holding; its type is never changed in place.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal

from ...base.types import InstrumentReference
from ...cashflows.base import CashFlow
from ...cashflows.derivatives.closeout import (
    CloseoutComponentKind,
    CloseoutComponentSpec,
    CloseoutSpec,
    build_closeout_cashflows,
)
from ..base import SwapTrade
from ..enums import AmendmentKind, PeriodChange
from ..exceptions import InvalidSwapAmendmentError, InvalidSwapLifecycleError
from ..settlement.determination import PeriodStatus
from ..settlement.termination import (
    CloseoutAmount,
    StraddlingTreatment,
    TerminationSettlement,
    terminate,
)
from .amendments import (
    AffectedPeriod,
    PartlyFixedRule,
    PeriodKey,
    SwapVersion,
    SwapVersionHistory,
    amend_volume,
    is_protected,
)

__all__ = [
    "ConversionToFutures",
    "TerminationOutcome",
    "closeout_cashflows",
    "convert_to_futures",
    "terminate_fully",
    "terminate_partially",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class TerminationOutcome:
    history: SwapVersionHistory
    cashflows: tuple[CashFlow, ...]  # the termination payment; empty when none was supplied
    settlement: TerminationSettlement | None = None  # full termination: owed, straddling and cancelled periods


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversionToFutures:
    history: SwapVersionHistory
    futures: tuple[InstrumentReference, ...]
    holding_id: str


def _trade(history: SwapVersionHistory, trade: SwapTrade | None) -> SwapTrade:
    trade = trade or history.trade
    if trade is None:
        raise InvalidSwapLifecycleError("A termination payment needs the trade, to know who the parties are")
    return trade


def closeout_cashflows(trade: SwapTrade, amount: CloseoutAmount, *, closeout_date: date, event_id: str,
                       partial_fraction: Decimal | None = None,
                       kind: CloseoutComponentKind = CloseoutComponentKind.AGREED_TERMINATION_AMOUNT,
                       valuation_timestamp: datetime | None = None) -> tuple[CashFlow, ...]:
    """The supplied termination amount as cash flows, from its payer to its receiver."""
    fraction = Decimal(1) if partial_fraction is None else partial_fraction
    spec = CloseoutSpec(
        cashflow_id_prefix=f"{trade.trade_id}-{event_id}", instrument_id=trade.instrument.instrument_id,
        nominal_payer=trade.party(amount.payer), nominal_receiver=trade.party(amount.receiver),
        closeout_date=closeout_date, payment_date=amount.payment_date,
        components=(CloseoutComponentSpec(component_id=event_id, kind=kind, currency=amount.currency,
                                          signed_amount=amount.amount, valuation_provider_id=amount.source,
                                          valuation_timestamp=valuation_timestamp, terminated_fraction=fraction,
                                          description=f"Termination amount determined by {amount.source}"),),
        is_partial_termination=partial_fraction is not None, terminated_fraction=fraction,
        lifecycle_event_id=event_id)
    return tuple(build_closeout_cashflows(spec))


def terminate_partially(history: SwapVersionHistory, statuses: Sequence[PeriodStatus], *, fraction,
                        effective_date: date, recorded_at: datetime, amendment_id: str,
                        termination_amount: CloseoutAmount | None, trade: SwapTrade | None = None,
                        partly_fixed: PartlyFixedRule | None = None,
                        description: str | None = None) -> TerminationOutcome:
    """End ``fraction`` of the remaining volume on every leg, with the supplied payment.

    Remaining periods keep ``1 - fraction`` of their volume; settled ones keep
    all of it. A partly fixed period follows the stated rule.
    """
    fraction = Decimal(str(fraction))
    if not Decimal(0) < fraction < 1:
        raise InvalidSwapAmendmentError("A partial termination ends a fraction strictly between 0 and 1; "
                                        "use terminate_fully for all of it")
    details = {"terminated_fraction": format(fraction, "f")}
    if termination_amount is not None:
        details.update(termination_amount=format(termination_amount.amount, "f"),
                       termination_currency=str(termination_amount.currency),
                       termination_payer=termination_amount.payer.value, termination_source=termination_amount.source)
    new_history = amend_volume(history, statuses, scale=1 - fraction, effective_date=effective_date,
                               recorded_at=recorded_at, amendment_id=amendment_id, partly_fixed=partly_fixed,
                               kind=AmendmentKind.PARTIAL_TERMINATION, details=details, description=description)
    flows = () if termination_amount is None else closeout_cashflows(
        _trade(history, trade), termination_amount, closeout_date=effective_date, event_id=amendment_id,
        partial_fraction=fraction, kind=CloseoutComponentKind.PARTIAL_TERMINATION)
    return TerminationOutcome(history=new_history, cashflows=flows)


def _ending_version(history: SwapVersionHistory, statuses: Sequence[PeriodStatus], *, kind: AmendmentKind,
                    effective_date: date, recorded_at: datetime, amendment_id: str, change: PeriodChange,
                    replaced_by: Sequence[str] = (), details=None, description=None,
                    trade: SwapTrade | None = None, settlement: TerminationSettlement | None = None) -> SwapVersion:
    """A version that ends the swap: unsettled later periods are cancelled or transferred."""
    instrument = history.instrument
    if history.latest.terminates:
        raise InvalidSwapLifecycleError(f"Swap {instrument.instrument_id} has already ended")
    if settlement is not None:
        ending = {PeriodKey(s.leg_id, s.period_id) for s in settlement.cancelled}
    else:
        periods = {PeriodKey(leg.leg_id, p.period_id): p for leg in instrument.legs
                   for p in instrument.periods(leg.leg_id)}
        ending = {PeriodKey(s.leg_id, s.period_id) for s in statuses
                  if not is_protected(s) and periods[PeriodKey(s.leg_id, s.period_id)].accrual_start >= effective_date}
    protected = tuple(PeriodKey(s.leg_id, s.period_id) for s in statuses if is_protected(s))
    version = history.next_version()
    return SwapVersion(
        version=version, instrument=replace(instrument, version=version), kind=kind, effective_date=effective_date,
        recorded_at=recorded_at, amendment_id=amendment_id,
        affected=tuple(AffectedPeriod(leg_id=k.leg_id, period_id=k.period_id, change=change) for k in sorted(ending)),
        protected=protected, trade=trade or history.trade, replaced_by=tuple(replaced_by), details=details or {},
        description=description)


def terminate_fully(history: SwapVersionHistory, statuses: Sequence[PeriodStatus], *, termination_date: date,
                    recorded_at: datetime, amendment_id: str, termination_amount: CloseoutAmount | None,
                    trade: SwapTrade | None = None,
                    straddling: StraddlingTreatment | str = StraddlingTreatment.IN_CLOSEOUT,
                    description: str | None = None) -> TerminationOutcome:
    """End every remaining period on ``termination_date``, with the supplied payment.

    Periods that ended before the date stay owed. One running across it is
    covered by the termination amount unless ``straddling`` says otherwise.
    """
    settlement = terminate(history.instrument, statuses, termination_date=termination_date,
                           closeout=termination_amount, straddling=straddling)
    settled = [f"{s.leg_id}/{s.period_id}" for s in settlement.cancelled if is_protected(s)]
    if settled:
        raise InvalidSwapAmendmentError(f"Termination would cancel settled periods: {', '.join(settled)}")
    details = {"straddling": StraddlingTreatment(straddling).value}
    if termination_amount is not None:
        details.update(termination_amount=format(termination_amount.amount, "f"),
                       termination_currency=str(termination_amount.currency),
                       termination_payer=termination_amount.payer.value, termination_source=termination_amount.source)
    version = _ending_version(history, statuses, kind=AmendmentKind.FULL_TERMINATION, effective_date=termination_date,
                              recorded_at=recorded_at, amendment_id=amendment_id, change=PeriodChange.CANCELLED,
                              details=details, description=description, settlement=settlement)
    flows = () if termination_amount is None else closeout_cashflows(
        _trade(history, trade), termination_amount, closeout_date=termination_date, event_id=amendment_id)
    return TerminationOutcome(history=history.append(version), cashflows=flows, settlement=settlement)


def convert_to_futures(history: SwapVersionHistory, statuses: Sequence[PeriodStatus], *,
                       futures: Sequence[InstrumentReference], holding_id: str, effective_date: date,
                       recorded_at: datetime, amendment_id: str, description: str | None = None) -> ConversionToFutures:
    """End the swap and link the futures holding that replaces it.

    Its unsettled periods from ``effective_date`` are transferred to the
    holding; settled ones remain on the swap. Futures are referred to, never
    imported.
    """
    futures = tuple(futures)
    if not futures or not all(isinstance(f, InstrumentReference) for f in futures):
        raise InvalidSwapLifecycleError("Name the futures contracts by InstrumentReference")
    if not str(holding_id).strip():
        raise InvalidSwapLifecycleError("Name the futures holding that replaces the swap")
    links = (f"futures_holding:{holding_id}", *(f"futures:{f.instrument_id}" for f in futures))
    version = _ending_version(history, statuses, kind=AmendmentKind.CONVERSION_TO_FUTURES,
                              effective_date=effective_date, recorded_at=recorded_at, amendment_id=amendment_id,
                              change=PeriodChange.TRANSFERRED, replaced_by=links,
                              details={"holding_id": str(holding_id)}, description=description)
    return ConversionToFutures(history=history.append(version), futures=futures, holding_id=str(holding_id))

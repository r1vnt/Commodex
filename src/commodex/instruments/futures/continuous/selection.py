"""Which contract (or contracts, with weights) a continuous series uses on each day.

Roll dates come from the definition's Calendar roll trigger: a contract
event (last trade, first notice, first position, ...) less a lead time in
business days, or a fixed date. Liquidity-based selections use only the
volume and open-interest observations known at the series cutoff, and only
for sessions up to the day being selected, so a series built for a past
date never sees later activity.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal, localcontext

from ....core.calendar.business_days import add_business_days
from ....core.calendar.rolling.enums import (
    ContractSelectionType,
    RollTriggerType,
    RollWeightProfile,
)
from ....core.calendar.rolling.roll_weights import generate_roll_weights
from ..base import FuturesInstrument
from ..classification import listing_status
from ..enums import ListingStatus
from ..exceptions import FuturesValidationError, UnsupportedFuturesTypeError
from ..expiry.dates import ContractDate, contract_dates
from ..types import exact_decimal
from .definition import ContinuousSeriesDefinition, RollDateConvention, RollWeighting

__all__ = ["ActivityObservation", "Holding", "Selection", "blend_shares", "roll_date_of", "select_on"]

_EVENT_DATES = {"LTD": ContractDate.LAST_TRADE, "FND": ContractDate.FIRST_NOTICE,
                "FPD": ContractDate.FIRST_POSITION, "EXP": ContractDate.EXPIRY,
                "FDD": ContractDate.FIRST_DELIVERY, "LND": ContractDate.LAST_NOTICE}


@dataclass(frozen=True, slots=True, kw_only=True)
class ActivityObservation:
    """Volume and open interest for one contract and session, as known at ``known_at``."""

    instrument_id: str
    session: date
    known_at: datetime
    volume: Decimal | None = None
    open_interest: Decimal | None = None

    def __post_init__(self):
        if not isinstance(self.known_at, datetime) or self.known_at.utcoffset() is None:
            raise FuturesValidationError("known_at must be timezone-aware")
        for name in ("volume", "open_interest"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, exact_decimal(getattr(self, name), name, positive=True))


@dataclass(frozen=True, slots=True, kw_only=True)
class Holding:
    instrument: FuturesInstrument
    weight: Decimal

    @property
    def instrument_id(self) -> str:
        return str(self.instrument.instrument_id)


@dataclass(frozen=True, slots=True, kw_only=True)
class Selection:
    day: date
    holdings: tuple[Holding, ...]  # weights sum to one
    reason: str


def roll_date_of(definition: ContinuousSeriesDefinition, instrument: FuturesInstrument, *, calendar=None) -> date:
    """The day the series rolls out of ``instrument``."""
    trigger = definition.roll_strategy.trigger
    if trigger.trigger_type is RollTriggerType.FIXED_DATE:
        if trigger.fixed_date is None:
            raise FuturesValidationError("A fixed-date trigger states its date")
        return trigger.fixed_date
    which = _EVENT_DATES.get(trigger.event_type.upper())
    if which is None:
        raise UnsupportedFuturesTypeError(f"Roll event {trigger.event_type} is not supported")
    anchor = contract_dates(instrument).get(which)
    if anchor is None:
        raise FuturesValidationError(f"{instrument.instrument_id} has no {which.value} date for its roll")
    lead = trigger.lead_time.days
    return add_business_days(anchor, -lead, calendar) if lead else anchor


def _still_held(definition, instrument, day, calendar) -> bool:
    roll = roll_date_of(definition, instrument, calendar=calendar)
    if definition.roll_date is RollDateConvention.NEW_CONTRACT:
        return day < roll
    return day <= roll


def _tradable(instrument, day) -> bool:
    return listing_status(instrument.lifecycle, day) is ListingStatus.TRADING


def _latest_activity(activity, instrument_id, day, known_at, field):
    best = None
    for obs in activity:
        if obs.instrument_id != instrument_id or obs.session > day or obs.known_at > known_at:
            continue
        if getattr(obs, field) is None:
            continue
        if best is None or (obs.session, obs.known_at) > (best.session, best.known_at):
            best = obs
    return getattr(best, field) if best is not None else None


def blend_shares(definition: ContinuousSeriesDefinition) -> tuple[Decimal, ...]:
    """The new contract's share on each of the window's ``n`` days, from the strategy's Calendar weight profile.

    Generated profiles are evaluated over ``n + 1`` transfers so that the old
    contract still has weight on the last day it is held; a custom profile's
    ``n + 1`` cumulative states are used as given (state 0 is the day before
    the window).
    """
    profile = definition.roll_strategy.weight_profile
    n = definition.window_days
    if profile.profile_type is RollWeightProfile.CUSTOM:
        states = generate_roll_weights(profile)
    else:
        states = generate_roll_weights(replace(profile, transfer_steps=n + 1, precision=definition.precision))
    return tuple(states[1:n + 1])


def _blend(definition, old, new, day, calendar) -> tuple[Holding, ...]:
    """Weights during a weighted roll, following the strategy's weight profile day by day."""
    n = definition.window_days
    roll = roll_date_of(definition, old, calendar=calendar)
    last_old_day = roll if definition.roll_date is RollDateConvention.OLD_CONTRACT else \
        add_business_days(roll, -1, calendar)
    start = add_business_days(last_old_day, -(n - 1), calendar)
    if day < start:
        return (Holding(instrument=old, weight=Decimal(1)),)
    step, cursor = 1, start
    while cursor < day:
        cursor = add_business_days(cursor, 1, calendar)
        step += 1
    new_share = blend_shares(definition)[step - 1]
    with localcontext() as ctx:
        ctx.prec = definition.precision
        old_share = 1 - new_share
    if new_share == 0:
        return (Holding(instrument=old, weight=Decimal(1)),)
    if old_share == 0:
        return (Holding(instrument=new, weight=Decimal(1)),)
    return (Holding(instrument=old, weight=old_share), Holding(instrument=new, weight=new_share))


def select_on(definition: ContinuousSeriesDefinition, contracts: Sequence[FuturesInstrument], day: date, *,
              known_at: datetime, activity: Iterable[ActivityObservation] = (), calendar=None) -> Selection:
    """The holdings of the series on ``day`` (constant maturity is handled in ``constant_maturity``)."""
    if definition.weighting is RollWeighting.CONSTANT_MATURITY:
        raise FuturesValidationError("Use constant_maturity.cm_selection for constant-maturity series")
    ordered = sorted(contracts, key=lambda c: (c.maturity.start, str(c.instrument_id)))
    live = [c for c in ordered if _tradable(c, day) and _still_held(definition, c, day, calendar)]
    kind = definition.selection.selection_type
    activity = tuple(activity)
    if kind is ContractSelectionType.BENCHMARK_DESIGNATED:
        by_id = {str(c.instrument_id): c for c in live}
        chosen = next((by_id[i] for i in definition.selection.designated_contract_ids if i in by_id), None)
        reason = "first designated contract still held"
    elif kind in (ContractSelectionType.HIGHEST_VOLUME, ContractSelectionType.HIGHEST_OPEN_INTEREST,
                  ContractSelectionType.MOST_LIQUID):
        field = "volume" if kind is ContractSelectionType.HIGHEST_VOLUME else "open_interest"
        scored = [(c, _latest_activity(activity, str(c.instrument_id), day, known_at, field)) for c in live]
        known = [(c, s) for c, s in scored if s is not None]
        if len(known) != len(scored) or not known:
            unknown = [str(c.instrument_id) for c, s in scored if s is None]
            raise FuturesValidationError(f"No {field.replace('_', ' ')} known by {known_at.isoformat()} for "
                                         f"{', '.join(unknown) or 'any contract'} on {day}")
        chosen = max(known, key=lambda cs: (cs[1], -ordered.index(cs[0])))[0]
        reason = f"highest {field.replace('_', ' ')} known at the cutoff"
    else:
        rank = definition.selection.deferred_rank if kind is ContractSelectionType.NTH_DEFERRED else 1
        chosen = live[rank - 1] if len(live) >= rank else None
        reason = f"contract {rank} among those still held"
    if chosen is None:
        raise FuturesValidationError(f"No contract to hold on {day} for series {definition.key}")
    holdings = (Holding(instrument=chosen, weight=Decimal(1)),)
    if definition.weighting is RollWeighting.WEIGHTED:
        later = [c for c in live if c.maturity.start > chosen.maturity.start]
        if later:
            holdings = _blend(definition, chosen, later[0], day, calendar)
            if len(holdings) == 2:
                reason += "; weighted roll window"
    return Selection(day=day, holdings=holdings, reason=reason)

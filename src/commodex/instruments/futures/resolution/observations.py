"""Average-price fixings read through the shared observation provider.

An average-price contract's final price is the average of its fixings. When
no final price is supplied and the context has an observation provider,
each fixing day up to the evaluated date is asked for, as of the knowledge
cutoff. The result is an estimate until every fixing is in, so a partial
average can never trigger final settlement.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from ..enums import ContractVariant
from ..settlement.final import FinalPrice, final_from_average
from ..types import exact_decimal

__all__ = ["average_final_from_observations", "fixing_calendar", "fixing_observables", "observed_fixings"]


def fixing_calendar(instrument, context):
    """The contract's settlement calendar from the context's calendar resolver; None means weekdays.

    The calendar is the settlement terms' calendar, else the conventions'
    settlement calendar, resolved as of the knowledge cutoff.
    """
    resolver = getattr(context, "calendar_resolver", None)
    if resolver is None:
        return None
    reference = instrument.settlement_terms.calendar_reference or instrument.conventions.settlement_calendar
    if reference is None:
        return None
    return resolver.resolve(reference.calendar_id, effective_date=context.effective_at.date(), as_of=context.as_of)


def fixing_observables(instrument, calendar=None) -> tuple[tuple[date, str | None], ...]:
    """Each fixing day with the observable it reads: the pinned future's id, or the final price observable."""
    rules = instrument.variant(ContractVariant.AVERAGE_PRICE)
    if rules is None:
        return ()
    default = instrument.settlement_terms.final_price.observable_id
    if rules.fixings:
        return tuple((f.day, str(f.future.instrument_id) if f.future is not None else default) for f in rules.fixings)
    return tuple((day, default) for day in rules.fixing_days(instrument, calendar))


def _value(observation, cutoff):
    if observation is None:
        return None
    for name in ("received_at", "published_at"):
        moment = getattr(observation, name, None)
        if moment is not None and getattr(moment, "value", moment) > cutoff:
            return None  # reported after the cutoff: not known yet
    if isinstance(observation, (Decimal, int, str)) and not isinstance(observation, bool):
        return exact_decimal(observation, "observation")
    value = getattr(observation, "value", None)
    if value is None or isinstance(value, bool):
        return None
    return exact_decimal(value, "observation")


def observed_fixings(instrument, context) -> dict[date, Decimal]:
    """Fixing day → observed price, for the days up to the evaluated date known at the cutoff."""
    provider = context.observation_provider
    if provider is None:
        return {}
    day_limit, cutoff = context.effective_at.date(), context.cutoff
    found = {}
    for day, observable_id in fixing_observables(instrument, fixing_calendar(instrument, context)):
        if day > day_limit or observable_id is None:
            continue
        value = _value(provider.get_observation(observable_id, observation_date=day, as_of=cutoff), cutoff)
        if value is not None:
            found[day] = value
    return found


def average_final_from_observations(instrument, context) -> FinalPrice | None:
    """The period average from observed fixings (an estimate until complete); None with nothing observed."""
    fixings = observed_fixings(instrument, context)
    if not fixings:
        return None
    return final_from_average(instrument, fixings, published_at=context.cutoff, received_at=context.cutoff,
                              calendar=fixing_calendar(instrument, context))

"""Forward freight agreements (section 19.1).

A forward freight agreement is a generic cash-settled forward: the
contract rate ``K`` is the instrument's fixed price, and the settlement rate
``R`` is the average of a route index over the settlement month, so the
existing cash-settled machinery pays ``C = Q (R - K)`` to the buyer.
``Q`` is in days for a time-charter route and tonnes for a voyage or
Worldscale route, matching the rate's unit.

Builders:

* :func:`publication_dates` -- the index days of a month, from explicit
  dates or a supplied calendar (no weekday convention is assumed);
* :func:`monthly_average_rate` -- the averaged route index for a month,
  optionally only the last N index days;
* :func:`route_differential` -- a long route minus a short route, for
  forward rate differentials;
* :func:`freight_forward` -- one settlement month;
* :func:`freight_strip` -- one forward per month (quarters, calendar years).

:func:`classify_freight` reports when a strip settles recurring
fixed-for-floating amounts, which is economically a freight swap and may
belong in the future Swaps package.
"""

from __future__ import annotations

import calendar as _calendar
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from ....core.units import Q_
from ...base.enums import TradeDirection
from ...cashflows.money import Money, _exact_decimal
from ...observables.types import ObservableReference, ObservationKey
from ...specifications.identifiers import _text
from ...spot.pricing import PriceFixing
from ..base import ForwardInstrument, ForwardStrip
from ..commodity import CommodityForward
from ..contracts.cash_settled import cash_settled
from ..contracts.outright import ForwardContract
from ..exceptions import ForwardValidationError, MissingForwardInputError
from ..pricing import average_price, basis_price, fixed_price
from ..pricing.formula import get_fixings
from ..references import CommodityReference, SpecificationReference
from ..settlement.multi_currency import (
    ConversionResult,
    CurrencyConversionTerms,
    convert_amount,
)
from ..terms import ForwardDeliveryTerms, ForwardQuantityTerms, ForwardSettlementTerms
from .route import FreightRateBasis, FreightRoute, WorldscaleFlatRates

__all__ = [
    "FreightClassification",
    "FreightForward",
    "FreightStrip",
    "classify_freight",
    "freight_forward",
    "freight_strip",
    "index_fixings",
    "monthly_average_rate",
    "publication_dates",
    "route_differential",
]


def _month_bounds(year: int, month: int) -> tuple[date, date]:
    if not 1 <= month <= 12:
        raise ForwardValidationError(f"Invalid month {month}")
    return date(year, month, 1), date(year, month, _calendar.monthrange(year, month)[1])


def publication_dates(year: int, month: int, *, calendar=None, dates: Iterable[date] = ()) -> tuple[date, ...]:
    """The index publication days in a month: explicit ``dates`` or the calendar's business days."""
    first, last = _month_bounds(year, month)
    explicit = tuple(sorted(set(dates)))
    if explicit and calendar is not None:
        raise ForwardValidationError("Give explicit publication dates or a calendar, not both")
    if explicit:
        if any(not first <= d <= last for d in explicit):
            raise ForwardValidationError("Publication dates must fall in the settlement month")
        return explicit
    if calendar is None:
        raise MissingForwardInputError("Supply the index publication dates or a publication calendar")
    days = tuple(first + timedelta(n) for n in range((last - first).days + 1)
                 if calendar.is_business_day(first + timedelta(n)))
    if not days:
        raise ForwardValidationError(f"No publication days in {year}-{month:02d}")
    return days


def index_fixings(route: FreightRoute, dates: Iterable[date]) -> tuple[PriceFixing, ...]:
    return tuple(PriceFixing(name=f"{route.index_id}@{d.isoformat()}",
                             reference=ObservableReference(observable_id=route.index_id),
                             key=ObservationKey(observation_date=d)) for d in dates)


def monthly_average_rate(route: FreightRoute, year: int, month: int, *, currency: str, calendar=None,
                         dates: Iterable[date] = (), last_days: int | None = None,
                         weights: Mapping[date, object] | None = None):
    """Average of the route index over the month (or its last ``last_days`` index days).

    Index days are weighted equally unless ``weights`` gives each day's
    contractual weight; every averaged day must then have one.
    """
    days = publication_dates(year, month, calendar=calendar, dates=dates)
    if last_days is not None:
        if type(last_days) is not int or not 0 < last_days <= len(days):
            raise ForwardValidationError(f"last_days must be between 1 and {len(days)}")
        days = days[-last_days:]
    terms = {"currency": currency, "quotation_unit": route.rate_unit(currency)}
    if weights is None:
        return average_price(index_fixings(route, days), **terms)
    weights = dict(weights)
    if missing := [d for d in days if d not in weights]:
        raise MissingForwardInputError(f"No averaging weight for {missing}")
    if stray := set(weights) - set(days):
        raise ForwardValidationError(f"Weights for days that are not averaged: {sorted(stray)}")
    return average_price(index_fixings(route, days), weights=[weights[d] for d in days], **terms)


def route_differential(long_route: FreightRoute, short_route: FreightRoute, year: int, month: int, *,
                       currency: str, calendar=None, dates: Iterable[date] = ()):
    """Average of ``long_route`` minus average of ``short_route`` over the month (same rate basis)."""
    if long_route.basis is not short_route.basis or long_route.route_id == short_route.route_id:
        raise ForwardValidationError("A rate differential needs two different routes on the same rate basis")
    legs = [monthly_average_rate(r, year, month, currency=currency, calendar=calendar, dates=dates)
            for r in (long_route, short_route)]
    return basis_price(*legs, currency=currency, quotation_unit=long_route.rate_unit(currency))


@dataclass(frozen=True, slots=True, kw_only=True)
class FreightForward(CommodityForward):
    """A cash-settled forward on a freight route (or a route differential).

    The contract quantity is in days for time-charter routes and in a mass
    for voyage and Worldscale routes. A Worldscale route needs its flat
    rates: the contract rate is the per-tonne equivalent of the agreed points.
    """

    route: FreightRoute
    spread_route: FreightRoute | None = None
    worldscale: WorldscaleFlatRates | None = None

    def __post_init__(self):
        CommodityForward.__post_init__(self)
        if not isinstance(self.route, FreightRoute):
            raise ForwardValidationError("Expected a freight route")
        if not self.financial:
            raise ForwardValidationError("A forward freight agreement is cash settled; use a charter for "
                                         "physical transportation")
        unit = self.route.quantity_unit
        self.require_quantity_unit(lambda u: Q_(1, u).is_compatible_with(unit), f"in {unit}s")
        self.require_price_basis(unit)
        if self.spread_route is not None and (
                not isinstance(self.spread_route, FreightRoute) or self.spread_route.basis is not self.route.basis):
            raise ForwardValidationError("A spread route must share the route's rate basis")
        if self.route.basis is FreightRateBasis.WORLDSCALE:
            if not isinstance(self.worldscale, WorldscaleFlatRates) or self.worldscale.route_id != self.route.route_id:
                raise ForwardValidationError("A Worldscale route needs its own flat rates")
        elif self.worldscale is not None:
            raise ForwardValidationError("Flat rates apply only to Worldscale routes")

    def reference_fixings(self) -> tuple[PriceFixing, ...]:
        """The index fixings the settlement rate averages."""
        return get_fixings(self.contract.settlement_reference)

    @property
    def settlement_month(self) -> tuple[int, int]:
        start = self.instrument.delivery_terms.delivery_start
        return start.year, start.month

    def settlement_amount(self, settlement_rate, *, conversion: CurrencyConversionTerms | None = None,
                          fx_fixing=None) -> Money | ConversionResult:
        """``Q (R - K)`` from the buyer's side (negated for a seller), optionally converted.

        Use this to check or report a supplied settlement rate; the contract's
        own ``resolve`` computes the same amount from index observations.
        """
        terms = self.instrument.pricing_terms
        if terms.fixed_price is None:
            raise ForwardValidationError("The contract rate is not fixed")
        quantity = Decimal(str(self.instrument.quantity_terms.quantity))
        rate = _exact_decimal(settlement_rate, "settlement rate")
        amount = quantity * (rate - _exact_decimal(terms.fixed_price, "contract rate"))
        if self.contract.direction is TradeDirection.SELL:
            amount = -amount
        money = Money(amount=amount, currency=terms.currency)
        if conversion is None:
            return money
        return convert_amount(money, conversion, fixing=fx_fixing, anchor=self.instrument.maturity_date)


def freight_forward(forward_id: str, route: FreightRoute, year: int, month: int, *, quantity, contract_rate,
                    currency: str, direction, trade_date: date, calendar=None, dates: Iterable[date] = (),
                    spread_route: FreightRoute | None = None, worldscale: WorldscaleFlatRates | None = None,
                    worldscale_points=None, settlement_currency: str | None = None, fx_methodology: str | None = None,
                    last_days: int | None = None, weights: Mapping[date, object] | None = None,
                    flat_rate_year: int | None = None) -> FreightForward:
    """One settlement month of a forward freight agreement.

    For a Worldscale route pass ``worldscale_points`` instead of
    ``contract_rate``; it is converted with the flat rate of ``flat_rate_year``
    (the settlement year unless the contract names another, e.g. the trade
    year)
    Settling in another currency needs the contractual ``fx_methodology``.
    """
    first, last = _month_bounds(year, month)
    if route.basis is FreightRateBasis.WORLDSCALE:
        if worldscale is None or worldscale_points is None or contract_rate is not None:
            raise ForwardValidationError("A Worldscale forward is agreed in points with the route's flat rates")
        contract_rate = worldscale.to_rate(worldscale_points, year if flat_rate_year is None else flat_rate_year)
    elif worldscale_points is not None or flat_rate_year is not None:
        raise ForwardValidationError("Worldscale points and flat-rate years apply only to Worldscale routes")
    unit = route.rate_unit(currency)
    if spread_route is not None:
        reference = route_differential(route, spread_route, year, month, currency=currency, calendar=calendar,
                                       dates=dates)
    else:
        reference = monthly_average_rate(route, year, month, currency=currency, calendar=calendar, dates=dates,
                                         last_days=last_days, weights=weights)
    instrument = ForwardInstrument(
        instrument_id=_text(forward_id, "forward_id"), trade_date=trade_date,
        commodity=CommodityReference(commodity_id=f"FREIGHT-{route.route_id}"),
        specification=SpecificationReference(specification_id=route.route_id),
        quantity_terms=ForwardQuantityTerms(quantity=quantity, unit=route.quantity_unit),
        pricing_terms=fixed_price(contract_rate, currency=currency, quotation_unit=unit),
        delivery_terms=ForwardDeliveryTerms(delivery_start=first, delivery_end=last),
        settlement_terms=ForwardSettlementTerms(settlement_method="cash",
                                                settlement_currency=settlement_currency or currency),
        maturity_date=last,
    )
    contract = cash_settled(instrument, reference=reference, direction=direction, fx_methodology=fx_methodology)
    return FreightForward(contract=contract, route=route, spread_route=spread_route, worldscale=worldscale)


@dataclass(frozen=True, slots=True)
class FreightClassification:
    settlements: int
    recurring_fixed_for_floating: bool
    suggested_family: str | None
    reason: str


def classify_freight(forwards: Sequence[FreightForward]) -> FreightClassification:
    """Whether a set of freight forwards is economically a freight swap.

    Several separately settled months at one fixed contract rate against the
    same floating route are recurring fixed-for-floating settlements; the
    Swaps package is the more suitable owner. Nothing is reclassified here.
    """
    forwards = tuple(forwards)
    if not forwards or any(not isinstance(f, FreightForward) for f in forwards):
        raise ForwardValidationError("Expected freight forwards")
    months = {f.settlement_month for f in forwards}
    rates = {f.instrument.pricing_terms.fixed_price for f in forwards}
    routes = {(f.route.route_id, f.spread_route.route_id if f.spread_route else None) for f in forwards}
    recurring = len(months) > 1 and len(rates) == 1 and len(routes) == 1
    if recurring:
        return FreightClassification(len(months), True, "swaps",
                                     f"{len(months)} monthly fixed-for-floating settlements on one route at one rate")
    return FreightClassification(len(months), False, None,
                                 "a single settlement" if len(months) == 1 else "settlements differ in rate or route")


@dataclass(frozen=True, slots=True)
class FreightStrip:
    strip: ForwardStrip
    forwards: tuple[FreightForward, ...]
    classification: FreightClassification

    @property
    def contracts(self) -> tuple[ForwardContract, ...]:
        return tuple(f.contract for f in self.forwards)


def freight_strip(strip_id: str, route: FreightRoute, months: Iterable[tuple[int, int]], *, quantity_per_month,
                  contract_rate=None, currency: str, direction, trade_date: date, calendar=None,
                  dates_by_month=None, **terms) -> FreightStrip:
    """One forward per month at the same contract rate (a quarter, season or calendar strip)."""
    months = tuple(months)
    if not months or len(set(months)) != len(months):
        raise ForwardValidationError("A strip needs distinct settlement months")
    dates_by_month = dict(dates_by_month or {})
    forwards = tuple(
        freight_forward(f"{strip_id}-{y:04d}-{m:02d}", route, y, m, quantity=quantity_per_month,
                        contract_rate=contract_rate, currency=currency, direction=direction, trade_date=trade_date,
                        calendar=calendar, dates=dates_by_month.get((y, m), ()), **terms)
        for y, m in sorted(months))
    strip = ForwardStrip(strip_id=_text(strip_id, "strip_id"), forwards=tuple(f.instrument for f in forwards))
    return FreightStrip(strip, forwards, classify_freight(forwards))

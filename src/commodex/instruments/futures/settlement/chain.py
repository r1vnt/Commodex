"""The settlement chain: one ordered record per clearing period.

Each record stores the opening holding, the fills, the prior price, the
settlement price and its version, the payment (with any intraday calls and the
end-of-day remainder) and the closing holding.

Rules the chain enforces:

* A period's prior price is the previous period's settlement price, as known
  when the period was struck. The first period's prior is ``initial_price``.
* A period is struck no earlier than its cutoff, and not before its price is
  received or the previous period is struck. A period struck after its cutoff
  is paid on the next scheduled payment date, never on a date already passed.
* A missing settlement price leaves the period ``UNRESOLVED``; every later
  period stays ``PROVISIONAL`` with no payment. Nothing is estimated. A
  :class:`ChainGap` reports, for information only, the exact value of the move
  across the gap from the prices that *are* known.
* A price version received after the period was struck becomes a
  :class:`~.corrections.SettlementCorrection`, using the holdings as known when
  the revision was received.
* A trade booked, busted or corrected after its period was struck becomes a
  :class:`PositionCatchUp`: the move from its price to the latest struck price,
  paid when it is booked. Periods struck afterwards include it in their holding.
* Intraday calls are part of the day's variation; the end-of-day payment is
  the remainder.

Corrections and catch-ups are paid on the next scheduled payment date after
they are recorded. Holdings and fills come from the position ledger, so the
chain and the ledger can never disagree about what was held, and
:meth:`SettlementChain.reconcile` proves that everything paid equals the value
of every position, as currently known, from entry to the latest price.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from itertools import pairwise

from ...cashflows.base import CashFlow
from ...cashflows.margin.variation_margin import VariationMarginResult
from ...cashflows.references import PartyReference
from ..base import FuturesInstrument
from ..enums import PositionEventKind
from ..exceptions import FuturesValidationError
from ..positions.ledger import PositionLedger
from ..types import exact_decimal
from .corrections import SettlementCorrection, strike_correction
from .daily import PeriodFill, strike_variation, variation_amount
from .intraday import IntradayCall, split_period, supplied_difference
from .prices import SettlementPrice, SettlementPriceBook, SettlementPriceKind

__all__ = [
    "ChainGap",
    "ChainPeriod",
    "ChainSession",
    "PeriodStatus",
    "PositionCatchUp",
    "SettlementChain",
    "build_chain",
]


class PeriodStatus(StrEnum):
    SETTLED = "settled"
    UNRESOLVED = "unresolved"  # its settlement price is missing
    PROVISIONAL = "provisional"  # an earlier period is unresolved


def _aware(value, name):
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise FuturesValidationError(f"{name} must be a timezone-aware datetime")
    return value


@dataclass(frozen=True, slots=True, kw_only=True)
class ChainSession:
    """One clearing period.

    ``closes_at`` divides trades between periods; ``cutoff`` is the earliest
    time its variation is struck. ``final`` marks the expiry session, priced
    from the ``FINAL`` settlement price.
    """

    session: date
    closes_at: datetime
    cutoff: datetime
    payment_date: date | None = None
    final: bool = False

    def __post_init__(self):
        if type(self.session) is not date:
            raise FuturesValidationError("session is a date")
        _aware(self.closes_at, "closes_at")
        _aware(self.cutoff, "cutoff")
        if self.cutoff < self.closes_at:
            raise FuturesValidationError("Variation is struck after the period closes")

    @property
    def price_kind(self) -> SettlementPriceKind:
        return SettlementPriceKind.FINAL if self.final else SettlementPriceKind.DAILY


@dataclass(frozen=True, slots=True, kw_only=True)
class ChainPeriod:
    period_id: str
    session: ChainSession
    status: PeriodStatus
    opening_holding: int
    fills: tuple[PeriodFill, ...]
    closing_holding: int
    prior_price: Decimal | None
    prior_version: SettlementPrice | None  # None for the first period (initial price)
    settlement: SettlementPrice | None
    struck_at: datetime | None
    payment_date: date | None = None  # when it is actually paid (later than scheduled if struck late)
    segments: tuple[VariationMarginResult, ...] = ()
    corrections: tuple[SettlementCorrection, ...] = ()
    blocked_by: str | None = None
    diagnostics: tuple[str, ...] = ()

    @property
    def struck_late(self) -> bool:
        return self.struck_at is not None and self.struck_at > self.session.cutoff

    @property
    def variation(self) -> Decimal | None:
        """The day's variation (intraday calls plus end-of-day remainder); None unless settled."""
        if self.status is not PeriodStatus.SETTLED:
            return None
        return sum((s.total_signed_variation for s in self.segments), Decimal(0))

    @property
    def intraday_payments(self) -> tuple[VariationMarginResult, ...]:
        return self.segments[:-1]

    @property
    def end_of_day_payment(self) -> Decimal | None:
        return self.segments[-1].total_signed_variation if self.segments else None

    @property
    def current_price(self) -> Decimal | None:
        """The settlement price after any corrections known to the chain."""
        if self.settlement is None:
            return None
        return self.corrections[-1].revised.price if self.corrections else self.settlement.price

    @property
    def cashflows(self) -> tuple[CashFlow, ...]:
        return tuple(s.cashflow for s in self.segments) + tuple(cf for c in self.corrections for cf in c.cashflows)


@dataclass(frozen=True, slots=True, kw_only=True)
class PositionCatchUp:
    """Variation for a position change recorded after its period was struck.

    ``contracts`` is the signed change (negative for a bust of a purchase).
    It is valued from ``price`` (the trade price, or the initial price for a
    change before the chain starts) to the price of ``through_period_id`` as
    known at ``recorded_at``.
    """

    catch_up_id: str
    event_id: str
    reason: str  # "late booking" or "reversal"
    occurred_in: str | None  # the period the change belongs to (None: before the chain starts)
    contracts: int
    price: Decimal
    recorded_at: datetime
    through_period_id: str
    through_price: SettlementPrice
    payment_date: date | None
    payment: VariationMarginResult

    @property
    def amount(self) -> Decimal:
        return self.payment.total_signed_variation


@dataclass(frozen=True, slots=True, kw_only=True)
class ChainGap:
    """Information about an unresolved stretch of the chain. Not a payment.

    ``variation_across_gap`` is the exact value of the holding and fills from
    the last settled price to the latest price already received inside the
    gap; None when no price inside the gap is known yet.
    """

    unresolved_period_id: str
    provisional_period_ids: tuple[str, ...]
    from_price: Decimal | None
    to_period_id: str | None
    to_price: Decimal | None
    variation_across_gap: Decimal | None
    is_payment: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementChain:
    chain_id: str
    instrument: FuturesInstrument
    account_id: str
    known_at: datetime
    initial_holding: int  # as currently known
    initial_price: Decimal | None
    periods: tuple[ChainPeriod, ...]
    catch_ups: tuple[PositionCatchUp, ...] = ()
    gaps: tuple[ChainGap, ...] = ()
    known_fills: tuple[tuple[str, PeriodFill], ...] = ()  # (period id, fill) as currently known

    @property
    def corrections(self) -> tuple[SettlementCorrection, ...]:
        return tuple(sorted((c for p in self.periods for c in p.corrections), key=lambda c: c.revised.received_at))

    @property
    def cashflows(self) -> tuple[CashFlow, ...]:
        flows = [s.cashflow for p in self.periods for s in p.segments]
        return (tuple(flows) + tuple(cf for c in self.corrections for cf in c.cashflows)
                + tuple(c.payment.cashflow for c in self.catch_ups))

    @property
    def total_paid(self) -> Decimal:
        return sum((cf.signed_amount for cf in self.cashflows), Decimal(0))

    @property
    def resolved(self) -> bool:
        return all(p.status is PeriodStatus.SETTLED for p in self.periods)

    def period(self, period_id: str) -> ChainPeriod:
        for period in self.periods:
            if period.period_id == period_id:
                return period
        raise FuturesValidationError(f"No period {period_id}")

    def last_settled(self) -> ChainPeriod | None:
        settled = [p for p in self.periods if p.status is PeriodStatus.SETTLED]
        return settled[-1] if settled else None

    def expected_total(self) -> Decimal | None:
        """Value of every holding and fill, as currently known, from entry to the latest settled price."""
        last = self.last_settled()
        if last is None:
            return None
        settled = {p.period_id for p in self.periods if p.status is PeriodStatus.SETTLED}
        return variation_amount(self.instrument, opening=self.initial_holding, prior_price=self.initial_price,
                                settlement_price=last.current_price,
                                fills=[f for pid, f in self.known_fills if pid in settled])

    def reconcile(self) -> Decimal | None:
        """Total paid minus the expected total: zero when the chain is internally consistent."""
        expected = self.expected_total()
        return None if expected is None else self.total_paid - expected

    def validate(self, prices: SettlementPriceBook) -> tuple[str, ...]:
        """Problems with continuity of holdings and prior prices (empty when sound)."""
        problems = []
        for earlier, later in pairwise(self.periods):
            if later.status is PeriodStatus.SETTLED and earlier.status is PeriodStatus.SETTLED:
                known = prices.latest(self.instrument.instrument_id, earlier.session.session,
                                      earlier.session.price_kind, known_at=later.struck_at)
                if known is None or later.prior_price != known.price:
                    problems.append(f"{later.period_id} prior price {later.prior_price} is not the settlement price "
                                    f"of {earlier.period_id} known when it was struck")
        reconciliation = self.reconcile()
        if reconciliation:
            problems.append(f"paid amounts differ from the value of the positions by {reconciliation}")
        return tuple(problems)


def _period_view(ledger, account_id, instrument, start, end, known_at):
    """Opening holding at ``start`` and fills in (``start``, ``end``], as known at ``known_at``."""
    steps = ledger.replay(account_id, instrument.instrument_id, as_of=end, known_at=known_at)
    opening, fills = 0, []
    for step in steps:
        change = step.long_change - step.short_change
        if start is not None and step.event.occurred_at <= start:
            opening = step.net_after
        elif change:
            fills.append(PeriodFill(fill_id=step.event.event_id, contracts=change, price=step.event.price,
                                    at=step.event.occurred_at))
    return opening, tuple(fills)


def _next_payment_date(sessions: Sequence[ChainSession], moment: datetime) -> date:
    """The first scheduled payment date of a session struck at or after ``moment``; else ``moment``'s date."""
    for session in sessions:
        if session.cutoff >= moment and session.payment_date is not None and session.payment_date >= moment.date():
            return session.payment_date
    return moment.date()


def build_chain(*, chain_id: str, instrument: FuturesInstrument, account_id, holder: PartyReference,
                clearing_house: PartyReference, sessions: Sequence[ChainSession], prices: SettlementPriceBook,
                ledger: PositionLedger, known_at: datetime, start: datetime | None = None,
                initial_price=None, intraday_calls: Iterable[IntradayCall] = (),
                payment_date_for: Callable[[datetime], date] | None = None) -> SettlementChain:
    """The chain for one account in one contract, as known at ``known_at``.

    ``start`` is the close before the first session (the holding then is the
    opening holding, priced at ``initial_price``); without it, every trade up
    to the first close is a fill of the first period. ``payment_date_for``
    overrides when late periods, corrections and catch-ups are paid (default:
    the next scheduled payment date in ``sessions``).
    """
    _aware(known_at, "known_at")
    sessions = tuple(sessions)
    if not sessions:
        raise FuturesValidationError("A chain has at least one session")
    for earlier, later in pairwise(sessions):
        if later.closes_at <= earlier.closes_at or later.session <= earlier.session:
            raise FuturesValidationError("Sessions are in order, one per clearing period")
    if any(s.final for s in sessions[:-1]):
        raise FuturesValidationError("Only the last session can be the expiry session")
    initial_price = exact_decimal(initial_price, "initial_price") if initial_price is not None else None
    calls = [c for c in intraday_calls if (c.received_at or c.called_at) <= known_at]
    iid = instrument.instrument_id
    pay_on = payment_date_for or (lambda moment: _next_payment_date(sessions, moment))

    periods: list[ChainPeriod] = []
    boundaries: list[datetime | None] = []
    boundary, previous = start, None
    for session in sessions:
        period_id = f"{chain_id}-{session.session.isoformat()}"
        boundaries.append(boundary)
        period_start = boundary
        boundary = session.closes_at
        versions = prices.versions(iid, session.session, session.price_kind, known_at=known_at)
        blocked = previous is not None and previous.status is not PeriodStatus.SETTLED
        if blocked or not versions:
            opening, fills = _period_view(ledger, account_id, instrument, period_start, session.closes_at, known_at)
            common = {"period_id": period_id, "session": session, "opening_holding": opening, "fills": fills,
                      "closing_holding": opening + sum(f.contracts for f in fills), "prior_price": None,
                      "prior_version": None, "settlement": None, "struck_at": None}
            if blocked:
                blocker = previous.blocked_by or previous.period_id
                previous = ChainPeriod(status=PeriodStatus.PROVISIONAL, blocked_by=blocker,
                                       diagnostics=(f"waiting for {blocker}",), **common)
            else:
                missing = "final settlement price" if session.final else "settlement price"
                previous = ChainPeriod(status=PeriodStatus.UNRESOLVED,
                                       diagnostics=(f"{missing} for {session.session} not received",), **common)
            periods.append(previous)
            continue
        struck_at = max(session.cutoff, versions[0].received_at, previous.struck_at if previous else session.cutoff)
        opening, fills = _period_view(ledger, account_id, instrument, period_start, session.closes_at, struck_at)
        settlement = prices.latest(iid, session.session, session.price_kind, known_at=struck_at)
        if previous is None:
            prior_version, prior_price = None, initial_price
            if opening and prior_price is None:
                raise FuturesValidationError("initial_price is required when the chain opens with a holding")
        else:
            prior_version = prices.latest(iid, previous.session.session, previous.session.price_kind,
                                          known_at=struck_at)
            prior_price = prior_version.price
        payment_date = session.payment_date
        if struck_at > session.cutoff:
            payment_date = pay_on(struck_at) if payment_date is None else max(payment_date, pay_on(struck_at))
        diagnostics = []
        if struck_at > session.cutoff:
            diagnostics.append(f"struck late at {struck_at.isoformat()}; paid on {payment_date}")
        segments = []
        for segment in split_period(opening=opening, prior_price=prior_price, settlement_price=settlement.price,
                                    fills=fills, calls=[c for c in calls if c.session == session.session]):
            result = strike_variation(
                cashflow_id=f"{period_id}-{segment.label}", instrument=instrument, holder=holder,
                clearing_house=clearing_house, session=session.session,
                payment_date=(segment.call.payment_date if segment.call else None) or payment_date,
                opening=segment.opening, prior_price=segment.prior_price, settlement_price=segment.end_price,
                fills=segment.fills,
                attributes={"chain_id": chain_id, "period_id": period_id, "segment": segment.label,
                            "price_version": str(settlement.version),
                            "price_published_at": settlement.published_at.isoformat(),
                            "price_received_at": settlement.received_at.isoformat(),
                            "struck_at": struck_at.isoformat()})
            difference = supplied_difference(segment, result.total_signed_variation)
            if difference:
                diagnostics.append(f"intraday call {segment.label}: clearing house figure differs by {difference}")
            segments.append(result)
        previous = ChainPeriod(period_id=period_id, session=session, status=PeriodStatus.SETTLED,
                               opening_holding=opening, fills=fills,
                               closing_holding=opening + sum(f.contracts for f in fills), prior_price=prior_price,
                               prior_version=prior_version, settlement=settlement, struck_at=struck_at,
                               payment_date=payment_date, segments=tuple(segments), diagnostics=tuple(diagnostics))
        periods.append(previous)

    settled = [(i, p) for i, p in enumerate(periods) if p.status is PeriodStatus.SETTLED]

    def holding_at_close(index, moment):
        steps = ledger.replay(account_id, iid, as_of=periods[index].session.closes_at, known_at=moment)
        return steps[-1].net_after if steps else 0

    # Corrections: versions received after each period was struck, at the holding known on receipt.
    for index, period in settled:
        following = periods[index + 1] if index + 1 < len(periods) else None
        current, corrections = period.settlement, []
        for number, revised in enumerate(prices.revisions_after(iid, period.session.session, period.struck_at,
                                                                known_at=known_at, kind=period.session.price_kind),
                                         start=1):
            closing = holding_at_close(index, revised.received_at)
            following_struck = following is not None and following.status is PeriodStatus.SETTLED \
                and following.struck_at < revised.received_at
            corrections.append(strike_correction(
                correction_id=f"{period.period_id}-R{number}", instrument=instrument, holder=holder,
                clearing_house=clearing_house, corrected_period_id=period.period_id, replaced=current,
                revised=revised, closing_holding=closing, payment_date=pay_on(revised.received_at),
                following_period_id=following.period_id if following_struck else None,
                following_opening=closing if following_struck else 0,
                carried_price_changed=not (following is not None and following.status is PeriodStatus.SETTLED
                                           and following.struck_at <= revised.received_at)))
            current = revised
        if corrections:
            periods[index] = replace(period, corrections=tuple(corrections))

    # Catch-ups: position changes recorded after their period was struck.
    def period_of(moment):
        for i, session in enumerate(sessions):
            if (boundaries[i] is None or moment > boundaries[i]) and moment <= session.closes_at:
                return i
        return None

    catch_ups = []
    history = ledger.history(account_id, iid, known_at=known_at)
    by_id = {e.event_id: e for e in history}
    for event in sorted(history, key=lambda e: (e.recorded_at, e.event_id)):
        target = by_id.get(event.reverses) if event.kind is PositionEventKind.REVERSAL else event
        if target is None or not target.contracts:
            continue
        before_start = start is not None and target.occurred_at <= start
        index = None if before_start else period_of(target.occurred_at)
        if index is None and not before_start:
            continue
        first = 0 if before_start else index
        if periods[first].status is not PeriodStatus.SETTLED or event.recorded_at <= periods[first].struck_at:
            continue
        through = max((i for i, p in settled if p.struck_at < event.recorded_at), default=None)
        if through is None:
            continue
        through_period = periods[through]
        through_price = prices.latest(iid, through_period.session.session, through_period.session.price_kind,
                                      known_at=event.recorded_at)
        sign = -1 if event.kind is PositionEventKind.REVERSAL else 1
        contracts = sign * target.contracts
        price = initial_price if before_start else target.price
        catch_up_id = f"{chain_id}-CU-{event.event_id}"
        payment_date = pay_on(event.recorded_at)
        payment = strike_variation(
            cashflow_id=catch_up_id, instrument=instrument, holder=holder, clearing_house=clearing_house,
            session=through_period.session.session, payment_date=payment_date, opening=0, prior_price=None,
            settlement_price=through_price.price, fills=[PeriodFill(fill_id=target.event_id, contracts=contracts,
                                                                    price=price)],
            attributes={"chain_id": chain_id, "catch_up_for": event.event_id,
                        "recorded_at": event.recorded_at.isoformat(), "through_period_id": through_period.period_id,
                        "through_price_version": str(through_price.version)})
        catch_ups.append(PositionCatchUp(
            catch_up_id=catch_up_id, event_id=event.event_id,
            reason="reversal" if sign < 0 else "late booking",
            occurred_in=None if before_start else periods[index].period_id, contracts=contracts, price=price,
            recorded_at=event.recorded_at, through_period_id=through_period.period_id, through_price=through_price,
            payment_date=payment_date, payment=payment))

    # Gaps: what the known prices say about an unresolved stretch, for information only.
    gaps = []
    for index, period in enumerate(periods):
        if period.status is not PeriodStatus.UNRESOLVED:
            continue
        stretch = [period, *(p for p in periods[index + 1:] if p.blocked_by == period.period_id)]
        from_price = periods[index - 1].current_price if index else initial_price
        priced = [(p, prices.latest(iid, p.session.session, p.session.price_kind, known_at=known_at))
                  for p in stretch]
        priced = [(p, v) for p, v in priced if v is not None]
        to_period, to_price, value = None, None, None
        if priced and (from_price is not None or not period.opening_holding):
            to_period, version = priced[-1]
            to_price = version.price
            fills = [f for p in stretch[:stretch.index(to_period) + 1] for f in p.fills]
            value = variation_amount(instrument, opening=period.opening_holding, prior_price=from_price,
                                     settlement_price=to_price, fills=fills)
        gaps.append(ChainGap(unresolved_period_id=period.period_id,
                             provisional_period_ids=tuple(p.period_id for p in stretch[1:]), from_price=from_price,
                             to_period_id=to_period.period_id if to_period else None, to_price=to_price,
                             variation_across_gap=value))

    initial_holding = _period_view(ledger, account_id, instrument, start, sessions[0].closes_at, known_at)[0]
    known_fills = []
    for i, session in enumerate(sessions):
        _, fills = _period_view(ledger, account_id, instrument, boundaries[i], session.closes_at, known_at)
        known_fills.extend((periods[i].period_id, f) for f in fills)
    return SettlementChain(chain_id=chain_id, instrument=instrument, account_id=str(account_id), known_at=known_at,
                           initial_holding=initial_holding, initial_price=initial_price, periods=tuple(periods),
                           catch_ups=tuple(catch_ups), gaps=tuple(gaps), known_fills=tuple(known_fills))

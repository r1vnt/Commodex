"""Versioned swap amendments (section 13.1): volume and price changes for future periods.

Every lifecycle change creates a new :class:`SwapVersion` that lists the
periods it affects. The rules:

* Paid and determined periods are never regenerated. They are listed as
  protected on the version, and the new terms must leave them unchanged.
* A period that is partly fixed or partly elapsed needs a stated
  :class:`PartlyFixedRule`: it completes on the old terms, or it is split at a
  stated date. Without one the amendment is refused.
* :meth:`SwapVersionHistory.in_force` gives the version known at a cutoff, so
  resolving at an earlier cutoff uses the terms in force at that time.
* Each period is governed by the latest version that changed it, so terms a
  later version applies to other periods never reach back into it.

Amendments take the period statuses at the amendment date, from
:func:`..settlement.determination.determine_periods` or
:meth:`SwapVersionHistory.determine`.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import ROUND_HALF_EVEN, Decimal
from fractions import Fraction
from itertools import pairwise
from types import MappingProxyType

from ..base import SwapInstrument, SwapLeg, SwapLegPeriod, SwapTrade
from ..enums import (
    AmendmentKind,
    LegKind,
    PartlyFixedTreatment,
    PeriodChange,
    PeriodFixingState,
    PeriodPaymentState,
    QuantityKind,
    SwapPeriodState,
)
from ..exceptions import InvalidSwapAmendmentError
from ..identifiers import LegId, PeriodId
from ..legs.fixed import (
    FixedPriceSchedule,
    FixedScheduleKind,
    PeriodPrice,
    base_fixed_price,
)
from ..settlement.determination import PeriodStatus, determine_periods
from ..types import ScheduledVolume

__all__ = [
    "AffectedPeriod",
    "PartlyFixedRule",
    "PeriodKey",
    "SwapVersion",
    "SwapVersionHistory",
    "amend_price",
    "amend_volume",
    "is_protected",
]

_SETTLED_STATES = frozenset({SwapPeriodState.PAYABLE, SwapPeriodState.PARTLY_PAID, SwapPeriodState.PAID,
                             SwapPeriodState.CORRECTED})


def is_protected(status: PeriodStatus) -> bool:
    """True for a period that is paid, corrected, or determined from final fixings.

    A fixed leg's period reads as determined, even payable, from its first
    day, because its price is known in advance. That does not lock it: it is
    protected once paid, and an amendment treats it by its dates (over before
    the effective date: kept; running across it: the partly fixed rule).
    """
    if status.payment_state in (PeriodPaymentState.PAID, PeriodPaymentState.PARTIALLY_PAID):
        return True
    if status.state is SwapPeriodState.CORRECTED:
        return True
    if status.fixing_state is PeriodFixingState.NOT_REQUIRED:
        return False
    return status.state in (SwapPeriodState.DETERMINED, *_SETTLED_STATES)


@dataclass(frozen=True, slots=True, order=True)
class PeriodKey:
    leg_id: LegId
    period_id: PeriodId

    def __post_init__(self) -> None:
        object.__setattr__(self, "leg_id", LegId(str(self.leg_id)))
        object.__setattr__(self, "period_id", PeriodId(str(self.period_id)))

    def __str__(self) -> str:
        return f"{self.leg_id}/{self.period_id}"


@dataclass(frozen=True, slots=True, kw_only=True)
class PartlyFixedRule:
    """The stated treatment of a partly fixed period.

    A split weights old and new terms by fixing days (or by calendar days for
    a leg without fixings) before and from ``split_date``. If that weighting
    is not an exact decimal, ``places`` must say how to round it.
    """

    treatment: PartlyFixedTreatment
    split_date: date | None = None
    places: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "treatment", PartlyFixedTreatment(self.treatment))
        if (self.treatment is PartlyFixedTreatment.SPLIT) != (self.split_date is not None):
            raise InvalidSwapAmendmentError("A split states its split_date, and only a split does")
        if self.places is not None and (isinstance(self.places, bool) or self.places < 0):
            raise InvalidSwapAmendmentError("places is a non-negative int")

    @classmethod
    def complete_on_old_terms(cls) -> PartlyFixedRule:
        return cls(treatment=PartlyFixedTreatment.COMPLETE_ON_OLD_TERMS)

    @classmethod
    def split_at(cls, split_date: date, *, places: int | None = None) -> PartlyFixedRule:
        return cls(treatment=PartlyFixedTreatment.SPLIT, split_date=split_date, places=places)


@dataclass(frozen=True, slots=True, kw_only=True)
class AffectedPeriod:
    """One period a version changed, with its terms before and after, as text for the audit trail."""

    leg_id: LegId
    period_id: PeriodId
    change: PeriodChange
    before: str | None = None
    after: str | None = None
    split_date: date | None = None
    days_before_split: int | None = None
    days_total: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "leg_id", LegId(str(self.leg_id)))
        object.__setattr__(self, "period_id", PeriodId(str(self.period_id)))
        object.__setattr__(self, "change", PeriodChange(self.change))

    @property
    def key(self) -> PeriodKey:
        return PeriodKey(self.leg_id, self.period_id)


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapVersion:
    """One version of a swap's terms: what changed, when it took effect and when it was recorded."""

    version: int
    instrument: SwapInstrument
    kind: AmendmentKind
    effective_date: date
    recorded_at: datetime
    amendment_id: str
    affected: tuple[AffectedPeriod, ...] = ()
    protected: tuple[PeriodKey, ...] = ()
    trade: SwapTrade | None = None
    replaces: tuple[str, ...] = ()  # e.g. the original swaps a compression replaced
    replaced_by: tuple[str, ...] = ()  # e.g. cleared swaps or a futures holding
    details: Mapping[str, str] = field(default_factory=dict)
    description: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", AmendmentKind(self.kind))
        if self.recorded_at.tzinfo is None:
            raise InvalidSwapAmendmentError("recorded_at must be timezone-aware")
        if int(self.instrument.version) != self.version:
            raise InvalidSwapAmendmentError(
                f"Version {self.version} holds instrument version {self.instrument.version}")
        if not str(self.amendment_id).strip():
            raise InvalidSwapAmendmentError("A version states its amendment_id")
        keys = [a.key for a in self.affected]
        if len(set(keys)) != len(keys):
            raise InvalidSwapAmendmentError(f"Version {self.version} lists a period twice")
        overlap = set(keys) & set(self.protected)
        if overlap:
            raise InvalidSwapAmendmentError(
                f"Version {self.version} changes protected periods: {', '.join(map(str, sorted(overlap)))}")
        object.__setattr__(self, "affected", tuple(self.affected))
        object.__setattr__(self, "protected", tuple(sorted(self.protected)))
        object.__setattr__(self, "replaces", tuple(map(str, self.replaces)))
        object.__setattr__(self, "replaced_by", tuple(map(str, self.replaced_by)))
        object.__setattr__(self, "details", MappingProxyType({str(k): str(v) for k, v in self.details.items()}))

    def affects(self, key: PeriodKey) -> AffectedPeriod | None:
        return next((a for a in self.affected if a.key == key), None)

    @property
    def terminates(self) -> bool:
        """True when this version ends the contract (its remaining periods move elsewhere or end)."""
        return self.kind in (AmendmentKind.FULL_TERMINATION, AmendmentKind.CLEARING, AmendmentKind.COMPRESSION,
                             AmendmentKind.CONVERSION_TO_FUTURES)


@dataclass(frozen=True, slots=True)
class SwapVersionHistory:
    """Every version of one swap, in order. Versions are only ever appended."""

    versions: tuple[SwapVersion, ...]

    def __post_init__(self) -> None:
        versions = tuple(self.versions)
        if not versions:
            raise InvalidSwapAmendmentError("A version history holds at least the original version")
        for prev, nxt in pairwise(versions):
            if nxt.version != prev.version + 1:
                raise InvalidSwapAmendmentError(f"Version {nxt.version} does not follow version {prev.version}")
            if nxt.recorded_at < prev.recorded_at:
                raise InvalidSwapAmendmentError(f"Version {nxt.version} is recorded before version {prev.version}")
            if nxt.instrument.instrument_id != prev.instrument.instrument_id:
                raise InvalidSwapAmendmentError("Every version belongs to the same swap; a replacement is a new swap")
            if prev.terminates:
                raise InvalidSwapAmendmentError(f"Version {prev.version} ended the swap; it takes no later versions")
        object.__setattr__(self, "versions", versions)

    @classmethod
    def start(cls, instrument: SwapInstrument, *, recorded_at: datetime, trade: SwapTrade | None = None,
              amendment_id: str = "original") -> SwapVersionHistory:
        return cls((SwapVersion(version=int(instrument.version), instrument=instrument, kind=AmendmentKind.ORIGINAL,
                                effective_date=instrument.trade_date, recorded_at=recorded_at,
                                amendment_id=amendment_id, trade=trade),))

    @property
    def latest(self) -> SwapVersion:
        return self.versions[-1]

    @property
    def instrument(self) -> SwapInstrument:
        return self.latest.instrument

    @property
    def trade(self) -> SwapTrade | None:
        return next((v.trade for v in reversed(self.versions) if v.trade is not None), None)

    def in_force(self, cutoff: datetime | None = None) -> SwapVersion:
        """The latest version recorded by ``cutoff`` (the latest of all without one)."""
        if cutoff is None:
            return self.latest
        if cutoff.tzinfo is None:
            raise InvalidSwapAmendmentError("cutoff must be timezone-aware")
        known = [v for v in self.versions if v.recorded_at <= cutoff]
        if not known:
            raise InvalidSwapAmendmentError(f"No version of {self.instrument.instrument_id} was recorded by {cutoff}")
        return known[-1]

    def up_to(self, cutoff: datetime | None) -> SwapVersionHistory:
        last = self.in_force(cutoff).version
        return SwapVersionHistory(tuple(v for v in self.versions if v.version <= last))

    def append(self, version: SwapVersion) -> SwapVersionHistory:
        """Add ``version`` after checking it leaves every period it protects unchanged."""
        _check_unchanged(self.latest.instrument, version.instrument, version.protected)
        _check_unchanged(self.latest.instrument, version.instrument,
                         [a.key for a in version.affected if a.change is PeriodChange.KEPT_ON_OLD_TERMS])
        return SwapVersionHistory((*self.versions, version))

    def next_version(self) -> int:
        return self.latest.version + 1

    def governing(self, key: PeriodKey, cutoff: datetime | None = None) -> tuple[SwapVersion, AffectedPeriod | None]:
        """The version whose terms apply to ``key``: the latest in force that changed it, else the first."""
        last = self.in_force(cutoff).version
        for v in reversed(self.versions):
            if v.version > last:
                continue
            change = v.affects(key)
            if change is not None and change.change is not PeriodChange.KEPT_ON_OLD_TERMS:
                return v, change
        return self.versions[0], None

    def determine(self, inputs=None, *, as_of: date, cutoff: datetime | None = None, payments: Iterable = (),
                  corrections: Iterable = (), calendar=None, transform=None) -> tuple[PeriodStatus, ...]:
        """Every period's status under the terms that govern it, as known at ``cutoff``.

        A period cancelled by a version in force reads as cancelled unless it
        was already paid. A split period combines its old and new terms.
        ``transform`` maps each version's terms before its periods are built,
        e.g. to apply an accepted extension or cancellation.
        """
        def terms_of(version):
            return transform(version.instrument) if transform is not None else version.instrument

        current = self.in_force(cutoff)
        payments, corrections = tuple(payments), tuple(corrections)
        current_terms = terms_of(current)
        keys = [PeriodKey(leg.leg_id, p.period_id) for leg in current_terms.legs
                for p in current_terms.periods(leg.leg_id, calendar=calendar)]
        # Periods the transform adds (an extension) exist in no recorded version: the terms in force govern them.
        native = set(keys) if transform is None else {
            PeriodKey(leg.leg_id, p.period_id) for leg in current.instrument.legs
            for p in current.instrument.periods(leg.leg_id, calendar=calendar)}
        by_version: dict[int, dict[PeriodKey, PeriodStatus]] = {}

        def statuses_of(version: SwapVersion) -> dict[PeriodKey, PeriodStatus]:
            if version.version not in by_version:
                inst = terms_of(version)
                own = {(str(leg.leg_id), str(p.period_id)) for leg in inst.legs
                       for p in inst.periods(leg.leg_id, calendar=calendar)}
                result = determine_periods(
                    inst, inputs, as_of=as_of, calendar=calendar,
                    payments=[p for p in payments if (str(p.leg_id), str(p.period_id)) in own],
                    corrections=[c for c in corrections if (str(c.leg_id), str(c.period_id)) in own])
                by_version[version.version] = {PeriodKey(s.leg_id, s.period_id): s for s in result}
            return by_version[version.version]

        out = []
        for key in keys:
            if key not in native:
                out.append(statuses_of(current)[key])
                continue
            version, change = self.governing(key, cutoff)
            if change is not None and change.change is PeriodChange.SPLIT and version.kind is \
                    AmendmentKind.BENCHMARK_TRANSITION:
                from .benchmark_transition import split_period_status

                previous = self.up_to_version(version.version - 1)
                old_version, _ = previous.governing(key)
                status = split_period_status(old_version.instrument, version.instrument, key, change, inputs,
                                             as_of=as_of, calendar=calendar,
                                             payments=[p for p in payments if PeriodKey(p.leg_id, p.period_id) == key],
                                             corrections=[c for c in corrections
                                                          if PeriodKey(c.leg_id, c.period_id) == key],
                                             places=int(version.details["split_places"])
                                             if "split_places" in version.details else None)
            else:
                status = statuses_of(version)[key]
            if self.cancelled(key, cutoff) and status.payment_state is not PeriodPaymentState.PAID:
                status = replace(status, payment_state=PeriodPaymentState.CANCELLED)
            out.append(status)
        return tuple(out)

    def up_to_version(self, version: int) -> SwapVersionHistory:
        return SwapVersionHistory(tuple(v for v in self.versions if v.version <= version))

    def cancelled(self, key: PeriodKey, cutoff: datetime | None = None) -> bool:
        last = self.in_force(cutoff).version
        return any(v.version <= last and (a := v.affects(key)) is not None and a.change is PeriodChange.CANCELLED
                   for v in self.versions)


# ------------------------------------------------------------------------------------ helpers


def _check_unchanged(old: SwapInstrument, new: SwapInstrument, keys: Iterable[PeriodKey]) -> None:
    """Refuse a new version that would regenerate a protected or kept period differently."""
    for key in keys:
        try:
            before, after = _period(old, key), _period(new, key)
        except InvalidSwapAmendmentError:
            raise InvalidSwapAmendmentError(f"The new terms drop protected period {key}") from None
        dates = ("accrual_start", "accrual_end", "payment_date", "determination_date")
        changed = [d for d in dates if getattr(before, d) != getattr(after, d)]
        if before.quantity != after.quantity:
            changed.append("quantity")
        old_leg, new_leg = old.leg(key.leg_id), new.leg(key.leg_id)
        if old_leg.kind is LegKind.FIXED and \
                base_fixed_price(old_leg.price_rule, before.accrual_start) != \
                base_fixed_price(new_leg.price_rule, after.accrual_start):
            changed.append("fixed price")
        if changed:
            raise InvalidSwapAmendmentError(
                f"Period {key} is settled or completes on its old terms, but the new terms change its "
                f"{', '.join(changed)}")


def _period(instrument: SwapInstrument, key: PeriodKey) -> SwapLegPeriod:
    for p in instrument.periods(key.leg_id):
        if p.period_id == key.period_id:
            return p
    raise InvalidSwapAmendmentError(f"Swap {instrument.instrument_id} has no period {key}")


def _status_map(instrument: SwapInstrument, statuses: Iterable[PeriodStatus],
                legs: Sequence[SwapLeg]) -> dict[PeriodKey, PeriodStatus]:
    found = {PeriodKey(s.leg_id, s.period_id): s for s in statuses}
    missing = [PeriodKey(leg.leg_id, p.period_id) for leg in legs for p in instrument.periods(leg.leg_id)
               if PeriodKey(leg.leg_id, p.period_id) not in found]
    if missing:
        raise InvalidSwapAmendmentError(
            "Statuses are needed for every period the amendment could touch; missing "
            + ", ".join(map(str, missing[:5])) + (" ..." if len(missing) > 5 else ""))
    return found


@dataclass(frozen=True, slots=True)
class _Plan:
    """How one leg's periods fall under an amendment effective on one date."""

    kept: tuple[SwapLegPeriod, ...]  # protected, or over before the effective date
    protected: tuple[SwapLegPeriod, ...]
    amended: tuple[SwapLegPeriod, ...]
    old_terms: tuple[SwapLegPeriod, ...]  # partly fixed, completing on the old terms
    split: tuple[tuple[SwapLegPeriod, int, int], ...]  # period, days before the split, total days


def _plan(instrument: SwapInstrument, leg: SwapLeg, statuses: Mapping[PeriodKey, PeriodStatus],
          effective_date: date, rule: PartlyFixedRule | None) -> _Plan:
    kept, protected, amended, old_terms, split, partly = [], [], [], [], [], []
    for p in instrument.periods(leg.leg_id):
        status = statuses[PeriodKey(leg.leg_id, p.period_id)]
        if is_protected(status) or p.accrual_end < effective_date:
            protected.append(p)
            kept.append(p)
        elif p.accrual_start >= effective_date and status.fixing_state in (PeriodFixingState.NOT_STARTED,
                                                                             PeriodFixingState.NOT_REQUIRED):
            amended.append(p)
        else:
            partly.append(p)
    if partly and rule is None:
        raise InvalidSwapAmendmentError(
            f"Periods {', '.join(str(p.period_id) for p in partly)} of leg {leg.leg_id} are partly fixed or "
            "partly elapsed; state whether they complete on the old terms or split at a date")
    for p in partly:
        if rule.treatment is PartlyFixedTreatment.COMPLETE_ON_OLD_TERMS:
            old_terms.append(p)
        else:
            split.append((p, *_split_days(p, rule.split_date)))
    return _Plan(tuple(kept), tuple(protected), tuple(amended), tuple(old_terms), tuple(split))


def _split_days(period: SwapLegPeriod, split_date: date) -> tuple[int, int]:
    if not period.accrual_start < split_date <= period.accrual_end:
        raise InvalidSwapAmendmentError(
            f"The split date {split_date} is not inside period {period.period_id} "
            f"({period.accrual_start} to {period.accrual_end})")
    if period.fixing_dates:
        before = sum(d < split_date for d in period.fixing_dates)
        return before, len(period.fixing_dates)
    return (split_date - period.accrual_start).days, period.days


def _blend(old: Decimal, new: Decimal, before: int, total: int, places: int | None, what: str) -> Decimal:
    """``(old x before + new x (total - before)) / total``, exact or rounded as stated."""
    exact = (Fraction(old) * before + Fraction(new) * (total - before)) / total
    value = Decimal(exact.numerator) / Decimal(exact.denominator)
    if Fraction(value) == exact:
        return value
    if places is None:
        raise InvalidSwapAmendmentError(
            f"The split {what} {exact} is not an exact decimal; state places to round it")
    return value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_EVEN)


def _protected_keys(plans: Mapping[LegId, _Plan]) -> tuple[PeriodKey, ...]:
    return tuple(PeriodKey(leg_id, p.period_id) for leg_id, plan in plans.items() for p in plan.protected)


def _with_legs(instrument: SwapInstrument, legs: Mapping[LegId, SwapLeg], version: int, **changes) -> SwapInstrument:
    return replace(instrument, legs=tuple(legs.get(leg.leg_id, leg) for leg in instrument.legs), version=version,
                   **changes)


def price_schedule(leg: SwapLeg, periods: Iterable[SwapLegPeriod],
                   prices: Mapping[PeriodId, Decimal]) -> FixedPriceSchedule:
    """A per-period schedule: the stated price where given, the current price elsewhere."""
    return FixedPriceSchedule(kind=FixedScheduleKind.PER_PERIOD, period_prices=tuple(
        PeriodPrice(period_start=p.accrual_start,
                    price=prices.get(p.period_id, base_fixed_price(leg.price_rule, p.accrual_start)))
        for p in periods))


def volume_schedule(leg: SwapLeg, periods: Iterable[SwapLegPeriod], volumes: Mapping[PeriodId, Decimal]):
    """A per-period quantity rule: the stated volume where given, the period's current volume elsewhere."""
    rule = leg.quantity_rule
    if rule.kind is QuantityKind.PRODUCTION_LINKED:
        raise InvalidSwapAmendmentError(
            f"Leg {leg.leg_id} takes its volume from production; amend its share, not a quantity")
    entries = []
    for p in periods:
        if p.period_id in volumes:
            entries.append(ScheduledVolume(period_start=p.accrual_start, quantity=volumes[p.period_id]))
        elif p.quantity is None:
            raise InvalidSwapAmendmentError(f"Period {p.period_id} of leg {leg.leg_id} has no resolved quantity")
        else:
            entries.append(ScheduledVolume(period_start=p.accrual_start, quantity=p.quantity))
    kind = QuantityKind.NOTIONAL if rule.kind is QuantityKind.NOTIONAL else QuantityKind.SCHEDULED
    return replace(rule, kind=kind, quantity=None, schedule=tuple(entries), rate=None, rate_basis=None,
                   eligible_hours=None)


def _text(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")


# ----------------------------------------------------------------------------------- amendments


def amend_price(history: SwapVersionHistory, statuses: Iterable[PeriodStatus], *, leg_id: LegId | str,
                new_price, effective_date: date, recorded_at: datetime, amendment_id: str,
                partly_fixed: PartlyFixedRule | None = None, description: str | None = None) -> SwapVersionHistory:
    """A new fixed price for the fixed leg's periods from ``effective_date``.

    The stored rule becomes a per-period schedule, so earlier periods keep
    their old price in the new version. ``new_price`` is the base price,
    before the leg's multiplier and differential.
    """
    instrument = history.instrument
    leg = instrument.leg(leg_id)
    if leg.kind is not LegKind.FIXED:
        raise InvalidSwapAmendmentError(f"Leg {leg.leg_id} is not a fixed leg; a price amendment sets a fixed price")
    new_price = Decimal(str(new_price))
    status_map = _status_map(instrument, statuses, [leg])
    plan = _plan(instrument, leg, status_map, effective_date, partly_fixed)
    if not plan.amended and not plan.split:
        raise InvalidSwapAmendmentError(f"No period of leg {leg.leg_id} is open to amendment from {effective_date}")
    prices = {p.period_id: new_price for p in plan.amended}
    affected = [AffectedPeriod(leg_id=leg.leg_id, period_id=p.period_id, change=PeriodChange.AMENDED,
                               before=_text(base_fixed_price(leg.price_rule, p.accrual_start)),
                               after=_text(new_price)) for p in plan.amended]
    for p, before, total in plan.split:
        old = base_fixed_price(leg.price_rule, p.accrual_start)
        prices[p.period_id] = _blend(old, new_price, before, total, partly_fixed.places, "price")
        affected.append(AffectedPeriod(leg_id=leg.leg_id, period_id=p.period_id, change=PeriodChange.SPLIT,
                                       before=_text(old), after=_text(prices[p.period_id]),
                                       split_date=partly_fixed.split_date, days_before_split=before,
                                       days_total=total))
    affected += [AffectedPeriod(leg_id=leg.leg_id, period_id=p.period_id, change=PeriodChange.KEPT_ON_OLD_TERMS)
                 for p in plan.old_terms]
    new_leg = replace(leg, price_rule=replace(leg.price_rule, fixed_price=None,
                                              fixed_schedule=price_schedule(leg, instrument.periods(leg.leg_id),
                                                                            prices)))
    version = history.next_version()
    return history.append(SwapVersion(
        version=version, instrument=_with_legs(instrument, {leg.leg_id: new_leg}, version), kind=AmendmentKind.PRICE,
        effective_date=effective_date, recorded_at=recorded_at, amendment_id=amendment_id,
        affected=tuple(affected), protected=_protected_keys({leg.leg_id: plan}), trade=history.trade,
        details={"leg_id": leg.leg_id, "new_price": _text(new_price)}, description=description))


def amend_volume(history: SwapVersionHistory, statuses: Iterable[PeriodStatus], *, effective_date: date,
                 recorded_at: datetime, amendment_id: str, quantity=None,
                 quantities: Mapping[date, Decimal] | None = None, leg_ids: Sequence[LegId | str] | None = None,
                 partly_fixed: PartlyFixedRule | None = None, kind: AmendmentKind = AmendmentKind.VOLUME,
                 description: str | None = None, details: Mapping[str, str] | None = None,
                 scale=None) -> SwapVersionHistory:
    """New volumes for future periods of ``leg_ids`` (every leg by default).

    Give one new ``quantity`` for every amended period, ``quantities`` by
    period start, or ``scale``, a factor applied to each period's current
    volume (a partial termination of 25% is a scale of 0.75). The leg's
    rule becomes a per-period schedule that keeps settled volumes.
    """
    if sum(x is not None for x in (quantity, quantities, scale)) != 1:
        raise InvalidSwapAmendmentError("State exactly one of quantity, quantities or scale")
    instrument = history.instrument
    legs = [instrument.leg(i) for i in leg_ids] if leg_ids is not None else list(instrument.legs)
    status_map = _status_map(instrument, statuses, legs)
    plans, new_legs, affected = {}, {}, []
    for leg in legs:
        plan = _plan(instrument, leg, status_map, effective_date, partly_fixed)
        plans[leg.leg_id] = plan

        def target(p: SwapLegPeriod, leg=leg) -> Decimal:
            if scale is not None:
                if p.quantity is None:
                    raise InvalidSwapAmendmentError(f"Period {p.period_id} of leg {leg.leg_id} has no quantity to scale")
                return p.quantity * Decimal(str(scale))
            if quantities is not None:
                if p.accrual_start not in quantities:
                    raise InvalidSwapAmendmentError(
                        f"No new quantity for period {p.period_id} of leg {leg.leg_id} ({p.accrual_start})")
                return Decimal(str(quantities[p.accrual_start]))
            return Decimal(str(quantity))

        volumes = {p.period_id: target(p) for p in plan.amended}
        affected += [AffectedPeriod(leg_id=leg.leg_id, period_id=p.period_id, change=PeriodChange.AMENDED,
                                    before=_text(p.quantity), after=_text(volumes[p.period_id]))
                     for p in plan.amended]
        for p, before, total in plan.split:
            if p.quantity is None:
                raise InvalidSwapAmendmentError(f"Period {p.period_id} of leg {leg.leg_id} has no quantity to split")
            volumes[p.period_id] = _blend(p.quantity, target(p), before, total, partly_fixed.places, "quantity")
            affected.append(AffectedPeriod(leg_id=leg.leg_id, period_id=p.period_id, change=PeriodChange.SPLIT,
                                           before=_text(p.quantity), after=_text(volumes[p.period_id]),
                                           split_date=partly_fixed.split_date, days_before_split=before,
                                           days_total=total))
        affected += [AffectedPeriod(leg_id=leg.leg_id, period_id=p.period_id, change=PeriodChange.KEPT_ON_OLD_TERMS)
                     for p in plan.old_terms]
        if volumes:
            new_legs[leg.leg_id] = replace(leg, quantity_rule=volume_schedule(leg, instrument.periods(leg.leg_id),
                                                                              volumes))
    if not new_legs:
        raise InvalidSwapAmendmentError(f"No period is open to a volume amendment from {effective_date}")
    version = history.next_version()
    return history.append(SwapVersion(
        version=version, instrument=_with_legs(instrument, new_legs, version), kind=kind,
        effective_date=effective_date, recorded_at=recorded_at, amendment_id=amendment_id, affected=tuple(affected),
        protected=_protected_keys(plans), trade=history.trade, details=details or {}, description=description))

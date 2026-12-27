"""Volume amendments that keep the original terms.

An amendment changes the volume from one period onwards: a new quantity, a
new rate, or a new share of production (written out as a share per period,
so a hedge cut from 60% to 40% part-way through needs no second leg). The original rule is never edited.
:class:`QuantityHistory` holds it with every amendment, and
:meth:`QuantityHistory.rule_as_of` rebuilds the rule in force on a date as
an explicit per-period schedule: periods before an amendment keep their
original volume, periods from its start take the new one.

Periods that are already settled cannot be changed by a volume amendment;
the caller says which with ``locked_through`` (the last locked period
start), and an amendment reaching back into them is refused. Corrections of
settled periods go through settlement corrections instead.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..enums import QuantityKind
from ..exceptions import InvalidSwapQuantityError
from ..types import LegQuantityRule, LegSchedule, ScheduledVolume, _decimal

__all__ = ["QuantityAmendment", "QuantityHistory"]


@dataclass(frozen=True, slots=True, kw_only=True)
class QuantityAmendment:
    """From the period starting ``effective_from``, the volume becomes ``quantity``, ``rate`` or ``share``.

    ``agreed_on`` is when the parties agreed it, so a rule can be rebuilt as
    it stood on any earlier date.
    """

    amendment_id: str
    effective_from: date
    agreed_on: date
    quantity: object = None
    rate: object = None
    share: object = None
    reason: str | None = None

    def __post_init__(self):
        if not self.amendment_id:
            raise InvalidSwapQuantityError("An amendment has an id")
        for name in ("effective_from", "agreed_on"):
            if type(getattr(self, name)) is not date:
                raise InvalidSwapQuantityError(f"{name} must be a date")
        given = [n for n in ("quantity", "rate", "share") if getattr(self, n) is not None]
        if len(given) != 1:
            raise InvalidSwapQuantityError("An amendment changes exactly one of quantity, rate or share")
        name = given[0]
        value = _decimal(getattr(self, name), name, InvalidSwapQuantityError)
        if value < 0 or (name == "share" and not 0 < value <= 1):
            raise InvalidSwapQuantityError(f"The amended {name} is out of range")
        object.__setattr__(self, name, value)

    @property
    def field(self) -> str:
        return next(n for n in ("quantity", "rate", "share") if getattr(self, n) is not None)


@dataclass(frozen=True, slots=True, kw_only=True)
class QuantityHistory:
    """A leg's original quantity rule and every amendment to it, in the order agreed."""

    original: LegQuantityRule
    amendments: tuple[QuantityAmendment, ...] = ()
    locked_through: date | None = None  # the last period start already settled

    def __post_init__(self):
        if not isinstance(self.original, LegQuantityRule):
            raise InvalidSwapQuantityError("original is a LegQuantityRule")
        amendments = tuple(sorted(self.amendments, key=lambda a: (a.agreed_on, a.effective_from, a.amendment_id)))
        if not all(isinstance(a, QuantityAmendment) for a in amendments):
            raise InvalidSwapQuantityError("amendments holds QuantityAmendment records")
        if len({a.amendment_id for a in amendments}) != len(amendments):
            raise InvalidSwapQuantityError("Two amendments share one id")
        kind = self.original.kind
        for amendment in amendments:
            allowed = {"share"} if kind is QuantityKind.PRODUCTION_LINKED else (
                {"rate"} if kind is QuantityKind.RATE_BASED or self._rated() else {"quantity"})
            if amendment.field not in allowed:
                raise InvalidSwapQuantityError(
                    f"Amendment {amendment.amendment_id} changes {amendment.field}; a {kind.value} volume "
                    f"is amended by {', '.join(sorted(allowed))}")
            if self.locked_through is not None and amendment.effective_from <= self.locked_through:
                raise InvalidSwapQuantityError(
                    f"Amendment {amendment.amendment_id} reaches back to {amendment.effective_from}, which is "
                    "already settled; correct settled periods through settlement corrections")
        object.__setattr__(self, "amendments", amendments)

    def _rated(self) -> bool:
        return any(v.rate is not None for v in self.original.schedule)

    def amend(self, amendment: QuantityAmendment) -> QuantityHistory:
        """A new history with one more amendment; this one is unchanged."""
        return QuantityHistory(original=self.original, amendments=(*self.amendments, amendment),
                               locked_through=self.locked_through)

    def in_force(self, on: date | None = None) -> tuple[QuantityAmendment, ...]:
        """The amendments agreed on or before ``on`` (all of them when None)."""
        return tuple(a for a in self.amendments if on is None or a.agreed_on <= on)

    def rule_as_of(self, schedule: LegSchedule, effective: date, termination: date, *,
                   on: date | None = None) -> LegQuantityRule:
        """The rule in force on ``on``, written out per period for the leg's ``schedule``."""
        amendments = self.in_force(on)
        if not amendments:
            return self.original
        original = self.original
        periods = schedule.periods(effective, termination)
        starts = {p.calculation_start for p in periods}
        for amendment in amendments:
            if amendment.effective_from not in starts:
                raise InvalidSwapQuantityError(
                    f"Amendment {amendment.amendment_id} takes effect on {amendment.effective_from}, "
                    "which is not a period start")
        if original.kind is QuantityKind.PRODUCTION_LINKED:
            shares = []
            for period in periods:
                start = period.calculation_start
                reaching = [a for a in amendments if a.effective_from <= start]
                shares.append(ScheduledVolume(period_start=start, share=reaching[-1].share if reaching
                                              else original.share_for(start)))
            return LegQuantityRule(kind=original.kind, unit=original.unit, production_key=original.production_key,
                                   schedule=tuple(shares))
        rated = original.kind is QuantityKind.RATE_BASED or self._rated()
        volumes = []
        for period in periods:
            start = period.calculation_start
            reaching = [a for a in amendments if a.effective_from <= start]
            if reaching:
                value = getattr(reaching[-1], "rate" if rated else "quantity")
            elif original.kind is QuantityKind.RATE_BASED:
                value = original.rate
            elif original.schedule:
                entry = next(v for v in original.schedule if v.period_start == start)
                value = entry.rate if rated else entry.quantity
            else:
                value = original.quantity
            volumes.append(ScheduledVolume(period_start=start, rate=value) if rated
                           else ScheduledVolume(period_start=start, quantity=value))
        kind = QuantityKind.NOTIONAL if original.monetary else QuantityKind.SCHEDULED
        return LegQuantityRule(kind=kind, unit=original.unit, schedule=tuple(volumes),
                               rate_basis=original.rate_basis if rated else None,
                               eligible_hours=original.eligible_hours if rated else None)

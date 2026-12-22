"""Quantity amendments: an append-only ledger of contracted, nominated and delivered quantities.

The ledger never overwrites. The original contracted quantity of each period
stays fixed; increases, reductions, partial terminations, carry-forwards,
bring-forwards, reallocations and replacements change the *contracted*
quantity through dated amendments; revised nominations change only the
*nominated* quantity; deliveries, shortfalls and final measured adjustments
change only the *delivered* side. Any view can be taken as of a past time,
and the full history stays available.

Periods are keyed by label (``2027-01``, a cargo id, a location) in
contractual order, which decides what "forward" and "back" mean.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from .fixed import QuantityAmount

__all__ = [
    "PeriodPosition",
    "QuantityAmendment",
    "QuantityAmendmentKind",
    "QuantityLedger",
]


class QuantityAmendmentKind(str, Enum):
    INCREASE = "increase"
    REDUCTION = "reduction"
    PARTIAL_TERMINATION = "partial_termination"
    REVISED_NOMINATION = "revised_nomination"
    CARRY_FORWARD = "carry_forward"
    BRING_FORWARD = "bring_forward"
    SHORTFALL = "shortfall"
    REPLACEMENT = "replacement"
    REALLOCATION = "reallocation"
    DELIVERY = "delivery"
    FINAL_MEASUREMENT = "final_measurement"


_MOVES = {QuantityAmendmentKind.CARRY_FORWARD, QuantityAmendmentKind.BRING_FORWARD,
          QuantityAmendmentKind.REALLOCATION, QuantityAmendmentKind.REPLACEMENT}

_REDUCING = {QuantityAmendmentKind.REDUCTION, QuantityAmendmentKind.PARTIAL_TERMINATION,
             QuantityAmendmentKind.CARRY_FORWARD, QuantityAmendmentKind.BRING_FORWARD,
             QuantityAmendmentKind.REALLOCATION}


@dataclass(frozen=True, slots=True)
class QuantityAmendment:
    """One dated ledger entry.

    ``quantity`` is always non-negative; ``kind`` gives the direction. For a
    move, ``period`` is the source and ``to_period`` the destination. For a
    replacement, ``period`` is the period whose shortfall is being replaced
    and ``to_period`` where the replacement is delivered. For a revised
    nomination or final measurement, ``quantity`` is the new figure itself.
    """

    amendment_id: str
    kind: QuantityAmendmentKind
    period: str
    quantity: QuantityAmount
    effective_at: datetime
    to_period: str | None = None
    reason: str = ""

    def __post_init__(self):
        object.__setattr__(self, "amendment_id", _text(self.amendment_id, "amendment_id"))
        object.__setattr__(self, "kind", QuantityAmendmentKind(self.kind))
        object.__setattr__(self, "period", _text(self.period, "period"))
        if not isinstance(self.quantity, QuantityAmount) or self.quantity.magnitude < 0:
            raise ForwardValidationError("An amendment quantity must be a non-negative QuantityAmount")
        if not isinstance(self.effective_at, datetime) or self.effective_at.tzinfo is None:
            raise ForwardValidationError("effective_at must be a timezone-aware datetime")
        if (self.kind in _MOVES) != (self.to_period is not None):
            raise ForwardValidationError(f"A {self.kind.value} amendment {'needs' if self.kind in _MOVES else 'takes no'} to_period")
        if self.to_period is not None and self.to_period == self.period and self.kind is not QuantityAmendmentKind.REPLACEMENT:
            raise ForwardValidationError("A move needs two different periods")


@dataclass(frozen=True, slots=True)
class PeriodPosition:
    period: str
    original: QuantityAmount
    contracted: QuantityAmount
    nominated: QuantityAmount | None
    delivered: QuantityAmount
    final_measured: QuantityAmount | None
    shortfall: QuantityAmount
    replaced: QuantityAmount

    @property
    def undelivered(self) -> QuantityAmount:
        """Contracted quantity not yet delivered (never negative)."""
        gap = self.contracted - self.settled
        return gap if gap.magnitude > 0 else QuantityAmount.zero(gap.unit)

    @property
    def settled(self) -> QuantityAmount:
        """The final measured quantity if there is one, otherwise recorded deliveries."""
        return self.final_measured if self.final_measured is not None else self.delivered

    @property
    def outstanding_shortfall(self) -> QuantityAmount:
        return self.shortfall - self.replaced


class QuantityLedger:
    """Immutable: :meth:`record` returns a new ledger with the entry appended."""

    __slots__ = ("_allow_bring_forward", "_entries", "_original", "_periods", "ledger_id", "unit")

    def __init__(self, ledger_id: str, original: QuantityAmount | Mapping[str, QuantityAmount], *,
                 allow_bring_forward: bool = False, entries: tuple[QuantityAmendment, ...] = ()):
        self.ledger_id = _text(ledger_id, "ledger_id")
        if isinstance(original, QuantityAmount):
            original = {"total": original}
        original = dict(original)
        if not original:
            raise ForwardValidationError("A ledger needs at least one period")
        units = {q.unit for q in original.values() if isinstance(q, QuantityAmount)}
        if len(units) != 1 or not all(isinstance(q, QuantityAmount) and q.magnitude >= 0 for q in original.values()):
            raise ForwardValidationError("Original quantities must be non-negative amounts in one unit")
        self.unit = units.pop()
        self._original = original
        self._periods = tuple(original)
        self._allow_bring_forward = bool(allow_bring_forward)
        self._entries = ()
        for entry in entries:
            self._check(entry)
            self._entries = (*self._entries, entry)

    @property
    def periods(self) -> tuple[str, ...]:
        return self._periods

    @property
    def entries(self) -> tuple[QuantityAmendment, ...]:
        """Every entry ever recorded, in recording order."""
        return self._entries

    def history(self, period: str | None = None) -> tuple[QuantityAmendment, ...]:
        if period is None:
            return self._entries
        return tuple(e for e in self._entries if period in (e.period, e.to_period))

    def original(self, period: str | None = None) -> QuantityAmount:
        if period is None:
            return self._sum(self._original.values())
        return self._original[self._period(period)]

    def record(self, entry: QuantityAmendment) -> QuantityLedger:
        """A new ledger with ``entry`` appended after validation."""
        return QuantityLedger(self.ledger_id, self._original, allow_bring_forward=self._allow_bring_forward,
                              entries=(*self._entries, entry))

    def position(self, period: str, *, as_of: datetime | None = None) -> PeriodPosition:
        return self._positions(as_of)[self._period(period)]

    def positions(self, *, as_of: datetime | None = None) -> dict[str, PeriodPosition]:
        return self._positions(as_of)

    def contracted(self, period: str | None = None, *, as_of: datetime | None = None) -> QuantityAmount:
        positions = self._positions(as_of)
        if period is None:
            return self._sum(p.contracted for p in positions.values())
        return positions[self._period(period)].contracted

    def delivered(self, period: str | None = None, *, as_of: datetime | None = None) -> QuantityAmount:
        positions = self._positions(as_of)
        if period is None:
            return self._sum(p.settled for p in positions.values())
        return positions[self._period(period)].settled

    # -- internals -------------------------------------------------------

    def _sum(self, amounts) -> QuantityAmount:
        total = QuantityAmount.zero(self.unit)
        for amount in amounts:
            total = total + amount
        return total

    def _period(self, period: str) -> str:
        if period not in self._original:
            raise ForwardValidationError(f"Unknown period {period!r} in ledger {self.ledger_id}")
        return period

    def _positions(self, as_of, entries=None) -> dict[str, PeriodPosition]:
        zero = QuantityAmount.zero(self.unit)
        state = {p: {"contracted": q, "nominated": None, "delivered": zero, "final": None,
                     "shortfall": zero, "replaced": zero} for p, q in self._original.items()}
        for e in self._entries if entries is None else entries:
            if as_of is not None and e.effective_at > as_of:
                continue
            kind, q, src = e.kind, e.quantity, state[e.period]
            if kind is QuantityAmendmentKind.INCREASE:
                src["contracted"] += q
            elif kind in (QuantityAmendmentKind.REDUCTION, QuantityAmendmentKind.PARTIAL_TERMINATION):
                src["contracted"] -= q
            elif kind in (QuantityAmendmentKind.CARRY_FORWARD, QuantityAmendmentKind.BRING_FORWARD,
                          QuantityAmendmentKind.REALLOCATION):
                src["contracted"] -= q
                state[e.to_period]["contracted"] += q
            elif kind is QuantityAmendmentKind.REPLACEMENT:
                src["replaced"] += q
                if e.to_period != e.period:
                    state[e.to_period]["contracted"] += q
                else:
                    src["contracted"] += q
            elif kind is QuantityAmendmentKind.REVISED_NOMINATION:
                src["nominated"] = q
            elif kind is QuantityAmendmentKind.SHORTFALL:
                src["shortfall"] += q
            elif kind is QuantityAmendmentKind.DELIVERY:
                src["delivered"] += q
            elif kind is QuantityAmendmentKind.FINAL_MEASUREMENT:
                src["final"] = q
        return {p: PeriodPosition(p, self._original[p], s["contracted"], s["nominated"], s["delivered"],
                                  s["final"], s["shortfall"], s["replaced"]) for p, s in state.items()}

    def _check(self, entry: QuantityAmendment) -> None:
        if not isinstance(entry, QuantityAmendment):
            raise ForwardValidationError("Expected a QuantityAmendment")
        if any(e.amendment_id == entry.amendment_id for e in self._entries):
            raise ForwardValidationError(f"Amendment id {entry.amendment_id} is already recorded")
        if entry.quantity.unit != self.unit:
            raise ForwardValidationError(f"Amendment {entry.amendment_id} is in {entry.quantity.unit}, ledger in {self.unit}")
        self._period(entry.period)
        if entry.to_period is not None:
            self._period(entry.to_period)
        kind = entry.kind
        src_index, dst_index = self._periods.index(entry.period), None
        if entry.to_period is not None:
            dst_index = self._periods.index(entry.to_period)
        if kind is QuantityAmendmentKind.CARRY_FORWARD and dst_index <= src_index:
            raise ForwardValidationError("Quantity can only be carried forward to a later period")
        if kind is QuantityAmendmentKind.BRING_FORWARD:
            if not self._allow_bring_forward:
                raise ForwardValidationError("This contract does not permit bringing quantity forward")
            if dst_index >= src_index:
                raise ForwardValidationError("Quantity can only be brought forward from a later period")
        before = self._positions(None)[entry.period]
        if kind in _REDUCING and entry.quantity.exact > before.undelivered.exact:
            raise ForwardValidationError(
                f"{kind.value} of {entry.quantity.magnitude} {self.unit} exceeds the undelivered "
                f"{before.undelivered.magnitude} {self.unit} in {entry.period}")
        if kind is QuantityAmendmentKind.REPLACEMENT and entry.quantity.exact > before.outstanding_shortfall.exact:
            raise ForwardValidationError(
                f"Replacement exceeds the outstanding shortfall of {before.outstanding_shortfall.magnitude} "
                f"{self.unit} in {entry.period}")
        if kind is QuantityAmendmentKind.SHORTFALL and entry.quantity.exact > (before.contracted - before.shortfall).exact:
            raise ForwardValidationError("A shortfall cannot exceed the contracted quantity")

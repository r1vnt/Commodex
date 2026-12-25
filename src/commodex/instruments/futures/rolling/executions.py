"""Roll executions: the closing and opening trades of one roll instruction.

Every trade in a :class:`RollExecution` is linked to the schedule step that
caused it: its metadata carries the roll id, schedule id, revision and
step, and the ledger event booked for it names them too. The state of each
instruction is worked out from its fills, never stored:

* ``planned``: nothing filled yet;
* ``blocked``: the target contract cannot be rolled into, and nothing filled;
* ``partial``: some contracts closed or opened;
* ``complete``: both legs filled in full;
* ``missed``: the execution window (or hard deadline) passed before completion.

:func:`step_fill` reports a step's progress as Calendar's
:class:`~commodex.core.calendar.rolling.types.RollFill`, so Calendar's own
roll-state functions track actual execution.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType

from ....core.calendar.rolling.types import RollFill
from ...base.types import InstrumentMetadata
from ..base import FuturesTrade
from ..enums import AccountType
from ..exceptions import FuturesValidationError, InvalidFuturesQuantityError
from ..positions.ledger import PositionLedger
from .position_rolls import RollInstruction

__all__ = ["RollExecution", "RollLeg", "RollState", "book_roll", "link_trade", "roll_link", "step_fill"]


class RollState(StrEnum):
    PLANNED = "planned"
    BLOCKED = "blocked"
    PARTIAL = "partial"
    COMPLETE = "complete"
    MISSED = "missed"


class RollLeg(StrEnum):
    CLOSE = "close"
    OPEN = "open"


def link_trade(trade: FuturesTrade, instruction: RollInstruction, leg: RollLeg | str) -> FuturesTrade:
    """``trade`` with its link to the roll step recorded in its metadata."""
    leg = RollLeg(leg)
    link = {"roll_id": instruction.roll_id, "roll_schedule_id": instruction.schedule_id,
            "roll_schedule_revision": instruction.schedule_revision, "roll_step_id": instruction.step_id,
            "roll_leg": leg.value}
    meta = trade.metadata or InstrumentMetadata()
    existing = dict(meta.attributes)
    clash = {k: existing[k] for k in link if k in existing and existing[k] != link[k]}
    if clash:
        raise FuturesValidationError(f"Trade {trade.trade_id} is already linked to another roll: {clash}")
    return replace(trade, metadata=replace(meta, attributes=MappingProxyType({**existing, **link})))


def roll_link(trade: FuturesTrade) -> dict | None:
    """The roll link of ``trade``, if it was booked as part of a roll."""
    attributes = trade.metadata.attributes if trade.metadata is not None else {}
    if "roll_id" not in attributes:
        return None
    return {k: attributes[k] for k in ("roll_id", "roll_schedule_id", "roll_schedule_revision", "roll_step_id",
                                       "roll_leg")}


@dataclass(frozen=True, slots=True, kw_only=True)
class RollExecution:
    instruction: RollInstruction
    closing: tuple[FuturesTrade, ...] = ()
    opening: tuple[FuturesTrade, ...] = ()
    notes: tuple[str, ...] = field(default=())

    def __post_init__(self):
        ins = self.instruction
        checks = ((RollLeg.CLOSE, self.closing, ins.from_instrument, ins.close_side, ins.close_contracts),
                  (RollLeg.OPEN, self.opening, ins.to_instrument, ins.open_side, ins.open_contracts))
        linked, seen = {}, set()
        for leg, trades, instrument, side, planned in checks:
            out = []
            for trade in trades:
                if not isinstance(trade, FuturesTrade):
                    raise FuturesValidationError("Roll legs are FuturesTrade records")
                if trade.trade_id in seen:
                    raise FuturesValidationError(f"Trade {trade.trade_id} appears twice in roll {ins.roll_id}")
                seen.add(trade.trade_id)
                if trade.instrument.instrument_id != instrument.instrument_id:
                    raise FuturesValidationError(f"The {leg.value} leg trades {instrument.instrument_id}, not "
                                                 f"{trade.instrument.instrument_id}")
                if trade.account_id != ins.account_id:
                    raise FuturesValidationError(f"Trade {trade.trade_id} is for account {trade.account_id}, not "
                                                 f"{ins.account_id}")
                if trade.side.value != side:
                    raise FuturesValidationError(f"The {leg.value} leg of a {ins.holding_side} roll is a {side}; "
                                                 f"trade {trade.trade_id} is a {trade.side.value}")
                out.append(link_trade(trade, ins, leg))
            if sum(t.contracts for t in out) > planned:
                raise InvalidFuturesQuantityError(f"The {leg.value} leg of roll {ins.roll_id} fills more than the "
                                                  f"{planned} contracts planned")
            linked[leg] = tuple(sorted(out, key=lambda t: (t.executed_at, str(t.trade_id))))
        if ins.blocked and linked[RollLeg.OPEN]:
            raise FuturesValidationError(f"Roll {ins.roll_id} is blocked: "
                                         + "; ".join(b.detail for b in ins.blocks))
        object.__setattr__(self, "closing", linked[RollLeg.CLOSE])
        object.__setattr__(self, "opening", linked[RollLeg.OPEN])

    @property
    def closed(self) -> int:
        return sum(t.contracts for t in self.closing)

    @property
    def opened(self) -> int:
        return sum(t.contracts for t in self.opening)

    @property
    def fraction(self) -> Decimal:
        """Share of the instruction filled: the lesser of the two legs' fill ratios."""
        ins = self.instruction
        parts = [Decimal(done) / Decimal(planned) for done, planned in
                 ((self.closed, ins.close_contracts), (self.opened, ins.open_contracts)) if planned]
        return min(parts) if parts else Decimal(1)

    @property
    def legging(self) -> int:
        """Contracts closed without the matching new contracts opened yet (in closing-leg contracts).

        Positive: exposure has been reduced and not yet carried forward.
        Negative: more has been opened than the closes so far justify.
        """
        ins = self.instruction
        if not ins.open_contracts:
            return self.closed
        expected_closed = Decimal(self.opened) * ins.close_contracts / ins.open_contracts
        return int((self.closed - expected_closed).to_integral_value())

    def state(self, at: datetime) -> RollState:
        ins = self.instruction
        if self.closed == ins.close_contracts and self.opened == ins.open_contracts:
            return RollState.COMPLETE
        deadline = ins.missed_after
        if deadline is not None and at > deadline:
            return RollState.MISSED
        if self.closed or self.opened:
            return RollState.PARTIAL
        return RollState.BLOCKED if ins.blocked else RollState.PLANNED

    def last_fill_at(self) -> datetime | None:
        times = [t.executed_at for t in (*self.closing, *self.opening)]
        return max(times) if times else None

    def add(self, trade: FuturesTrade, leg: RollLeg | str) -> RollExecution:
        leg = RollLeg(leg)
        if leg is RollLeg.CLOSE:
            return replace(self, closing=(*self.closing, trade))
        return replace(self, opening=(*self.opening, trade))


def book_roll(ledger: PositionLedger, execution: RollExecution, *, recorded_at: datetime | None = None,
              already_booked: Iterable[str] = ()) -> PositionLedger:
    """Book the execution's trades not yet in ``ledger``, each event naming its roll step.

    In a gross account closing trades close and opening trades open; a net
    account offsets automatically.
    """
    ins = execution.instruction
    gross = ledger.account_type(ins.account_id) is AccountType.GROSS
    known = {e.event_id for e in ledger.events} | set(already_booked)
    for leg, trades in ((RollLeg.CLOSE, execution.closing), (RollLeg.OPEN, execution.opening)):
        for trade in trades:
            event_id = f"{ins.roll_id}:{trade.trade_id}"
            if event_id in known:
                continue
            effect = ("close" if leg is RollLeg.CLOSE else "open") if gross else None
            event = ledger._trade_event(trade, recorded_at=recorded_at, effect=effect, event_id=event_id)
            ledger = ledger.append(replace(event, note=f"roll {ins.roll_id} step {ins.step_id} ({leg.value} leg, "
                                                       f"schedule {ins.schedule_id} r{ins.schedule_revision})"))
    return ledger


def step_fill(executions: Iterable[RollExecution], *, step_id: str, recorded_at: datetime) -> RollFill | None:
    """The step's progress as a Calendar RollFill: the least-filled instruction sets the fraction.

    None while nothing in the step has filled.
    """
    executions = [e for e in executions if e.instruction.step_id == step_id]
    if not executions:
        raise FuturesValidationError(f"No executions for step {step_id}")
    if len({(e.instruction.schedule_id, e.instruction.account_id) for e in executions}) != 1:
        raise FuturesValidationError("A step fill covers one schedule and one account")
    times = [t for e in executions if (t := e.last_fill_at()) is not None]
    if not times:
        return None
    fraction = min(e.fraction for e in executions)
    ins = executions[0].instruction
    return RollFill(step_id=step_id, filled_fraction=fraction, filled_at=max(times), recorded_at=recorded_at,
                    fill_id=f"FILL:{ins.schedule_id}:{step_id}:{ins.account_id}")

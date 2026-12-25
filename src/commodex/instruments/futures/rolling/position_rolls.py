"""Turn a Calendar roll plan into closing and opening instructions.

Calendar's :class:`~commodex.core.calendar.rolling.types.RollSchedule` says,
step by step, how much exposure moves from one contract to another. This
module turns one step into :class:`RollInstruction` records for one account:
close so many contracts of the outgoing contract, open so many of the
incoming one. A roll is always a closing trade plus an opening trade, never
a price change on one contract.

The new leg is sized by contract count, physical quantity or monetary
exposure. Quantity and exposure sizing go through Calendar's
:func:`~commodex.core.calendar.rolling.exposure_mapping.map_roll_exposure`,
so lot rounding and residual exposure follow the same rules everywhere.

A roll into a contract that is suspended, not yet listed (or listed but not
yet trading), expired, or past its position deadline is blocked. The
position deadline is the first day a long can be put into delivery: first
position day, otherwise first notice day, for deliverable contracts; the
last trading day for cash-settled ones.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ....core.calendar.rolling.exposure_mapping import map_roll_exposure
from ....core.calendar.rolling.types import (
    ContractExposureSpec,
    ContractWeight,
    RollAllocationResult,
    RollSchedule,
)
from ...base.support.batch import exact_decimal_of, exact_factor
from ..base import FuturesInstrument
from ..classification import listing_status
from ..enums import ListingStatus
from ..exceptions import FuturesValidationError, InvalidFuturesQuantityError
from ..expiry.dates import contract_dates
from ..identifiers import AccountId
from ..types import exact_decimal

__all__ = [
    "RollBlock",
    "RollBlockReason",
    "RollInstruction",
    "RollPlan",
    "RollSizing",
    "plan_roll_step",
    "position_deadline",
    "roll_blocks",
]


class RollSizing(StrEnum):
    CONTRACTS = "contracts"  # same number of contracts
    QUANTITY = "quantity"  # same physical quantity
    EXPOSURE = "exposure"  # same monetary exposure at supplied reference prices


class RollBlockReason(StrEnum):
    SUSPENDED = "suspended"
    NOT_LISTED = "not_listed"  # projected only
    NOT_TRADING = "not_trading"  # listed, first trading day not reached
    EXPIRED = "expired"  # expired or delisted
    POSITION_DEADLINE = "position_deadline"


@dataclass(frozen=True, slots=True, kw_only=True)
class RollBlock:
    instrument_id: str
    reason: RollBlockReason
    detail: str


def _ts(value) -> datetime | None:
    """A Calendar UTCTimestamp (or a datetime) as a datetime."""
    if value is None:
        return None
    return getattr(value, "value", value)


def position_deadline(instrument: FuturesInstrument) -> date | None:
    """The first day a holder of ``instrument`` is exposed to delivery or final settlement."""
    dates = contract_dates(instrument)
    if instrument.settlement_terms.deliverable:
        return dates.first_position or dates.first_notice or dates.last_trade
    return dates.last_trade


def roll_blocks(instrument: FuturesInstrument, *, on: date) -> tuple[RollBlock, ...]:
    """Why a roll into ``instrument`` on ``on`` must not happen (empty if it may)."""
    iid = str(instrument.instrument_id)
    status = listing_status(instrument.lifecycle, on)
    blocks = []
    if status is ListingStatus.SUSPENDED:
        blocks.append(RollBlock(instrument_id=iid, reason=RollBlockReason.SUSPENDED,
                                detail=f"{iid} is suspended on {on}"))
    elif status is ListingStatus.PROJECTED:
        blocks.append(RollBlock(instrument_id=iid, reason=RollBlockReason.NOT_LISTED,
                                detail=f"{iid} is only projected on {on}; it has not been listed"))
    elif status is ListingStatus.LISTED:
        blocks.append(RollBlock(instrument_id=iid, reason=RollBlockReason.NOT_TRADING,
                                detail=f"{iid} is listed but does not trade until its first trading day"))
    elif status in (ListingStatus.EXPIRED, ListingStatus.DELISTED):
        blocks.append(RollBlock(instrument_id=iid, reason=RollBlockReason.EXPIRED,
                                detail=f"{iid} is {status.value} on {on}"))
    deadline = position_deadline(instrument)
    if deadline is not None and on >= deadline and status not in (ListingStatus.EXPIRED, ListingStatus.DELISTED):
        blocks.append(RollBlock(instrument_id=iid, reason=RollBlockReason.POSITION_DEADLINE,
                                detail=f"{iid} passed its position deadline on {deadline}"))
    return tuple(blocks)


@dataclass(frozen=True, slots=True, kw_only=True)
class RollInstruction:
    """Close ``close_contracts`` of the outgoing contract and open ``open_contracts`` of the incoming one."""

    roll_id: str
    schedule_id: str
    schedule_revision: int
    schedule_hash: str
    step_id: str
    step_index: int
    account_id: AccountId
    holding_side: str  # "long" or "short": the side being carried forward
    from_instrument: FuturesInstrument
    to_instrument: FuturesInstrument
    close_contracts: int
    open_contracts: int
    sizing: RollSizing
    planned_on: date
    window_end: datetime | None  # end of the step's execution window
    deadline: datetime | None  # the schedule's hard deadline
    transfer_weight: Decimal  # fraction of the base position this instruction moves
    allocation: RollAllocationResult | None = None  # from map_roll_exposure (quantity and exposure sizing)
    blocks: tuple[RollBlock, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "account_id", AccountId(self.account_id))
        object.__setattr__(self, "sizing", RollSizing(self.sizing))
        if self.holding_side not in ("long", "short"):
            raise FuturesValidationError("holding_side is 'long' or 'short'")
        for name in ("close_contracts", "open_contracts"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise InvalidFuturesQuantityError(f"{name} is a non-negative whole number")
        if self.from_instrument.instrument_id == self.to_instrument.instrument_id:
            raise FuturesValidationError("A roll moves between two different contracts")

    @property
    def blocked(self) -> bool:
        return bool(self.blocks)

    @property
    def close_side(self) -> str:
        return "sell" if self.holding_side == "long" else "buy"

    @property
    def open_side(self) -> str:
        return "buy" if self.holding_side == "long" else "sell"

    @property
    def missed_after(self) -> datetime | None:
        """When an unfinished instruction counts as missed: the window end, else the hard deadline."""
        return self.window_end or self.deadline

    @property
    def residual_exposure(self) -> Decimal | None:
        return self.allocation.residual_exposure if self.allocation is not None else None


@dataclass(frozen=True, slots=True, kw_only=True)
class RollPlan:
    schedule_id: str
    step_id: str
    account_id: AccountId
    instructions: tuple[RollInstruction, ...]

    @property
    def blocked(self) -> tuple[RollInstruction, ...]:
        return tuple(i for i in self.instructions if i.blocked)

    @property
    def executable(self) -> tuple[RollInstruction, ...]:
        return tuple(i for i in self.instructions if not i.blocked and (i.close_contracts or i.open_contracts))


def _whole(value: Decimal, what: str, rounding_policy: str) -> int:
    if value != value.to_integral_value():
        if rounding_policy == "exact":
            raise InvalidFuturesQuantityError(f"{what} is {value} contracts, not a whole number; choose a "
                                              "rounding policy")
        value = value.to_integral_value()
    return int(value)


def _open_count(instruction_close: int, source: FuturesInstrument, target: FuturesInstrument, sizing: RollSizing,
                *, reference_prices, rounding_policy: str, as_of: datetime):
    if sizing is RollSizing.CONTRACTS:
        return instruction_close, None
    src, tgt = source.economics, target.economics
    tid = str(target.instrument_id)
    if sizing is RollSizing.QUANTITY:
        factor = Decimal(1) if src.size_unit == tgt.size_unit else exact_decimal_of(exact_factor(
            src.size_unit, tgt.size_unit, error=InvalidFuturesQuantityError))
        total = src.quantity(instruction_close) * factor
        spec = ContractExposureSpec(contract_id=tid, exposure_per_contract=tgt.contract_size,
                                    exposure_basis="physical_quantity", unit=tgt.size_unit, known_at=as_of)
    else:
        if reference_prices is None:
            raise FuturesValidationError("Exposure sizing needs reference prices for both contracts")
        missing = [str(i.instrument_id) for i in (source, target) if str(i.instrument_id) not in reference_prices]
        if missing:
            raise FuturesValidationError(f"No reference price for {', '.join(missing)}")
        if src.currency != tgt.currency:
            raise FuturesValidationError("Exposure sizing across currencies needs an explicit conversion first")
        total = src.notional(exact_decimal(reference_prices[str(source.instrument_id)], "reference price"),
                             instruction_close)
        per = tgt.notional(exact_decimal(reference_prices[tid], "reference price"), 1)
        if per == 0:
            raise FuturesValidationError(f"{tid} has zero notional at its reference price; size by contracts")
        spec = ContractExposureSpec(contract_id=tid, exposure_per_contract=abs(per),
                                    exposure_basis="monetary_notional", unit="money", currency=tgt.currency,
                                    known_at=as_of)
        total = abs(total)
    (allocation,) = map_roll_exposure([ContractWeight(tid, Decimal(1))], total, [spec], as_of=as_of,
                                      rounding_policy=rounding_policy)
    return int(allocation.rounded_quantity), allocation


def plan_roll_step(schedule: RollSchedule, step_id: str, *, account_id, position_contracts: int,
                   instruments: Mapping[str, FuturesInstrument], as_of: datetime,
                   sizing: RollSizing | str = RollSizing.CONTRACTS, reference_prices: Mapping | None = None,
                   rounding_policy: str = "exact", roll_prefix: str = "ROLL") -> RollPlan:
    """Instructions for one account for step ``step_id`` of ``schedule``.

    ``position_contracts`` is the signed position the schedule's weights
    refer to (+10 for ten long contracts). ``instruments`` maps the
    schedule's contract ids to listed contracts. Each of the step's exposure
    transfers becomes one instruction; blocked ones are kept, with reasons,
    so nothing silently drops out of the plan.
    """
    sizing = RollSizing(sizing)
    if type(position_contracts) is not int or position_contracts == 0:
        raise InvalidFuturesQuantityError("position_contracts is a signed, non-zero whole number")
    step = next((s for s in schedule.steps if s.step_id == step_id), None)
    if step is None:
        raise FuturesValidationError(f"Schedule {schedule.schedule_id} has no step {step_id}")
    side = "long" if position_contracts > 0 else "short"
    span = step.eligible_execution_window.span() if step.eligible_execution_window.intervals else None
    window_end = _ts(getattr(span, "end", None)) if span is not None else None
    if isinstance(window_end, date) and not isinstance(window_end, datetime):
        window_end = None  # a date-only window has no exact end time; the hard deadline applies
    instructions = []
    for index, transfer in enumerate(step.incremental_transfers, start=1):
        if transfer.weight == 0:
            continue
        try:
            source = instruments[transfer.source_contract_id]
            target = instruments[transfer.target_contract_id]
        except KeyError as missing:
            raise FuturesValidationError(f"No listed contract given for {missing.args[0]}") from None
        close = _whole(Decimal(transfer.weight) * abs(position_contracts),
                       f"Step {step_id} transfer {index}", rounding_policy)
        opened, allocation = _open_count(close, source, target, sizing, reference_prices=reference_prices,
                                         rounding_policy=rounding_policy, as_of=as_of)
        instructions.append(RollInstruction(
            roll_id=f"{roll_prefix}:{schedule.schedule_id}:{step_id}:{account_id}:{index}",
            schedule_id=schedule.schedule_id, schedule_revision=schedule.revision,
            schedule_hash=schedule.content_hash, step_id=step_id, step_index=step.step_index,
            account_id=account_id, holding_side=side, from_instrument=source, to_instrument=target,
            close_contracts=close, open_contracts=opened, sizing=sizing, planned_on=step.trade_date,
            window_end=window_end, deadline=_ts(schedule.hard_deadline), transfer_weight=Decimal(transfer.weight),
            allocation=allocation, blocks=roll_blocks(target, on=step.trade_date)))
    return RollPlan(schedule_id=schedule.schedule_id, step_id=step_id, account_id=AccountId(account_id),
                    instructions=tuple(instructions))

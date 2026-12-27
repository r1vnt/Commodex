"""Swap contract state (section 1.3): one simple contract state, with progress tracked per period.

The contract moves created -> active -> terminated or completed. Early
termination is allowed from created as well as from active. Fixing,
determination and payment progress live on each period (see
:mod:`..settlement.determination`), so one period can be paid while the
next is still fixing.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from types import MappingProxyType

from ..enums import ContractState, PeriodPaymentState, SwapPeriodState
from ..exceptions import InvalidSwapLifecycleError
from ..identifiers import InstrumentId
from ..settlement.determination import PeriodStatus
from .amendments import SwapVersionHistory

__all__ = [
    "CONTRACT_TRANSITIONS",
    "SwapLifecycleState",
    "check_contract_transition",
    "contract_state",
    "lifecycle_state",
]

CONTRACT_TRANSITIONS: Mapping[ContractState, frozenset[ContractState]] = MappingProxyType({
    ContractState.CREATED: frozenset({ContractState.ACTIVE, ContractState.TERMINATED}),
    ContractState.ACTIVE: frozenset({ContractState.TERMINATED, ContractState.COMPLETED}),
    ContractState.TERMINATED: frozenset(),
    ContractState.COMPLETED: frozenset(),
})

_SETTLED = (PeriodPaymentState.PAID, PeriodPaymentState.CANCELLED)


def check_contract_transition(current: ContractState | str, target: ContractState | str) -> ContractState:
    """Return ``target`` if the contract may move there from ``current``; refuse otherwise."""
    current, target = ContractState(current), ContractState(target)
    if target not in CONTRACT_TRANSITIONS[current]:
        raise InvalidSwapLifecycleError(f"A swap cannot move from {current.value} to {target.value}")
    return target


def contract_state(instrument, statuses: Iterable[PeriodStatus], *, as_of: date,
                   terminated_on: date | None = None) -> ContractState:
    """The contract state at ``as_of``.

    Terminated once ``terminated_on`` has passed; created before the
    effective date; completed when the term is over and every period is paid
    or cancelled; active otherwise. A period still unpaid after the
    termination date keeps the contract active.
    """
    if terminated_on is not None and terminated_on <= as_of:
        return ContractState.TERMINATED
    if as_of < instrument.effective_date:
        return ContractState.CREATED
    statuses = tuple(statuses)
    if as_of >= instrument.termination_date and statuses and all(s.payment_state in _SETTLED for s in statuses):
        return ContractState.COMPLETED
    return ContractState.ACTIVE


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapLifecycleState:
    """The contract state and every period's state, at one cutoff."""

    instrument_id: InstrumentId
    version: int
    as_of: date
    cutoff: datetime | None
    contract: ContractState
    periods: tuple[PeriodStatus, ...]
    terminated_on: date | None = None
    replaced_by: tuple[str, ...] = ()
    counts: Mapping[SwapPeriodState, int] = field(default_factory=dict)

    def in_state(self, state: SwapPeriodState | str) -> tuple[PeriodStatus, ...]:
        state = SwapPeriodState(state)
        return tuple(p for p in self.periods if p.state is state)

    @property
    def outstanding(self) -> tuple[PeriodStatus, ...]:
        """Periods neither paid nor cancelled."""
        return tuple(p for p in self.periods if p.payment_state not in _SETTLED)


def lifecycle_state(history: SwapVersionHistory, inputs=None, *, as_of: date, cutoff: datetime | None = None,
                    payments: Iterable = (), corrections: Iterable = (), calendar=None) -> SwapLifecycleState:
    """The contract and period states under the versions known at ``cutoff``."""
    version = history.in_force(cutoff)
    statuses = history.determine(inputs, as_of=as_of, cutoff=cutoff, payments=payments, corrections=corrections,
                                 calendar=calendar)
    ended = next((v for v in history.up_to(cutoff).versions if v.terminates), None)
    terminated_on = ended.effective_date if ended is not None else None
    counts: dict[SwapPeriodState, int] = {}
    for s in statuses:
        counts[s.state] = counts.get(s.state, 0) + 1
    return SwapLifecycleState(
        instrument_id=version.instrument.instrument_id, version=version.version, as_of=as_of, cutoff=cutoff,
        contract=contract_state(version.instrument, statuses, as_of=as_of, terminated_on=terminated_on),
        periods=statuses, terminated_on=terminated_on, replaced_by=ended.replaced_by if ended else (),
        counts=MappingProxyType(counts))

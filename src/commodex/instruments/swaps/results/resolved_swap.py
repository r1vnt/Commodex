"""A swap resolved at an explicit cutoff."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

from ..enums import ContractState
from ..requirements import SwapRequirement
from .diagnostics import ComponentStatus, Diagnostic
from .period_result import SwapPeriodResult
from .settlement_result import NettingGroupResult

__all__ = ["ResolvedSwap"]


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedSwap:
    """Every leg period, netting group and output of one swap at ``as_of``, knowing what was known at ``known_at``.

    ``components`` gives each resolution step's own status, so a swap whose
    floating price is still fixing can show a resolved schedule and volume.
    ``exposures`` holds the contractual exposure records (unfixed quantity,
    currency, FX and credit) from ``perspective``'s side, when one was given.
    """

    instrument_id: str
    source_version: int
    as_of: datetime
    known_at: datetime
    contract_state: ContractState
    periods: tuple[SwapPeriodResult, ...]
    netting_groups: tuple[NettingGroupResult, ...]
    obligations: tuple = ()
    cashflows: tuple = ()
    exposures: tuple = ()
    lifecycle_events: tuple = ()
    unresolved_requirements: tuple[SwapRequirement, ...] = ()
    diagnostics: tuple[Diagnostic, ...] = ()
    components: Mapping[str, ComponentStatus] = field(default_factory=dict)
    perspective: str | None = None
    perspective_party: str | None = None  # the party id behind ``perspective`` when resolved from a trade
    collateral_records: tuple = ()  # checked collateral and reset records known at the cutoff, in date order
    collateral_call: object = None  # the agreed bilateral call on the latest exposure and balance, if any
    cleared_margin: tuple = ()  # cleared margin lines for the reported perspective
    policy: str = "defer"  # the missing-data policy the swap was resolved under

    def period(self, leg_id: str, period_id: str) -> SwapPeriodResult:
        for p in self.periods:
            if (p.leg_id, p.period_id) == (str(leg_id), str(period_id)):
                return p
        raise KeyError((leg_id, period_id))

    def leg_periods(self, leg_id: str) -> tuple[SwapPeriodResult, ...]:
        return tuple(p for p in self.periods if p.leg_id == str(leg_id))

    @property
    def payable_groups(self) -> tuple[NettingGroupResult, ...]:
        return tuple(g for g in self.netting_groups if g.output_obligations)

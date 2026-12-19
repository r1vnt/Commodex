"""Multi-asset barrier payoff monitoring independent underlying barrier rules (Section 11.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..enums import BoundaryTreatment
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency
from .base import BaseBarrierPayoff
from .trigger_state import (
    BarrierDirection,
    BarrierTriggerState,
    BarrierTriggerStatus,
)

__all__ = (
    "MultiAssetBarrierCombinator",
    "BarrierTriggerRule",
    "MultiAssetBarrierPayoff",
)


class MultiAssetBarrierCombinator(StrEnum):
    """Whether ANY single rule breach or ALL rules breached triggers the multi-asset barrier."""

    ANY = "any"
    ALL = "all"


@dataclass(frozen=True, slots=True, kw_only=True)
class BarrierTriggerRule:
    """Single underlying barrier monitoring rule inside a :class:`MultiAssetBarrierPayoff`."""

    rule_id: str
    path_key: str
    barrier_level: Decimal
    direction: BarrierDirection = BarrierDirection.UP
    boundary: BoundaryTreatment | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "rule_id", _text(self.rule_id, "rule_id"))
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        object.__setattr__(self, "barrier_level", _exact_decimal(self.barrier_level, "barrier_level"))
        d = self.direction if isinstance(self.direction, BarrierDirection) else BarrierDirection(str(self.direction))
        object.__setattr__(self, "direction", d)
        if self.boundary is not None:
            b = self.boundary if isinstance(self.boundary, BoundaryTreatment) else BoundaryTreatment(str(self.boundary))
            object.__setattr__(self, "boundary", b)


@dataclass(frozen=True, kw_only=True)
class MultiAssetBarrierPayoff(BaseBarrierPayoff):
    """Barrier payoff governed by multiple independent underlying barrier rules under 3-valued ANY/ALL logic."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.CONDITIONAL,
            PayoffCapability.CONTINGENT,
            PayoffCapability.STATE_DEPENDENT,
            PayoffCapability.MULTI_ASSET,
        }
    )

    rules: tuple[BarrierTriggerRule, ...]
    combinator: MultiAssetBarrierCombinator = MultiAssetBarrierCombinator.ANY

    def __post_init__(self) -> None:
        super().__post_init__()
        rs = tuple(self.rules)
        if not rs:
            raise ValueError("MultiAssetBarrierPayoff requires at least one BarrierTriggerRule")
        for r in rs:
            if not isinstance(r, BarrierTriggerRule):
                raise TypeError("All rules must be BarrierTriggerRule instances")
        object.__setattr__(self, "rules", rs)
        comb = (
            self.combinator
            if isinstance(self.combinator, MultiAssetBarrierCombinator)
            else MultiAssetBarrierCombinator(str(self.combinator))
        )
        object.__setattr__(self, "combinator", comb)

    def get_underlying_references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(r.path_key for r in self.rules))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        rule_deps = tuple(
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:rule:{r.rule_id}",
                dependency_kind="observable",
                target_reference=r.path_key,
            )
            for r in self.rules
        )
        return (*rule_deps, *self.underlying_payoff.get_dependencies())

    def evaluate_trigger(self, context: Any) -> BarrierTriggerState:
        states = [
            self._eval_single_barrier(
                context=context,
                path_key=r.path_key,
                barrier_level=r.barrier_level,
                direction=r.direction,
                boundary=r.boundary,
            )
            for r in self.rules
        ]

        if self.combinator is MultiAssetBarrierCombinator.ANY:
            for st in states:
                if st.is_triggered:
                    return BarrierTriggerState(
                        status=BarrierTriggerStatus.TRIGGERED,
                        triggered_at=st.triggered_at,
                        trigger_price=st.trigger_price,
                        breach_fraction=Decimal("1"),
                        source="multi_asset_barrier",
                        detail="any_rule_triggered",
                    )
            if any(st.is_indeterminate for st in states):
                return BarrierTriggerState(
                    status=BarrierTriggerStatus.INDETERMINATE,
                    source="multi_asset_barrier",
                    detail="any_rule_indeterminate",
                )
            return BarrierTriggerState(
                status=BarrierTriggerStatus.NOT_TRIGGERED,
                source="multi_asset_barrier",
                detail="no_rule_triggered",
            )

        # MultiAssetBarrierCombinator.ALL
        if any(st.status is BarrierTriggerStatus.NOT_TRIGGERED for st in states):
            return BarrierTriggerState(
                status=BarrierTriggerStatus.NOT_TRIGGERED,
                source="multi_asset_barrier",
                detail="all_short_circuit_not_triggered",
            )
        if any(st.is_indeterminate for st in states):
            return BarrierTriggerState(
                status=BarrierTriggerStatus.INDETERMINATE,
                source="multi_asset_barrier",
                detail="all_rules_indeterminate",
            )
        return BarrierTriggerState(
            status=BarrierTriggerStatus.TRIGGERED,
            breach_fraction=Decimal("1"),
            source="multi_asset_barrier",
            detail="all_rules_triggered",
        )

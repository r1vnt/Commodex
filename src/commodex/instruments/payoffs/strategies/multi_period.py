"""Multi-period strip strategy composing per-period strategy payoffs (Section 29).

Allows assembling multi-month / multi-quarter commodity hedging strips (such as a 12-month
producer collar strip) while preserving every individual period strategy and its constituent legs.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability, PayoffProtocol
from ..primitives.types import _exact_decimal
from .base import BaseStrategyPayoff, StrategyLeg

__all__ = (
    "StrategyPeriodLeg",
    "MultiPeriodStrategyPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class StrategyPeriodLeg:
    """Single contractual delivery/pricing period within a multi-period strategy strip."""

    period_id: str
    strategy: PayoffProtocol
    weight: Decimal = Decimal("1")
    lifecycle_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "period_id", _text(self.period_id, "period_id"))
        object.__setattr__(self, "weight", _exact_decimal(self.weight, "weight"))
        if self.lifecycle_reference is not None:
            object.__setattr__(self, "lifecycle_reference", _text(self.lifecycle_reference, "lifecycle_reference"))


@dataclass(frozen=True, kw_only=True)
class MultiPeriodStrategyPayoff(BaseStrategyPayoff):
    """Multi-period strategy strip aggregating per-period strategies and preserving all period legs."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.COMPOSITE, PayoffCapability.PERIODIC, PayoffCapability.SCALAR}
    )

    periods: tuple[StrategyPeriodLeg, ...]

    def __post_init__(self) -> None:
        ps = tuple(self.periods)
        if not ps:
            raise ValueError("MultiPeriodStrategyPayoff requires at least one StrategyPeriodLeg")
        seen_ids: set[str] = set()
        for p in ps:
            if not isinstance(p, StrategyPeriodLeg):
                raise TypeError("periods must contain StrategyPeriodLeg instances")
            if p.period_id in seen_ids:
                raise ValueError(f"Duplicate period_id {p.period_id!r}")
            seen_ids.add(p.period_id)
        object.__setattr__(self, "periods", ps)

        if not self.legs:
            built = tuple(
                StrategyLeg(
                    leg_id=p.period_id,
                    role=f"period:{p.period_id}",
                    payoff=p.strategy,
                    weight=p.weight,
                    lifecycle_reference=p.lifecycle_reference,
                )
                for p in ps
            )
            object.__setattr__(self, "legs", built)
        super().__post_init__()

    def get_flattened_legs(self) -> tuple[StrategyLeg, ...]:
        """Return all leaf constituent :class:`StrategyLeg` entries across every period."""
        flat: list[StrategyLeg] = []
        for p in self.periods:
            if isinstance(p.strategy, BaseStrategyPayoff):
                for inner in p.strategy.get_legs():
                    flat.append(
                        StrategyLeg(
                            leg_id=f"{p.period_id}:{inner.leg_id}",
                            role=inner.role,
                            payoff=inner.payoff,
                            weight=p.weight * inner.weight,
                            lifecycle_reference=inner.lifecycle_reference or p.lifecycle_reference,
                        )
                    )
            else:
                flat.append(
                    StrategyLeg(
                        leg_id=p.period_id,
                        role=f"period:{p.period_id}",
                        payoff=p.strategy,
                        weight=p.weight,
                        lifecycle_reference=p.lifecycle_reference,
                    )
                )
        return tuple(flat)

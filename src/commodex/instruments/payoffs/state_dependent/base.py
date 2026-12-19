"""Shared immutable base and realised-vs-hypothetical origin guard for state-dependent payoffs (Sections 16 & 31)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, ClassVar

from ..base import NonLinearPayoff, PayoffCapability
from ..linear.base import _normalize_ccy
from ..types import PayoffDependency, PayoffState

__all__ = (
    "StateOrigin",
    "extract_payoff_state",
    "BaseStateDependentPayoff",
)


class StateOrigin(StrEnum):
    """Distinguishes payoff state derived from realised Lifecycle events vs hypothetical simulation (Section 31.3)."""

    REALISED_LIFECYCLE = "realised_lifecycle"
    HYPOTHETICAL_SCENARIO = "hypothetical_scenario"
    HYPOTHETICAL_SIMULATED = "hypothetical_simulated"

    @property
    def is_realised(self) -> bool:
        return self is StateOrigin.REALISED_LIFECYCLE


def extract_payoff_state(context: Any) -> PayoffState | None:
    """Extract immutable :class:`PayoffState` from a ``PayoffContext`` or mapping without mutating it."""
    if context is None:
        return None
    if isinstance(context, PayoffState):
        return context
    st = getattr(context, "contractual_state", None)
    if isinstance(st, PayoffState):
        return st
    if isinstance(context, Mapping):
        for key in ("contractual_state", "payoff_state", "state"):
            candidate = context.get(key)
            if isinstance(candidate, PayoffState):
                return candidate
    return None


@dataclass(frozen=True, kw_only=True)
class BaseStateDependentPayoff(NonLinearPayoff):
    """Common base for payoffs depending on inventory, prior exercise, or contractual state."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.STATE_DEPENDENT,
            PayoffCapability.SCALAR,
        }
    )

    currency: str

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:contractual_state",
                dependency_kind="payoff_state",
                target_reference="contractual_state",
            ),
        )

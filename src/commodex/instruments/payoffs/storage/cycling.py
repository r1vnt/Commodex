"""Cycling and cumulative-throughput limits for batteries and high-deliverability storage (Section 21.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal
from .inventory import StorageInventoryState

__all__ = (
    "CyclingConstraintSpec",
    "CyclingCheckResult",
    "check_cycling_constraints",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CyclingConstraintSpec:
    """Maximum full-equivalent cycles (FEC = cumulative_withdrawn / usable_capacity) and/or throughput cap."""

    usable_capacity: Decimal
    max_cycles: Decimal | None = None
    max_cumulative_throughput: Decimal | None = None

    def __post_init__(self) -> None:
        uc = _exact_decimal(self.usable_capacity, "usable_capacity")
        if uc <= Decimal("0"):
            raise ValueError("usable_capacity must be > 0")
        object.__setattr__(self, "usable_capacity", uc)
        if self.max_cycles is not None:
            mc = _exact_decimal(self.max_cycles, "max_cycles")
            if mc < Decimal("0"):
                raise ValueError("max_cycles must be >= 0")
            object.__setattr__(self, "max_cycles", mc)
        if self.max_cumulative_throughput is not None:
            mt = _exact_decimal(self.max_cumulative_throughput, "max_cumulative_throughput")
            if mt < Decimal("0"):
                raise ValueError("max_cumulative_throughput must be >= 0")
            object.__setattr__(self, "max_cumulative_throughput", mt)


@dataclass(frozen=True, slots=True, kw_only=True)
class CyclingCheckResult:
    is_feasible: bool
    equivalent_cycles: Decimal
    cumulative_throughput: Decimal
    violations: tuple[str, ...] = ()


def check_cycling_constraints(
    state: StorageInventoryState,
    spec: CyclingConstraintSpec | None,
) -> CyclingCheckResult:
    """Verify full-equivalent cycles and cumulative throughput against ``spec``."""
    if spec is None:
        return CyclingCheckResult(
            is_feasible=True,
            equivalent_cycles=Decimal("0"),
            cumulative_throughput=state.cumulative_throughput,
        )
    fec = state.cumulative_withdrawn / spec.usable_capacity
    violations: list[str] = []
    if spec.max_cycles is not None and fec > spec.max_cycles:
        violations.append(f"MAX_CYCLES_EXCEEDED: fec={format(fec.normalize(), 'f')} > {spec.max_cycles}")
    if spec.max_cumulative_throughput is not None and state.cumulative_throughput > spec.max_cumulative_throughput:
        violations.append(
            f"MAX_THROUGHPUT_EXCEEDED: throughput={state.cumulative_throughput} > {spec.max_cumulative_throughput}"
        )
    return CyclingCheckResult(
        is_feasible=(len(violations) == 0),
        equivalent_cycles=fec,
        cumulative_throughput=state.cumulative_throughput,
        violations=tuple(violations),
    )

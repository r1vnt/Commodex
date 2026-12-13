"""Contractual fallback cascades for missing or disrupted benchmark observations."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .enums import FallbackAction
from .identifiers import BenchmarkId

__all__ = [
    "BenchmarkFallbackPolicy",
    "FallbackStep",
]


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, (int, str)):
        result = Decimal(value)
    else:
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


@dataclass(frozen=True, slots=True)
class FallbackStep:
    """Single prioritised step in a benchmark fallback waterfall."""

    priority: int
    action: FallbackAction
    substitute_benchmark_id: BenchmarkId | str | None = None
    max_lookback_days: int | None = None
    max_deferral_days: int | None = None
    spread_adjustment: Decimal = Decimal("0")
    notes: str = ""

    def __post_init__(self) -> None:
        if isinstance(self.priority, bool) or not isinstance(self.priority, int):
            raise TypeError("priority must be an int")
        if self.priority < 1:
            raise ValueError("priority must be >= 1")
        action = FallbackAction(self.action)
        sub_id = (
            BenchmarkId.coerce(self.substitute_benchmark_id)
            if self.substitute_benchmark_id is not None
            else None
        )
        if action is FallbackAction.SECONDARY_BENCHMARK and sub_id is None:
            raise ValueError("SECONDARY_BENCHMARK fallback requires substitute_benchmark_id")
        for day_field in ("max_lookback_days", "max_deferral_days"):
            val = getattr(self, day_field)
            if val is not None:
                if isinstance(val, bool) or not isinstance(val, int):
                    raise TypeError(f"{day_field} must be an int")
                if val < 1:
                    raise ValueError(f"{day_field} must be >= 1")
        spread = _decimal(self.spread_adjustment, "spread_adjustment")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "action", action)
        object.__setattr__(self, "substitute_benchmark_id", sub_id)
        object.__setattr__(self, "spread_adjustment", spread)


@dataclass(frozen=True, slots=True)
class BenchmarkFallbackPolicy:
    """Ordered fallback waterfall for missing or disrupted benchmark observations."""

    steps: tuple[FallbackStep, ...]
    max_consecutive_disrupted_days: int | None = None
    escalate_to_cessation_after_days: int | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        steps = tuple(self.steps)
        if not steps:
            raise ValueError("steps must contain at least one FallbackStep")
        if any(not isinstance(s, FallbackStep) for s in steps):
            raise TypeError("steps must contain FallbackStep instances")
        priorities = [s.priority for s in steps]
        if len(set(priorities)) != len(priorities):
            raise ValueError("FallbackStep priorities must be unique")
        ordered = tuple(sorted(steps, key=lambda s: s.priority))

        for day_field in ("max_consecutive_disrupted_days", "escalate_to_cessation_after_days"):
            val = getattr(self, day_field)
            if val is not None:
                if isinstance(val, bool) or not isinstance(val, int):
                    raise TypeError(f"{day_field} must be an int")
                if val < 1:
                    raise ValueError(f"{day_field} must be >= 1")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "steps", ordered)

"""Contractual pricing fallback cascade specifications for disrupted or missing fixings."""

from __future__ import annotations

from dataclasses import dataclass

from ..identifiers import _text
from .enums import DisruptionTrigger, PricingFallbackAction

__all__ = [
    "FallbackStepSpecification",
    "PricingFallbackSpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True)
class FallbackStepSpecification:
    """Single ordered fallback action triggered when primary pricing inputs are disrupted."""

    action: PricingFallbackAction | str
    substitute_benchmark_id: str | None = None
    max_carry_forward_days: int | None = None
    max_deferral_days: int | None = None
    custom_convention_id: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        action = PricingFallbackAction(self.action)
        object.__setattr__(self, "action", action)
        sub = _opt_text(self.substitute_benchmark_id, "substitute_benchmark_id")
        custom = _opt_text(self.custom_convention_id, "custom_convention_id")
        if self.max_carry_forward_days is not None:
            if isinstance(self.max_carry_forward_days, bool) or not isinstance(self.max_carry_forward_days, int):
                raise TypeError("max_carry_forward_days must be an integer")
            if self.max_carry_forward_days < 1:
                raise ValueError("max_carry_forward_days must be at least 1")
        if self.max_deferral_days is not None:
            if isinstance(self.max_deferral_days, bool) or not isinstance(self.max_deferral_days, int):
                raise TypeError("max_deferral_days must be an integer")
            if self.max_deferral_days < 1:
                raise ValueError("max_deferral_days must be at least 1")

        if action is PricingFallbackAction.SUBSTITUTE_BENCHMARK and sub is None:
            raise ValueError("substitute_benchmark_id is required when action='substitute_benchmark'")
        if action is PricingFallbackAction.CUSTOM_FALLBACK and custom is None:
            raise ValueError("custom_convention_id is required when action='custom_fallback'")

        object.__setattr__(self, "substitute_benchmark_id", sub)
        object.__setattr__(self, "custom_convention_id", custom)
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True)
class PricingFallbackSpecification:
    """Ordered contractual fallback specification for market or benchmark disruptions."""

    steps: tuple[FallbackStepSpecification, ...]
    triggers: tuple[DisruptionTrigger, ...] = (
        DisruptionTrigger.MISSING_FIXING,
        DisruptionTrigger.BENCHMARK_DISCONTINUED,
        DisruptionTrigger.EXCHANGE_CLOSURE,
    )
    fallback_calendar_id: str | None = None
    requires_mutual_agreement: bool = False

    def __post_init__(self) -> None:
        step_tuple = tuple(self.steps)
        if not step_tuple:
            raise ValueError("PricingFallbackSpecification requires at least one fallback step")
        if any(not isinstance(s, FallbackStepSpecification) for s in step_tuple):
            raise TypeError("steps must contain FallbackStepSpecification instances")
        object.__setattr__(self, "steps", step_tuple)
        trig_tuple = tuple(dict.fromkeys(DisruptionTrigger(t) for t in self.triggers))
        if not trig_tuple:
            raise ValueError("triggers must contain at least one DisruptionTrigger")
        object.__setattr__(self, "triggers", trig_tuple)
        object.__setattr__(self, "fallback_calendar_id", _opt_text(self.fallback_calendar_id, "fallback_calendar_id"))
        if type(self.requires_mutual_agreement) is not bool:
            raise TypeError("requires_mutual_agreement must be bool")

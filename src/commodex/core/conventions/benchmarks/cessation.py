"""Permanent benchmark cessation and discontinuation policy conventions."""

from __future__ import annotations

from dataclasses import dataclass

from .enums import CessationAction, CessationTrigger
from .identifiers import BenchmarkId

__all__ = [
    "BenchmarkCessationPolicy",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


@dataclass(frozen=True, slots=True)
class BenchmarkCessationPolicy:
    """Contractual response to permanent benchmark discontinuation."""

    triggers: tuple[CessationTrigger, ...] = (CessationTrigger.OFFICIAL_DISCONTINUATION,)
    action: CessationAction = CessationAction.SUCCESSOR_BENCHMARK
    successor_benchmark_id: BenchmarkId | str | None = None
    substitution_convention_reference: str | None = None
    negotiation_window_days: int | None = None
    requires_written_notice: bool = True
    fallback_to_early_termination: bool = False
    notes: str = ""

    def __post_init__(self) -> None:
        triggers = tuple(dict.fromkeys(CessationTrigger(t) for t in self.triggers))
        if not triggers:
            raise ValueError("triggers must contain at least one CessationTrigger")
        action = CessationAction(self.action)
        succ = (
            BenchmarkId.coerce(self.successor_benchmark_id)
            if self.successor_benchmark_id is not None
            else None
        )
        if self.negotiation_window_days is not None:
            if isinstance(self.negotiation_window_days, bool) or not isinstance(
                self.negotiation_window_days, int
            ):
                raise TypeError("negotiation_window_days must be an int")
            if self.negotiation_window_days < 1:
                raise ValueError("negotiation_window_days must be >= 1")
        for flag_name in ("requires_written_notice", "fallback_to_early_termination"):
            if type(getattr(self, flag_name)) is not bool:
                raise TypeError(f"{flag_name} must be bool")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "triggers", triggers)
        object.__setattr__(self, "action", action)
        object.__setattr__(self, "successor_benchmark_id", succ)
        object.__setattr__(
            self,
            "substitution_convention_reference",
            _opt_text(self.substitution_convention_reference, "substitution_convention_reference"),
        )

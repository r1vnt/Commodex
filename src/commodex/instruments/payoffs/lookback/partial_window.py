"""Partial-window lookback payoff and explicit separation of known extrema vs future requirements (Section 12)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..enums import PayoffRight
from ..types import PayoffDependency, PayoffResult
from .base import BaseLookbackPayoff
from .historical_extrema import RealisedExtrema

__all__ = (
    "PartialLookbackDecomposition",
    "decompose_partial_lookback",
    "PartialWindowLookbackPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PartialLookbackDecomposition:
    """Explicit separation between known realised extrema and future unresolved observation requirements (Section 12)."""

    payoff_id: str
    known_maximum: Decimal | None
    known_minimum: Decimal | None
    realised_observation_count: int
    expected_observation_count: int | None
    future_requirements: tuple[str, ...]
    is_complete: bool
    all_final: bool
    final_maximum: Decimal | None
    final_minimum: Decimal | None


def decompose_partial_lookback(payoff: BaseLookbackPayoff, context: Any) -> PartialLookbackDecomposition:
    """Inspect a lookback payoff and preserve known extrema separately from future observation requirements."""
    extrema: RealisedExtrema = payoff.resolve_extrema(context)
    return PartialLookbackDecomposition(
        payoff_id=payoff.payoff_id,
        known_maximum=extrema.known_maximum,
        known_minimum=extrema.known_minimum,
        realised_observation_count=extrema.observation_count,
        expected_observation_count=extrema.expected_count,
        future_requirements=extrema.future_requirements,
        is_complete=extrema.is_complete,
        all_final=extrema.all_final,
        final_maximum=extrema.final_maximum,
        final_minimum=extrema.final_minimum,
    )


@dataclass(frozen=True, kw_only=True)
class PartialWindowLookbackPayoff(BaseLookbackPayoff):
    """Lookback option whose extrema monitoring window ``[window_start, window_end]`` is a strict sub-interval."""

    inner_lookback: BaseLookbackPayoff
    window_start: date | datetime
    window_end: date | datetime
    right: PayoffRight = PayoffRight.CALL
    path_key: str = "derived"

    def __post_init__(self) -> None:
        if not isinstance(self.inner_lookback, BaseLookbackPayoff):
            raise TypeError("inner_lookback must be a BaseLookbackPayoff")
        object.__setattr__(self, "right", self.inner_lookback.right)
        object.__setattr__(self, "path_key", self.inner_lookback.path_key)
        super().__post_init__()

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return self.inner_lookback.get_dependencies()

    def evaluate(self, context: Any) -> PayoffResult:
        # Delegate using a window-bound copy of inner_lookback
        from dataclasses import replace

        bound = replace(self.inner_lookback, window_start=self.window_start, window_end=self.window_end)
        res = bound.evaluate(context)
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=res.status,
            outcome_type=res.outcome_type,
            mode=res.mode,
            value=res.value,
            quantity=res.quantity,
            currency=res.currency,
            unit=res.unit,
            component_results=(res,),
            resulting_state=res.resulting_state,
            unresolved_requirements=res.unresolved_requirements,
            diagnostics=(
                f"partial_window={self.window_start.isoformat()}..{self.window_end.isoformat()}",
                *res.diagnostics,
            ),
        )

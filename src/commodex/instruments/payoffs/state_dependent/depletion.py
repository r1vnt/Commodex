"""Monotonic depletion transition model (remaining quota, target budget, reserve drawdown) (Section 31.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from .state import PayoffStateRecord
from .transitions import StepInput, StepTransitionOutcome

__all__ = ("DepletionTransitionModel",)


@dataclass(frozen=True, slots=True, kw_only=True)
class DepletionTransitionModel:
    """Depletes a remaining balance in ``state_key`` with optional clamp-at-zero or strict-bound enforcement."""

    state_key: str
    draw_key: str
    from_actions: bool = True
    clamp_at_zero: bool = False
    terminate_on_exhaustion: bool = True
    unit_payoff_rate: Decimal = Decimal("1")
    currency: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "state_key", _text(self.state_key, "state_key"))
        object.__setattr__(self, "draw_key", _text(self.draw_key, "draw_key"))
        object.__setattr__(self, "unit_payoff_rate", _exact_decimal(self.unit_payoff_rate, "unit_payoff_rate"))

    def step(self, state_record: PayoffStateRecord, step_input: StepInput) -> StepTransitionOutcome:
        remaining = _exact_decimal(state_record.state.values.get(self.state_key, Decimal("0")), self.state_key)
        source = step_input.actions if self.from_actions else step_input.observations
        requested = _exact_decimal(source.get(self.draw_key, Decimal("0")), self.draw_key)
        if requested < Decimal("0"):
            raise ValueError(f"Depletion draw {requested} cannot be negative")

        if requested > remaining:
            if self.clamp_at_zero:
                actual_draw = remaining
            else:
                raise ValueError(f"Depletion draw ({requested}) exceeds remaining {self.state_key} ({remaining})")
        else:
            actual_draw = requested

        next_rem = remaining - actual_draw
        next_origin = (
            state_record.origin
            if (state_record.is_realised and step_input.origin.is_realised)
            else (step_input.origin if not step_input.origin.is_realised else state_record.origin)
        )
        next_rec = state_record.with_updated_values(
            new_state_id=f"{state_record.state.state_id}:{step_input.step_id}",
            as_of=step_input.timestamp,
            updates={self.state_key: next_rem},
            origin=next_origin,
            lifecycle_event_id=step_input.lifecycle_event_id,
        )
        return StepTransitionOutcome(
            step_id=step_input.step_id,
            step_index=next_rec.state.step_index,
            state_before=state_record,
            state_after=next_rec,
            step_payoff=actual_draw * self.unit_payoff_rate,
            currency=self.currency,
            terminated=self.terminate_on_exhaustion and next_rem == Decimal("0"),
            diagnostics=(f"remaining_{self.state_key}={next_rem}", f"actual_draw={actual_draw}"),
        )

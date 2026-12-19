"""Monotonic accumulation transition model (swing volume, accumulators, take-or-pay, memory coupons) (Section 31.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from .state import PayoffStateRecord
from .transitions import StepInput, StepTransitionOutcome

__all__ = ("AccumulationTransitionModel",)


@dataclass(frozen=True, slots=True, kw_only=True)
class AccumulationTransitionModel:
    """Accumulates step increments into ``state_key`` with optional maximum cap and step payout rate."""

    state_key: str
    increment_key: str
    from_actions: bool = True  # True: read a_t[increment_key]; False: read x_t[increment_key]
    max_cumulative: Decimal | None = None
    unit_payoff_rate: Decimal = Decimal("0")
    price_key: str | None = None
    strike: Decimal | None = None
    currency: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "state_key", _text(self.state_key, "state_key"))
        object.__setattr__(self, "increment_key", _text(self.increment_key, "increment_key"))
        if self.max_cumulative is not None:
            mc = _exact_decimal(self.max_cumulative, "max_cumulative")
            if mc < Decimal("0"):
                raise ValueError("max_cumulative must be >= 0")
            object.__setattr__(self, "max_cumulative", mc)
        object.__setattr__(self, "unit_payoff_rate", _exact_decimal(self.unit_payoff_rate, "unit_payoff_rate"))
        if self.price_key is not None:
            object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        if self.strike is not None:
            object.__setattr__(self, "strike", _exact_decimal(self.strike, "strike"))

    def step(self, state_record: PayoffStateRecord, step_input: StepInput) -> StepTransitionOutcome:
        prior = _exact_decimal(state_record.state.values.get(self.state_key, Decimal("0")), self.state_key)
        source = step_input.actions if self.from_actions else step_input.observations
        inc = _exact_decimal(source.get(self.increment_key, Decimal("0")), self.increment_key)
        if inc < Decimal("0"):
            raise ValueError(f"Accumulation increment {inc} cannot be negative")

        next_total = prior + inc
        if self.max_cumulative is not None and next_total > self.max_cumulative:
            raise ValueError(
                f"Accumulated {self.state_key} ({next_total}) exceeds max_cumulative ({self.max_cumulative})"
            )

        if self.price_key is not None:
            px = _exact_decimal(step_input.observations[self.price_key], self.price_key)
            eff = px - self.strike if self.strike is not None else px
            step_payoff = inc * eff
        else:
            step_payoff = inc * self.unit_payoff_rate

        next_origin = (
            state_record.origin
            if (state_record.is_realised and step_input.origin.is_realised)
            else (step_input.origin if not step_input.origin.is_realised else state_record.origin)
        )
        next_rec = state_record.with_updated_values(
            new_state_id=f"{state_record.state.state_id}:{step_input.step_id}",
            as_of=step_input.timestamp,
            updates={self.state_key: next_total},
            origin=next_origin,
            lifecycle_event_id=step_input.lifecycle_event_id,
        )
        return StepTransitionOutcome(
            step_id=step_input.step_id,
            step_index=next_rec.state.step_index,
            state_before=state_record,
            state_after=next_rec,
            step_payoff=step_payoff,
            currency=self.currency,
            terminated=self.max_cumulative is not None and next_total == self.max_cumulative,
            diagnostics=(f"{self.state_key}={next_total}", f"increment={inc}"),
        )

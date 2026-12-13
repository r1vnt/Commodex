"""Structural and audit-chain validation for fixing lifecycles (Section 12)."""

from __future__ import annotations

from datetime import date

from .scheduled_fixing import is_pricing_complete
from .types import (
    FixingId,
    FixingState,
    ObservedFixingRecord,
    PriceDeterminationStatus,
)

__all__ = ("validate_fixing_state",)


def validate_fixing_state(state: FixingState) -> None:
    """Validate slot uniqueness, observation references, correction chains, and finalisation integrity."""
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")

    seen_slot_ids: set[FixingId] = set()
    seen_dates: set[date] = set()
    allowed_benchmarks = {state.benchmark_id}
    if (
        state.fixing_convention is not None
        and state.fixing_convention.substitution_rule is not None
    ):
        allowed_benchmarks.update(
            state.fixing_convention.substitution_rule.substitute_benchmark_ids
        )

    for slot in state.scheduled_fixings:
        if slot.instrument_id != state.instrument_id:
            raise ValueError(
                f"Slot {str(slot.fixing_id)!r} instrument mismatch ({str(slot.instrument_id)!r})"
            )
        if slot.fixing_id in seen_slot_ids:
            raise ValueError(f"Duplicate fixing_id {str(slot.fixing_id)!r}")
        if slot.fixing_date in seen_dates:
            raise ValueError(f"Duplicate scheduled fixing_date {slot.fixing_date.isoformat()!r}")
        if slot.substitute_benchmark_id is not None:
            allowed_benchmarks.add(slot.substitute_benchmark_id)
        seen_slot_ids.add(slot.fixing_id)
        seen_dates.add(slot.fixing_date)

    seen_obs: dict[str, ObservedFixingRecord] = {}
    for obs in state.observations:
        if obs.instrument_id != state.instrument_id:
            raise ValueError(f"Observation {obs.observation_id!r} instrument mismatch")
        if obs.observation_id in seen_obs:
            raise ValueError(f"Duplicate observation_id {obs.observation_id!r}")
        if obs.fixing_id not in seen_slot_ids:
            raise ValueError(
                f"Observation {obs.observation_id!r} references unknown fixing_id {str(obs.fixing_id)!r}"
            )
        if obs.benchmark_id not in allowed_benchmarks:
            raise ValueError(
                f"Observation {obs.observation_id!r} benchmark {obs.benchmark_id!r} is not "
                f"in authorised benchmarks {sorted(allowed_benchmarks)!r}"
            )
        seen_obs[obs.observation_id] = obs

    for obs in state.observations:
        if obs.supersedes_observation_id is not None:
            prior = seen_obs.get(obs.supersedes_observation_id)
            if prior is None:
                raise ValueError(
                    f"Observation {obs.observation_id!r} supersedes unknown observation "
                    f"{obs.supersedes_observation_id!r}"
                )
            if obs.revision <= prior.revision:
                raise ValueError(
                    f"Observation {obs.observation_id!r} revision ({obs.revision}) must exceed "
                    f"superseded observation revision ({prior.revision})"
                )

    if state.final_price is not None:
        if state.final_price.status is not PriceDeterminationStatus.FINALISED:
            raise ValueError("final_price must have status FINALISED")
        if state.final_price.is_provisional:
            raise ValueError("final_price cannot be provisional")
        if not is_pricing_complete(state):
            raise ValueError("FixingState cannot have a final_price while pricing is incomplete")

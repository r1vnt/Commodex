"""Observation needs of a forward: declared by the contract, and still open after resolution."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..pricing.formula import get_fixings
from ..results.diagnostics import RequirementKind


def declared_observations(contract) -> tuple:
    """The contract's declared observation requirements (prices and settlement references)."""
    return tuple(contract.get_requirements().observations)


def pending_observations(resolution) -> tuple:
    """Unresolved fixings and FX fixings of a resolved forward, earliest due first."""
    kinds = (RequirementKind.OBSERVATION, RequirementKind.FX_FIXING)
    pending = [r for r in resolution.unresolved_requirements if r.kind in kinds]
    return tuple(sorted(pending, key=lambda r: (r.due is None, r.due or 0, r.requirement_id)))


# --------------------------------------------------------------------------- consolidated needs



@dataclass(frozen=True, slots=True, kw_only=True)
class ObservableNeed:
    """One external input pricing or quantity determination depends on.

    ``kind`` is ``fixing`` (a benchmark observation), ``fx_fixing`` or
    ``measurement``. ``satisfied`` says whether resolution already found it at
    the cutoff.
    """

    need_id: str
    kind: str
    role: str
    observable_id: str | None = None
    observation_date: date | None = None
    satisfied: bool = False
    leg_id: str | None = None


def observable_needs(resolution) -> tuple[ObservableNeed, ...]:
    """Every benchmark fixing, FX fixing and measurement of a resolved forward, observed or not."""
    contract = resolution.contract
    settlement_names = {f.name for f in ((contract.settlement_reference and
                                          get_fixings(contract.settlement_reference)) or ())}
    observed = set(resolution.pricing.observed_fixings)
    needs = []
    for fixing in contract.get_fixings():
        needs.append(ObservableNeed(
            need_id=f"fixing:{fixing.name}", kind="fixing", leg_id=resolution.leg_id,
            role="settlement_reference" if fixing.name in settlement_names else "price",
            observable_id=fixing.reference.observable_id, observation_date=fixing.key.observation_date,
            satisfied=fixing.name in observed))
    for requirement in resolution.unresolved_requirements:
        if requirement.kind is RequirementKind.FX_FIXING:
            needs.append(ObservableNeed(need_id=requirement.requirement_id, kind="fx_fixing", role="settlement",
                                        leg_id=resolution.leg_id))
        elif requirement.kind is RequirementKind.MEASUREMENT:
            needs.append(ObservableNeed(need_id=requirement.requirement_id, kind="measurement", role="quantity",
                                        leg_id=resolution.leg_id))
    return tuple(needs)


__all__ = ["ObservableNeed", "declared_observations", "observable_needs", "pending_observations"]

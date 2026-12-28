"""Step 3: each leg period's volume.

Contracted volumes (constant, scheduled, rate-based) come from the terms.
Production-linked volumes come from the supplied ``volumes`` first, then
from the volume provider, asked as of the cutoff. A volume nobody has
reported stays unknown; a supplied forecast is kept apart and marked
expected, and never used to settle.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from ..enums import QuantityKind
from ..exposure.volume import QuantityBasis, period_volume
from ..legs.base import LegInputs, volume_key
from ..results.diagnostics import ComponentStatus, Severity
from .pricing import election_inputs

__all__ = ["QuantityResult", "resolve_quantities"]


@dataclass(frozen=True, slots=True, kw_only=True)
class QuantityResult:
    volumes: Mapping[str, Decimal]  # reported production, keyed like LegInputs.volumes
    quantities: Mapping[tuple[str, str], tuple[Decimal | None, QuantityBasis]]
    status: ComponentStatus = ComponentStatus.RESOLVED


def resolve_quantities(state) -> QuantityResult:
    instrument, schedules = state.terms.instrument, state.schedules
    supplied = {str(k): Decimal(str(v)) for k, v in (state.inputs.volumes or {}).items()}
    provider = state.context.volume_provider
    volumes = dict(supplied)
    for leg in instrument.legs:
        rule = leg.quantity_rule
        if rule.kind is not QuantityKind.PRODUCTION_LINKED:
            continue
        for p in schedules.periods[str(leg.leg_id)]:
            key = volume_key(rule.production_key, p.accrual_start, p.accrual_end)
            if key not in volumes and provider is not None:
                value = provider.volume(rule.production_key, p.accrual_start, p.accrual_end,
                                        known_at=state.known_at)
                if value is not None:
                    volumes[key] = Decimal(str(value))
    inputs = election_inputs(state, LegInputs(volumes=volumes))
    quantities, unknown = {}, 0
    for leg in instrument.legs:
        if leg.quantity_rule.monetary:
            continue
        for p in schedules.periods[str(leg.leg_id)]:
            quantity, basis = period_volume(leg, p, inputs, expected_volumes=state.inputs.expected_volumes)
            quantities[(str(leg.leg_id), str(p.period_id))] = (quantity, basis)
            if basis in (QuantityBasis.UNKNOWN, QuantityBasis.EXPECTED):
                unknown += 1
                if p.accrual_end <= state.as_of.date():
                    state.diagnose("quantities", "volume_unreported",
                                   f"{rule_key(leg)} for {p.period_id} is not reported"
                                   + (" (a forecast is held as expected)" if basis is QuantityBasis.EXPECTED else ""),
                                   Severity.UNRESOLVED, leg_id=str(leg.leg_id), period_id=str(p.period_id))
    status = ComponentStatus.PARTIAL if unknown else ComponentStatus.RESOLVED
    return QuantityResult(volumes=volumes, quantities=quantities, status=status)


def rule_key(leg) -> str:
    return f"Production {leg.quantity_rule.production_key}"

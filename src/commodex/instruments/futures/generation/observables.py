"""What a listed contract needs from outside: prices, fixings, notices and records.

``required_observables`` lists the market observations (daily and final
settlement prices, and each averaging fixing) and whether each is known at
the cutoff. ``required_inputs`` lists every requirement a resolution still
finds unmet, observations and records alike. Neither needs a holding.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date

from ..base import FuturesInstrument
from ..requirements import FuturesRequirement, RequirementKind, requirements_for
from ..resolution.engine import FuturesResolutionInputs, gather_inputs, resolve_future
from ..resolution.observations import (
    fixing_calendar,
    fixing_observables,
    observed_fixings,
)

__all__ = ["ObservableNeed", "required_inputs", "required_observables"]


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservableNeed:
    requirement_id: str
    kind: str  # "daily_settlement", "final_price", "final_average" or "fixing"
    observable_id: str | None
    on: date | None  # due or fixing date; None when recurring or undated
    recurring: bool
    met: bool  # known at the cutoff


def required_observables(instrument: FuturesInstrument, context, inputs: FuturesResolutionInputs | None = None
                         ) -> tuple[ObservableNeed, ...]:
    """Price observations the contract needs, in requirement order, then fixings by day."""
    contract_only = replace(inputs or FuturesResolutionInputs(), account_id=None)
    unmet = {r.requirement_id for r in resolve_future(instrument, context, contract_only).unresolved_requirements}
    needs = [ObservableNeed(requirement_id=item.requirement_id, kind=item.requirement_id.rsplit(":", 1)[-1],
                            observable_id=item.observable_id, on=item.due, recurring=item.recurring,
                            met=item.requirement_id not in unmet)
             for item in requirements_for(instrument).items if item.kind is RequirementKind.PRICE]
    final = gather_inputs(instrument, context, contract_only).final_price
    final_known = final is not None and final.is_final and final.received_at <= context.cutoff
    observed = observed_fixings(instrument, context)
    iid = str(instrument.instrument_id)
    needs += [ObservableNeed(requirement_id=f"{iid}:fixing:{day.isoformat()}", kind="fixing",
                             observable_id=observable_id, on=day, recurring=False,
                             met=final_known or day in observed)
              for day, observable_id in fixing_observables(instrument, fixing_calendar(instrument, context))]
    return tuple(needs)


def required_inputs(instrument: FuturesInstrument, context, inputs: FuturesResolutionInputs | None = None
                    ) -> tuple[FuturesRequirement, ...]:
    """Every requirement still unmet at the cutoff (for the account in ``inputs``, when one is named)."""
    return resolve_future(instrument, context, inputs).unresolved_requirements

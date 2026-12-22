"""Scenario projections: the same specs under several named market scenarios, compared side by side.

Scenarios are alternatives, never weighted together: nothing here produces an
expected value. The helpers:

* :func:`scenario_assumptions` binds a scenario's id and name onto its
  assumptions, so projected amounts come out as
  :class:`~..amounts.ScenarioAmount` tagged with the scenario;
* :func:`project_scenario_based` evaluates one ``SCENARIO_BASED`` spec (the
  same evaluation as input-based, under the scenario's assumptions);
* :func:`compare_scenarios` reports each scenario's per-currency totals
  against a base scenario, and :func:`scenario_range` reports the lowest and
  highest total per currency, with the scenarios that produced them.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType

from ..identifiers import CurrencyCode
from .assumptions import ProjectionAssumptions, ScenarioDefinition
from .deterministic import project_from_inputs
from .models import ProjectedCashFlowItem, ScenarioProjectionSet
from .support import SpecContext

__all__ = [
    "ScenarioComparison",
    "ScenarioRange",
    "compare_scenarios",
    "project_scenario_based",
    "scenario_assumptions",
    "scenario_range",
]

_ZERO = Decimal("0")


def scenario_assumptions(scenario: ScenarioDefinition) -> ProjectionAssumptions:
    """The scenario's assumptions carrying its id (and name, if the assumptions have none)."""
    if not isinstance(scenario, ScenarioDefinition):
        raise TypeError(f"Expected ScenarioDefinition, got {type(scenario).__name__}")
    a = scenario.assumptions
    if a.scenario_id == scenario.scenario_id:
        return a
    return ProjectionAssumptions(
        market_observation_timestamp=a.market_observation_timestamp,
        evaluation_timestamp=a.evaluation_timestamp,
        scenario_id=scenario.scenario_id,
        scenario_name=scenario.scenario_name or a.scenario_name,
        forward_prices=a.forward_prices,
        quantity_assumptions=a.quantity_assumptions,
        exercise_assumptions=a.exercise_assumptions,
        delivery_assumptions=a.delivery_assumptions,
        fx_assumptions=a.fx_assumptions,
        interest_rate_assumptions=a.interest_rate_assumptions,
        missing_data_policy=a.missing_data_policy,
        specification_version=a.specification_version,
        attributes=a.attributes,
    )


def project_scenario_based(ctx: SpecContext) -> ProjectedCashFlowItem | None:
    """Evaluate a SCENARIO_BASED spec under the scenario carried by ``ctx.assumptions``."""
    return project_from_inputs(ctx)


@dataclass(frozen=True, slots=True)
class ScenarioComparison:
    """One scenario's signed total in one currency, against the base scenario."""

    scenario_id: str
    currency: CurrencyCode
    total: Decimal
    base_total: Decimal

    @property
    def difference(self) -> Decimal:
        return self.total - self.base_total


def _totals(projections: ScenarioProjectionSet) -> dict[str, dict[CurrencyCode, Decimal]]:
    return {sid: dict(t) for sid, t in projections.totals_by_scenario().items()}


def compare_scenarios(
    projections: ScenarioProjectionSet,
    base_scenario_id: str,
) -> Mapping[str, tuple[ScenarioComparison, ...]]:
    """Every other scenario against the base, one row per currency present in either.

    A currency missing from a scenario counts as zero there, so a flow that
    only appears in one scenario shows up as a difference.
    """
    projections.by_scenario(base_scenario_id)
    totals = _totals(projections)
    base = totals[base_scenario_id]
    out: dict[str, tuple[ScenarioComparison, ...]] = {}
    for sc in projections.scenarios:
        if sc.scenario_id == base_scenario_id:
            continue
        mine = totals[sc.scenario_id]
        ccys = sorted(set(base) | set(mine), key=str)
        out[sc.scenario_id] = tuple(
            ScenarioComparison(sc.scenario_id, c, mine.get(c, _ZERO), base.get(c, _ZERO)) for c in ccys
        )
    return MappingProxyType(out)


@dataclass(frozen=True, slots=True)
class ScenarioRange:
    """Lowest and highest scenario total in one currency."""

    currency: CurrencyCode
    low: Decimal
    low_scenario_ids: tuple[str, ...]
    high: Decimal
    high_scenario_ids: tuple[str, ...]

    @property
    def spread(self) -> Decimal:
        return self.high - self.low


def scenario_range(projections: ScenarioProjectionSet) -> Mapping[CurrencyCode, ScenarioRange]:
    """Per-currency low and high across scenarios (a currency absent from a scenario counts as zero)."""
    totals = _totals(projections)
    ccys = sorted({c for t in totals.values() for c in t}, key=str)
    out: dict[CurrencyCode, ScenarioRange] = {}
    for c in ccys:
        values = {sid: t.get(c, _ZERO) for sid, t in totals.items()}
        low, high = min(values.values()), max(values.values())
        out[c] = ScenarioRange(
            c, low, tuple(s for s, v in values.items() if v == low),
            high, tuple(s for s, v in values.items() if v == high),
        )
    return MappingProxyType(out)

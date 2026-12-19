"""Scenario and simulated payoff result containers strictly separated from realised outcomes (Section 33.3 & 33.4)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ...specifications.identifiers import _text
from ..enums import EvaluationMode
from .base import PayoffResult

__all__ = (
    "ScenarioResultEntry",
    "ScenarioResultSet",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ScenarioResultEntry:
    """Single named hypothetical scenario or simulation path outcome."""

    scenario_id: str
    result: PayoffResult
    probability_weight: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "scenario_id", _text(self.scenario_id, "scenario_id"))
        if not isinstance(self.result, PayoffResult):
            raise TypeError("result must be a PayoffResult")
        if self.result.evaluation_mode not in (EvaluationMode.SCENARIO, EvaluationMode.SIMULATED):
            raise ValueError(
                f"ScenarioResultEntry requires evaluation_mode SCENARIO or SIMULATED "
                f"(got {self.result.evaluation_mode.value})"
            )


@dataclass(frozen=True, slots=True, kw_only=True)
class ScenarioResultSet:
    """Collection of hypothetical scenario/simulated payoff results (never conflated with realised outcomes)."""

    set_id: str
    entries: tuple[ScenarioResultEntry, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "set_id", _text(self.set_id, "set_id"))
        es = tuple(self.entries)
        if not es:
            raise ValueError("ScenarioResultSet requires at least one ScenarioResultEntry")
        seen: set[str] = set()
        for e in es:
            if not isinstance(e, ScenarioResultEntry):
                raise TypeError("entries must contain ScenarioResultEntry instances")
            if e.scenario_id in seen:
                raise ValueError(f"Duplicate scenario_id {e.scenario_id!r}")
            seen.add(e.scenario_id)
        object.__setattr__(self, "entries", es)

    @property
    def is_realised(self) -> bool:
        return False

    def get(self, scenario_id: str) -> PayoffResult:
        for e in self.entries:
            if e.scenario_id == scenario_id:
                return e.result
        raise KeyError(f"Scenario {scenario_id!r} not found in {self.set_id!r}")

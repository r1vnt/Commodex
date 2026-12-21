"""Explicit immutable projection assumption bundles and multi-scenario definitions."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..amounts import AmountAssumption
from ..identifiers import SpecificationVersion
from ..money import _exact_decimal
from .enums import ProjectionMissingDataPolicy

__all__ = (
    "ProjectionAssumptions",
    "ScenarioDefinition",
)


def _req_utc(dt: datetime | UTCTimestamp, name: str) -> datetime:
    if isinstance(dt, UTCTimestamp):
        return dt.value
    if isinstance(dt, datetime):
        return UTCTimestamp(dt).value
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp")


def _freeze_decimal_map(m: Mapping[str, Decimal | int | str] | None, name: str) -> Mapping[str, Decimal]:
    if not m:
        return MappingProxyType({})
    return MappingProxyType(
        {
            _text(str(k), f"{name} key"): _exact_decimal(v, f"{name}[{k!r}]")
            for k, v in sorted(m.items(), key=lambda kv: str(kv[0]))
        }
    )


def _freeze_any_map(m: Mapping[str, Any] | None, name: str) -> Mapping[str, Any]:
    if not m:
        return MappingProxyType({})
    out: dict[str, Any] = {}
    for k, v in sorted(m.items(), key=lambda kv: str(kv[0])):
        key = _text(str(k), f"{name} key")
        if isinstance(v, float):
            raise TypeError(f"{name}[{key!r}] must not be float; use Decimal, int, bool, str, or Mapping")
        if isinstance(v, Mapping):
            out[key] = _freeze_any_map(v, f"{name}[{key!r}]")
        else:
            out[key] = v
    return MappingProxyType(out)


@dataclass(frozen=True, kw_only=True)
class ProjectionAssumptions:
    """Explicit auditable assumptions governing future cashflow projection.

    Records market observation time, evaluation time, scenario ID, forward prices, quantities,
    exercise and delivery assumptions, FX and interest-rate assumptions, missing-data policy,
    and applicable specification version. Does NOT carry risk-neutral probabilities or discount factors.
    """

    market_observation_timestamp: datetime
    evaluation_timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    scenario_id: str | None = None
    scenario_name: str | None = None
    forward_prices: Mapping[str, Decimal] = field(default_factory=lambda: MappingProxyType({}))
    quantity_assumptions: Mapping[str, Decimal] = field(default_factory=lambda: MappingProxyType({}))
    exercise_assumptions: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    delivery_assumptions: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    fx_assumptions: Mapping[str, Decimal] = field(default_factory=lambda: MappingProxyType({}))
    interest_rate_assumptions: Mapping[str, Decimal] = field(default_factory=lambda: MappingProxyType({}))
    missing_data_policy: ProjectionMissingDataPolicy = ProjectionMissingDataPolicy.MARK_UNRESOLVED
    specification_version: SpecificationVersion | None = None
    attributes: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "market_observation_timestamp",
            _req_utc(self.market_observation_timestamp, "market_observation_timestamp"),
        )
        object.__setattr__(
            self,
            "evaluation_timestamp",
            _req_utc(self.evaluation_timestamp, "evaluation_timestamp"),
        )
        if self.scenario_id is not None:
            object.__setattr__(self, "scenario_id", _text(self.scenario_id, "scenario_id"))
        if self.scenario_name is not None:
            object.__setattr__(self, "scenario_name", _text(self.scenario_name, "scenario_name"))
        object.__setattr__(self, "forward_prices", _freeze_decimal_map(self.forward_prices, "forward_prices"))
        object.__setattr__(
            self, "quantity_assumptions", _freeze_decimal_map(self.quantity_assumptions, "quantity_assumptions")
        )
        object.__setattr__(
            self, "exercise_assumptions", _freeze_any_map(self.exercise_assumptions, "exercise_assumptions")
        )
        object.__setattr__(
            self, "delivery_assumptions", _freeze_any_map(self.delivery_assumptions, "delivery_assumptions")
        )
        object.__setattr__(self, "fx_assumptions", _freeze_decimal_map(self.fx_assumptions, "fx_assumptions"))
        object.__setattr__(
            self,
            "interest_rate_assumptions",
            _freeze_decimal_map(self.interest_rate_assumptions, "interest_rate_assumptions"),
        )
        mdp = (
            self.missing_data_policy
            if isinstance(self.missing_data_policy, ProjectionMissingDataPolicy)
            else ProjectionMissingDataPolicy(str(self.missing_data_policy))
        )
        object.__setattr__(self, "missing_data_policy", mdp)
        if self.specification_version is not None and not isinstance(self.specification_version, SpecificationVersion):
            object.__setattr__(
                self, "specification_version", SpecificationVersion(str(self.specification_version))
            )
        object.__setattr__(self, "attributes", _freeze_any_map(self.attributes, "attributes"))

    def lookup_numeric(self, key: str) -> tuple[str, Decimal] | None:
        """Resolve a numeric assumption key across forward_prices, quantities, interest rates, and FX."""
        if key in self.forward_prices:
            return ("forward_price", self.forward_prices[key])
        if key in self.quantity_assumptions:
            return ("quantity", self.quantity_assumptions[key])
        if key in self.interest_rate_assumptions:
            return ("interest_rate", self.interest_rate_assumptions[key])
        if key in self.fx_assumptions:
            return ("fx_rate", self.fx_assumptions[key])
        return None

    def to_amount_assumptions(self, *, keys: tuple[str, ...] | None = None) -> tuple[AmountAssumption, ...]:
        """Convert referenced (or all) projection assumptions into typed :class:`AmountAssumption` records."""
        out: list[AmountAssumption] = []
        target_keys = set(keys) if keys is not None else None
        source_label = self.scenario_id or "projection_assumptions"

        def _include(k: str) -> bool:
            return target_keys is None or k in target_keys

        for k, v in self.forward_prices.items():
            if _include(k):
                out.append(AmountAssumption(name=f"forward_price:{k}", value=str(v), source=source_label))
        for k, v in self.quantity_assumptions.items():
            if _include(k):
                out.append(AmountAssumption(name=f"quantity:{k}", value=str(v), source=source_label))
        for k, v in self.interest_rate_assumptions.items():
            if _include(k):
                out.append(AmountAssumption(name=f"interest_rate:{k}", value=str(v), source=source_label))
        for k, v in self.fx_assumptions.items():
            if _include(k):
                out.append(AmountAssumption(name=f"fx_rate:{k}", value=str(v), source=source_label))
        for k, v in self.exercise_assumptions.items():
            if _include(k):
                out.append(AmountAssumption(name=f"exercise:{k}", value=str(v), source=source_label))
        for k, v in self.delivery_assumptions.items():
            if _include(k):
                out.append(AmountAssumption(name=f"delivery:{k}", value=str(v), source=source_label))
        return tuple(out)


@dataclass(frozen=True, slots=True, kw_only=True)
class ScenarioDefinition:
    """Named hypothetical market state pairing a scenario identifier with explicit :class:`ProjectionAssumptions`."""

    scenario_id: str
    assumptions: ProjectionAssumptions
    scenario_name: str | None = None
    description: str | None = None

    def __post_init__(self) -> None:
        sid = _text(self.scenario_id, "scenario_id")
        if not isinstance(self.assumptions, ProjectionAssumptions):
            raise TypeError(f"Expected ProjectionAssumptions, got {type(self.assumptions).__name__}")
        object.__setattr__(self, "scenario_id", sid)
        if self.scenario_name is not None:
            object.__setattr__(self, "scenario_name", _text(self.scenario_name, "scenario_name"))

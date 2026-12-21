"""Declarative future cashflow projection specs, results, scenario sets, and determined-vs-projected guards."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..base import CashFlow
from ..enums import AmountCertainty, CashFlowStatus, CashFlowType, CustomCashFlowType, EconomicPurpose
from ..identifiers import (
    CashFlowId,
    CurrencyCode,
    InstrumentId,
    LegId,
    ObligationId,
)
from ..money import _exact_decimal
from ..references import PartyReference
from .assumptions import ProjectionAssumptions
from .enums import ProjectionMethod

__all__ = (
    "FutureCashFlowSpec",
    "ProjectedCashFlowItem",
    "ProjectionResult",
    "ScenarioProjectionResult",
    "ScenarioProjectionSet",
    "is_determined_obligation",
    "partition_determined_vs_projected",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class FutureCashFlowSpec:
    """Declarative specification of a future contractual cashflow for non-stochastic projection.

    Supports all six projection methods:
    - ``DETERMINISTIC``: fixed known ``deterministic_amount``.
    - ``INPUT_BASED``: evaluates ``evaluator(resolved_inputs)`` from supplied forward prices/rates/quantities.
    - ``CONDITIONAL``: gated by ``condition_key`` / ``condition_expression`` (resolved via exercise/delivery assumptions).
    - ``PARTIAL``: combines ``realised_known_amount`` + ``resolved_component_ids`` with remaining ``unresolved_component_ids``.
    - ``SCENARIO_BASED``: evaluated across multiple :class:`ScenarioDefinition`s.
    - ``SYMBOLIC``: emits an unevaluated :class:`FormulaAmount` preserving all ``known_terms`` and ``required_input_keys``.
    """

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    cashflow_type: CashFlowType | CustomCashFlowType
    currency: CurrencyCode | str
    nominal_payer: PartyReference
    nominal_receiver: PartyReference
    payment_date: date | None
    method: ProjectionMethod
    determination_date: date | None = None
    accrual_start: date | None = None
    accrual_end: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    economic_purpose: EconomicPurpose | None = None
    # Known contractual terms preserved even when future inputs are unresolved
    known_terms: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    # Deterministic amount (for DETERMINISTIC)
    deterministic_amount: Decimal | None = None
    # Formula and input-based evaluator (for INPUT_BASED, SCENARIO_BASED, SYMBOLIC, CONDITIONAL)
    formula_expression: str | None = None
    required_input_keys: tuple[str, ...] = ()
    evaluator: Callable[[Mapping[str, Decimal]], Decimal] | None = None
    # Conditional gating (for CONDITIONAL)
    condition_key: str | None = None
    condition_expression: str | None = None
    # Partial resolution state (for PARTIAL)
    realised_known_amount: Decimal | None = None
    resolved_component_ids: tuple[str, ...] = ()
    unresolved_component_ids: tuple[str, ...] = ()
    # Optional FX settlement conversion assumption key (e.g. "EUR/USD")
    target_settlement_currency: CurrencyCode | str | None = None
    fx_assumption_key: str | None = None
    fx_invert: bool = False

    def __post_init__(self) -> None:
        m = self.method if isinstance(self.method, ProjectionMethod) else ProjectionMethod(str(self.method))
        object.__setattr__(self, "method", m)
        if self.deterministic_amount is not None:
            object.__setattr__(
                self, "deterministic_amount", _exact_decimal(self.deterministic_amount, "deterministic_amount")
            )
        if self.realised_known_amount is not None:
            rka = _exact_decimal(self.realised_known_amount, "realised_known_amount")
            if rka < _ZERO:
                raise ValueError("realised_known_amount must be >= 0")
            object.__setattr__(self, "realised_known_amount", rka)
        if self.formula_expression is not None:
            object.__setattr__(self, "formula_expression", _text(self.formula_expression, "formula_expression"))
        object.__setattr__(
            self,
            "known_terms",
            MappingProxyType({str(k): v for k, v in sorted(self.known_terms.items(), key=lambda kv: str(kv[0]))})
            if self.known_terms
            else MappingProxyType({}),
        )
        object.__setattr__(self, "required_input_keys", tuple(self.required_input_keys))
        object.__setattr__(self, "resolved_component_ids", tuple(self.resolved_component_ids))
        object.__setattr__(self, "unresolved_component_ids", tuple(self.unresolved_component_ids))


@dataclass(frozen=True, slots=True, kw_only=True)
class ProjectedCashFlowItem:
    """Single projected or deterministic future cashflow preserving method, assumptions, and obligation status."""

    method: ProjectionMethod
    cashflow: CashFlow
    is_determined_obligation: bool
    used_assumption_keys: tuple[str, ...] = ()
    missing_input_keys: tuple[str, ...] = ()

    @property
    def is_projected(self) -> bool:
        return not self.is_determined_obligation


@dataclass(frozen=True, kw_only=True)
class ProjectionResult:
    """Complete immutable output of a single projection run under explicit :class:`ProjectionAssumptions`."""

    assumptions: ProjectionAssumptions
    items: tuple[ProjectedCashFlowItem, ...] = ()
    skipped_cashflow_ids: tuple[CashFlowId, ...] = ()

    @property
    def cashflows(self) -> tuple[CashFlow, ...]:
        return tuple(item.cashflow for item in self.items)

    @property
    def determined_obligations(self) -> tuple[CashFlow, ...]:
        return tuple(item.cashflow for item in self.items if item.is_determined_obligation)

    @property
    def projected_only_cashflows(self) -> tuple[CashFlow, ...]:
        return tuple(item.cashflow for item in self.items if not item.is_determined_obligation)

    @property
    def unresolved_cashflows(self) -> tuple[CashFlow, ...]:
        return tuple(
            item.cashflow
            for item in self.items
            if not item.cashflow.amount.is_resolved
        )

    @property
    def totals_by_currency(self) -> dict[CurrencyCode, Decimal]:
        """Signed sum per currency across items that have a numeric magnitude (projected or deterministic)."""
        totals: dict[CurrencyCode, Decimal] = {}
        for item in self.items:
            val = item.cashflow.signed_amount
            if val is not None:
                ccy = item.cashflow.currency
                totals[ccy] = totals.get(ccy, _ZERO) + val
        return totals


@dataclass(frozen=True, slots=True, kw_only=True)
class ScenarioProjectionResult:
    """Projection output for one named hypothetical market scenario."""

    scenario_id: str
    scenario_name: str | None
    result: ProjectionResult


@dataclass(frozen=True, kw_only=True)
class ScenarioProjectionSet:
    """Collection of independent scenario projections (strictly non-probabilistic, no expected-value blending)."""

    scenarios: tuple[ScenarioProjectionResult, ...]
    is_probability_weighted: bool = field(default=False, init=False)

    def by_scenario(self, scenario_id: str) -> ScenarioProjectionResult:
        for sc in self.scenarios:
            if sc.scenario_id == scenario_id:
                return sc
        raise KeyError(f"Unknown scenario_id {scenario_id!r}")

    def totals_by_scenario(self) -> dict[str, dict[CurrencyCode, Decimal]]:
        return {sc.scenario_id: sc.result.totals_by_currency for sc in self.scenarios}


def is_determined_obligation(cashflow: CashFlow) -> bool:
    """Return True ONLY when a cashflow is a definitively determined contractual obligation (never a projection)."""
    if not isinstance(cashflow, CashFlow):
        raise TypeError(f"Expected CashFlow, got {type(cashflow).__name__}")
    if cashflow.status in {
        CashFlowStatus.PROJECTED,
        CashFlowStatus.INDICATIVE,
        CashFlowStatus.UNRESOLVED,
    }:
        return False
    return cashflow.amount.certainty in {AmountCertainty.KNOWN, AmountCertainty.ZERO} and cashflow.amount.is_definitive


def partition_determined_vs_projected(
    cashflows: Sequence[CashFlow],
) -> tuple[tuple[CashFlow, ...], tuple[CashFlow, ...]]:
    """Split a cashflow collection cleanly into ``(determined_obligations, projected_or_unresolved)``."""
    determined: list[CashFlow] = []
    projected: list[CashFlow] = []
    for cf in cashflows:
        if is_determined_obligation(cf):
            determined.append(cf)
        else:
            projected.append(cf)
    return tuple(determined), tuple(projected)

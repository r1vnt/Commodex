"""Non-stochastic future cashflow projection engine covering all six projection methodologies."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Protocol, runtime_checkable

from ..identifiers import (
    CashFlowId,
    CurrencyCode,
    InstrumentId,
    LegId,
    ObligationId,
)
from ..enums import CashFlowType
from ..money import _exact_decimal
from ..references import PartyReference
from .assumptions import ProjectionAssumptions, ScenarioDefinition
from .conditional import project_conditional
from .deterministic import project_deterministic, project_from_inputs
from .enums import ProjectionMethod
from .models import (
    FutureCashFlowSpec,
    ProjectedCashFlowItem,
    ProjectionResult,
    ScenarioProjectionResult,
    ScenarioProjectionSet,
)
from .partial import project_partial
from .scenario import project_scenario_based, scenario_assumptions
from .support import SpecContext
from .unresolved import project_symbolic


__all__ = (
    "CashFlowProjector",
    "CashFlowProjectionEngine",
    "build_future_swap_spec",
)

_ZERO = Decimal("0")


@runtime_checkable
class CashFlowProjector(Protocol):
    """Protocol implemented by future cashflow projection engines."""

    def project(
        self,
        specs: Sequence[FutureCashFlowSpec],
        assumptions: ProjectionAssumptions,
        *,
        perspective_party: PartyReference | str | None = None,
    ) -> ProjectionResult:
        ...

    def project_scenarios(
        self,
        specs: Sequence[FutureCashFlowSpec],
        scenarios: Sequence[ScenarioDefinition],
        *,
        perspective_party: PartyReference | str | None = None,
    ) -> ScenarioProjectionSet:
        ...


def build_future_swap_spec(
    *,
    cashflow_id: CashFlowId | str,
    instrument_id: InstrumentId | str,
    currency: CurrencyCode | str,
    fixed_payer: PartyReference,
    floating_payer: PartyReference,
    payment_date: date,
    fixed_price: Decimal | int | str,
    volume: Decimal | int | str,
    floating_price_key: str,
    method: ProjectionMethod = ProjectionMethod.INPUT_BASED,
    determination_date: date | None = None,
    accrual_start: date | None = None,
    accrual_end: date | None = None,
    leg_id: LegId | str | None = None,
    obligation_id: ObligationId | str | None = None,
    target_settlement_currency: CurrencyCode | str | None = None,
    fx_assumption_key: str | None = None,
    fx_invert: bool = False,
) -> FutureCashFlowSpec:
    """Create a :class:`FutureCashFlowSpec` for a fixed-floating swap settlement preserving known contractual terms.

    Preserves `payment_date`, `fixed_price`, and `volume` even when `floating_price_key` has not yet been
    supplied, computing `volume * (floating_price - fixed_price)` (positive = floating payer pays fixed payer)
    once a forward price or scenario assumption is supplied.
    """
    k_fixed = _exact_decimal(fixed_price, "fixed_price")
    q_vol = _exact_decimal(volume, "volume")
    if q_vol < _ZERO:
        raise ValueError("volume must be >= 0")

    def _eval_swap(inputs: Mapping[str, Decimal]) -> Decimal:
        s_float = inputs[floating_price_key]
        return q_vol * (s_float - k_fixed)

    return FutureCashFlowSpec(
        cashflow_id=cashflow_id,
        instrument_id=instrument_id,
        cashflow_type=CashFlowType.SWAP_SETTLEMENT,
        currency=currency,
        nominal_payer=floating_payer,
        nominal_receiver=fixed_payer,
        payment_date=payment_date,
        determination_date=determination_date,
        accrual_start=accrual_start,
        accrual_end=accrual_end,
        leg_id=leg_id,
        obligation_id=obligation_id,
        method=method,
        known_terms={
            "fixed_price": str(k_fixed),
            "volume": str(q_vol),
            "payment_date": payment_date.isoformat(),
        },
        formula_expression=f"{q_vol} * ({floating_price_key} - {k_fixed})",
        required_input_keys=(floating_price_key,),
        evaluator=_eval_swap,
        target_settlement_currency=target_settlement_currency,
        fx_assumption_key=fx_assumption_key,
        fx_invert=fx_invert,
    )


class CashFlowProjectionEngine:
    """Non-stochastic future cashflow projector supporting all six projection methods.

    Each method is implemented in its own module (:mod:`.deterministic`, :mod:`.unresolved`,
    :mod:`.partial`, :mod:`.conditional`, :mod:`.scenario`); the engine dispatches by
    ``spec.method``. It strictly separates projected/scenario/symbolic/conditional/partial cashflows from determined
    contractual obligations and deliberately excludes stochastic expectations and discounting.
    """

    def project(
        self,
        specs: Sequence[FutureCashFlowSpec],
        assumptions: ProjectionAssumptions,
        *,
        perspective_party: PartyReference | str | None = None,
    ) -> ProjectionResult:
        """Project a sequence of :class:`FutureCashFlowSpec`s under explicit :class:`ProjectionAssumptions`."""
        if not isinstance(assumptions, ProjectionAssumptions):
            raise TypeError(f"Expected ProjectionAssumptions, got {type(assumptions).__name__}")

        items: list[ProjectedCashFlowItem] = []
        skipped: list[CashFlowId] = []

        for spec in specs:
            if not isinstance(spec, FutureCashFlowSpec):
                raise TypeError(f"Expected FutureCashFlowSpec, got {type(spec).__name__}")
            item = self._project_one(spec, assumptions, perspective_party=perspective_party)
            if item is None:
                skipped.append(
                    spec.cashflow_id if isinstance(spec.cashflow_id, CashFlowId) else CashFlowId(str(spec.cashflow_id))
                )
            else:
                items.append(item)

        return ProjectionResult(
            assumptions=assumptions,
            items=tuple(items),
            skipped_cashflow_ids=tuple(skipped),
        )

    def project_scenarios(
        self,
        specs: Sequence[FutureCashFlowSpec],
        scenarios: Sequence[ScenarioDefinition],
        *,
        perspective_party: PartyReference | str | None = None,
    ) -> ScenarioProjectionSet:
        """Evaluate future cashflows across multiple named hypothetical market scenarios independently."""
        if not scenarios:
            raise ValueError("project_scenarios requires at least one ScenarioDefinition")

        results: list[ScenarioProjectionResult] = []
        for sc in scenarios:
            if not isinstance(sc, ScenarioDefinition):
                raise TypeError(f"Expected ScenarioDefinition, got {type(sc).__name__}")
            sc_assumptions = scenario_assumptions(sc)
            res = self.project(specs, sc_assumptions, perspective_party=perspective_party)
            results.append(
                ScenarioProjectionResult(
                    scenario_id=sc.scenario_id,
                    scenario_name=sc.scenario_name,
                    result=res,
                )
            )
        return ScenarioProjectionSet(scenarios=tuple(results))

    def _project_one(
        self,
        spec: FutureCashFlowSpec,
        assumptions: ProjectionAssumptions,
        *,
        perspective_party: PartyReference | str | None,
    ) -> ProjectedCashFlowItem | None:
        ctx = SpecContext.build(spec, assumptions, perspective_party)
        return _PROJECTORS[spec.method](ctx)


_PROJECTORS: Mapping[ProjectionMethod, Callable[[SpecContext], ProjectedCashFlowItem | None]] = {
    ProjectionMethod.DETERMINISTIC: project_deterministic,
    ProjectionMethod.SYMBOLIC: project_symbolic,
    ProjectionMethod.PARTIAL: project_partial,
    ProjectionMethod.CONDITIONAL: project_conditional,
    ProjectionMethod.INPUT_BASED: project_from_inputs,
    ProjectionMethod.SCENARIO_BASED: project_scenario_based,
}
assert set(_PROJECTORS) == set(ProjectionMethod), "every ProjectionMethod needs a projector"


_PROJ_PROTO_CHECK: CashFlowProjector = CashFlowProjectionEngine()

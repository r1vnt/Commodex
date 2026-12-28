"""The swap resolution engine.

Named steps run in dependency order, as in the futures engine, and any step
can be replaced (:meth:`SwapResolutionEngine.with_step`):

1. ``terms``: the version in force at the cutoff;
2. ``elections``: elections sorted under the swap's rights and the accepted
   ones applied. An extension or cancellation moves the termination date, so
   this runs before the schedules; elected volumes reach the quantities;
3. ``schedules``: periods, fixing windows and payment dates for each leg;
4. ``quantities``: scheduled, rate-based, supplied or elected volumes;
5. ``features``: the automatic price features (bounds, participation);
6. ``pricing``: fixings, fallbacks and common pricing;
7. ``amounts``: one gross amount for each leg and period, with averages, conversion and rounding;
8. ``netting``: groups by payment date, currency, parties and agreement;
9. ``outputs``: contract state, lifecycle events, obligations, cash flows and exposures.

Records come from :class:`SwapResolutionInputs` first and otherwise from the
context's providers, asked as of the knowledge cutoff. Each step records its
own status, so a swap with a future floating price still shows a resolved
schedule, a known differential and a known volume.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...base.parties import PartyRole
from ..base import SwapInstrument, SwapTrade
from ..context import MissingDataPolicy, SwapContext
from ..exceptions import SwapResolutionError, SwapValidationError
from ..legs.base import LegInputs
from ..lifecycle.amendments import SwapVersionHistory
from ..pricing.disruption import (
    BenchmarkCessation,
    FallbackTerms,
    MethodChange,
    PublishedFixing,
)
from ..pricing.futures_based import PinnedSchedule
from ..requirements import RequirementKind, SwapRequirement, requirements_for
from ..results.diagnostics import ComponentStatus, Diagnostic, Severity
from ..results.resolved_swap import ResolvedSwap
from ..settlement.determination import PaymentRecord
from ..settlement.termination import CloseoutAmount
from .pricing import (
    FeatureElection,
    resolve_elections,
    resolve_features,
    resolve_pricing,
)
from .quantities import resolve_quantities
from .schedules import resolve_schedules, resolve_terms
from .settlement import Outputs, generate_outputs, resolve_amounts, resolve_netting

__all__ = [
    "DEFAULT_STEPS",
    "ResolutionState",
    "ResolutionStep",
    "SwapResolutionEngine",
    "SwapResolutionInputs",
    "gather_inputs",
    "resolve_swap",
    "unmet_requirements",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapResolutionInputs:
    """Records supplied to one resolution. Everything is optional: missing records leave parts unresolved.

    ``market`` carries fixings, weights, FX rates and calendars; ``published``
    carries raw publication records resolved under ``fallback_terms`` (per
    benchmark) where ``market`` has no fixings for a benchmark.
    ``perspective`` is the role exposures are reported for. ``pinned``
    (keyed by leg and period id) and ``agent_determinations`` (keyed by
    benchmark, then day) take priority over their providers.
    ``termination_amount`` is the supplied closeout value paid when
    ``terminated_on`` is set; ``collateral_records`` are carried through to
    the result unchanged.

    ``hourly_prices`` (benchmark id to a price for each aware hour start)
    settle a power sector swap hour by hour when the resolved item is its
    sector wrapper; ``hourly_volumes`` are the metered or nominated volumes
    for each hour (a VPPA's metered output, or a base or peak swap's volume
    when its legs do not state an hourly rate).

    ``contract_prices`` are each listed contract's own published prices,
    keyed by its fixing key (``"instrument_id:daily_settlement"``). A period
    with a pinned futures schedule takes its fixings from the contract pinned
    on each day, from here first and then from the fixing provider (asked by
    that key). Market fixings already supplied for the benchmark win.

    ``cessations``, ``method_changes`` and ``dealer_quotes`` (benchmark id,
    then day) are the supplied events and quotes the fallback sequence reads
    when a benchmark's fixings are resolved from ``published`` records.
    """

    history: SwapVersionHistory | None = None
    trade: SwapTrade | None = None
    market: LegInputs | None = None
    published: Sequence[PublishedFixing] = ()
    fallback_terms: Mapping[str, FallbackTerms] = field(default_factory=dict)
    volumes: Mapping[str, object] = field(default_factory=dict)
    expected_volumes: Mapping[str, object] = field(default_factory=dict)
    elections: Sequence[FeatureElection] = ()
    payments: Sequence[PaymentRecord] = ()
    corrections: Sequence = ()
    pinned: Mapping[tuple[str, str], PinnedSchedule] = field(default_factory=dict)
    netting_convention: Any = None
    perspective: PartyRole | None = None
    terminated_on: date | None = None
    termination_amount: CloseoutAmount | None = None
    agent_determinations: Mapping[str, Mapping[date, Decimal]] = field(default_factory=dict)
    collateral_records: Sequence = ()
    hourly_prices: Mapping[str, Mapping[datetime, Decimal]] = field(default_factory=dict)
    hourly_volumes: Any = None
    contract_prices: Mapping[str, Mapping[date, Decimal]] = field(default_factory=dict)
    cessations: Sequence[BenchmarkCessation] = ()
    method_changes: Sequence[MethodChange] = ()
    dealer_quotes: Mapping[str, Mapping[date, Sequence[Decimal]]] = field(default_factory=dict)
    # A physical exchange (``resolution.physical``): records that its deliveries and payments were met, and the
    # party for each role. A swap takes its parties from its trade instead.
    exchange_records: Sequence[Any] = ()
    parties: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        for name in ("published", "elections", "payments", "corrections", "collateral_records", "cessations",
                     "method_changes", "exchange_records"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        for name in ("fallback_terms", "volumes", "expected_volumes", "pinned", "agent_determinations",
                     "hourly_prices", "contract_prices", "dealer_quotes", "parties"):
            object.__setattr__(self, name, MappingProxyType(dict(getattr(self, name))))
        if self.perspective is not None:
            object.__setattr__(self, "perspective", PartyRole(self.perspective))


@dataclass(slots=True)
class ResolutionState:
    """Working state of one resolution: steps read earlier results by name and add their own."""

    instrument: SwapInstrument
    context: SwapContext
    inputs: SwapResolutionInputs
    results: dict[str, Any] = field(default_factory=dict)
    statuses: dict[str, ComponentStatus] = field(default_factory=dict)
    diagnostics: list[Diagnostic] = field(default_factory=list)
    sector: Any = None  # the sector wrapper resolved, when one was given; it may settle legs its own way

    @property
    def as_of(self) -> datetime:
        return self.context.effective_at

    @property
    def known_at(self) -> datetime:
        return self.context.cutoff

    def diagnose(self, step: str, code: str, message: str, severity: Severity = Severity.INFO, *,
                 leg_id: str | None = None, period_id: str | None = None) -> None:
        self.diagnostics.append(Diagnostic(step=step, code=code, message=message, severity=severity, leg_id=leg_id,
                                           period_id=period_id))

    def __getattr__(self, name):
        results = object.__getattribute__(self, "results")
        if name in results:
            return results[name]
        raise AttributeError(name)


@dataclass(frozen=True, slots=True)
class ResolutionStep:
    name: str
    run: Callable[[ResolutionState], Any]
    depends_on: tuple[str, ...] = ()


DEFAULT_STEPS = (
    ResolutionStep("terms", resolve_terms),
    ResolutionStep("elections", resolve_elections, ("terms",)),
    ResolutionStep("schedules", resolve_schedules, ("terms", "elections")),
    ResolutionStep("quantities", resolve_quantities, ("schedules", "elections")),
    ResolutionStep("features", resolve_features, ("quantities",)),
    ResolutionStep("pricing", resolve_pricing, ("schedules", "quantities", "features")),
    ResolutionStep("amounts", resolve_amounts, ("pricing",)),
    ResolutionStep("netting", resolve_netting, ("amounts",)),
    ResolutionStep("outputs", generate_outputs, ("amounts", "netting", "elections", "features")),
)


def gather_inputs(instrument: SwapInstrument, context: SwapContext,
                  inputs: SwapResolutionInputs | None = None) -> SwapResolutionInputs:
    """``inputs`` completed from the context's providers, asked as of the cutoff. Supplied records always win."""
    inputs = inputs or SwapResolutionInputs()
    iid, known_at = str(instrument.instrument_id), context.cutoff
    found: dict[str, Any] = {}
    if inputs.history is None and context.history_provider is not None:
        history = context.history_provider.version_history(iid, known_at=known_at)
        if history is not None:
            found["history"] = history
    if not inputs.payments and context.payment_provider is not None:
        found["payments"] = tuple(p for p in context.payment_provider.payments(iid, known_at=known_at))
    if not inputs.elections and context.election_provider is not None:
        elections = context.election_provider.get_elections(instrument, context=context) or ()
        found["elections"] = tuple(e for e in elections if getattr(e, "made_at", known_at) <= known_at)
    if inputs.termination_amount is None and context.termination_amount_provider is not None:
        amount = context.termination_amount_provider.termination_amount(iid, known_at=known_at)
        if amount is not None:
            found["termination_amount"] = amount
    if not inputs.collateral_records and context.collateral_record_provider is not None:
        found["collateral_records"] = tuple(context.collateral_record_provider.collateral_records(
            iid, known_at=known_at))
    return replace(inputs, **found) if found else inputs


def _order(steps: Iterable[ResolutionStep]) -> tuple[ResolutionStep, ...]:
    by_name: dict[str, ResolutionStep] = {}
    for step in steps:
        if step.name in by_name:
            raise SwapValidationError(f"Duplicate resolution step {step.name}")
        by_name[step.name] = step
    for step in by_name.values():
        if unknown := [d for d in step.depends_on if d not in by_name]:
            raise SwapValidationError(f"Step {step.name} depends on unknown steps {unknown}")
    ordered, done, visiting = [], set(), set()

    def visit(name, path):
        if name in done:
            return
        if name in visiting:
            raise SwapValidationError(f"Resolution steps form a cycle: {' -> '.join((*path, name))}")
        visiting.add(name)
        for dependency in by_name[name].depends_on:
            visit(dependency, (*path, name))
        visiting.discard(name)
        done.add(name)
        ordered.append(by_name[name])

    for name in by_name:
        visit(name, ())
    return tuple(ordered)


def _status_of(result) -> ComponentStatus:
    if result is None:
        return ComponentStatus.NOT_APPLICABLE
    status = getattr(result, "status", None)
    return status if isinstance(status, ComponentStatus) else ComponentStatus.RESOLVED


def unmet_requirements(state: ResolutionState) -> tuple[SwapRequirement, ...]:
    """The swap's requirements not met by what is known at the cutoff, in requirement order."""
    instrument = state.terms.instrument
    periods = {(p.leg_id, p.period_id): p for p in state.amounts.periods}
    elected = {str(e.feature_id) for e in (state.elections.elections if state.elections is not None else ())}
    unmet = []
    for item in requirements_for(instrument, calendar=state.context.calendar).items:
        period = periods.get((str(item.leg_id), str(item.period_id))) if item.leg_id is not None else None
        if item.kind in (RequirementKind.FIXING, RequirementKind.RATE):
            met = period is not None and (period.resolved or (
                item.key in period.known_fixings and item.key not in period.missing_fixings))
        elif item.kind is RequirementKind.VOLUME:
            met = period is not None and period.quantity is not None and \
                period.quantity_basis.value == "actual"
        elif item.kind is RequirementKind.FX:
            met = period is not None and period.amount is not None and period.amount.fx_rate is not None
        elif item.kind is RequirementKind.ELECTION:
            met = item.key in elected
        else:
            met = False
        if not met:
            unmet.append(item)
    return tuple(unmet)


class SwapResolutionEngine:
    """Resolve a swap at an explicit cutoff."""

    __slots__ = ("_steps",)

    def __init__(self, steps: Iterable[ResolutionStep] = DEFAULT_STEPS):
        self._steps = _order(steps)

    @property
    def step_names(self) -> tuple[str, ...]:
        return tuple(step.name for step in self._steps)

    def with_step(self, step: ResolutionStep) -> SwapResolutionEngine:
        """A new engine with ``step`` added, or replacing the step of the same name."""
        return SwapResolutionEngine((*(s for s in self._steps if s.name != step.name), step))

    def run(self, item, context: SwapContext, inputs: SwapResolutionInputs | None = None, *,
            through: str | None = None) -> ResolutionState:
        """Run the steps in order, stopping after ``through`` (and the steps it depends on) when given.

        ``item`` is a SwapInstrument, a sector wrapper of one, a version history
        or a SwapTrade; a trade supplies the parties when ``inputs`` names none.
        """
        inputs = inputs or SwapResolutionInputs()
        if isinstance(item, SwapTrade):
            if inputs.trade is not None and inputs.trade.trade_id != item.trade_id:
                raise SwapValidationError(f"Resolving trade {item.trade_id} with inputs for {inputs.trade.trade_id}")
            inputs = replace(inputs, trade=item)
            item = item.instrument
        if isinstance(item, SwapVersionHistory):
            inputs = replace(inputs, history=item)
            item = item.versions[0].instrument
        sector = None if isinstance(item, SwapInstrument) else item
        instrument = item if isinstance(item, SwapInstrument) else getattr(item, "swap", None)
        if not isinstance(instrument, SwapInstrument):
            raise SwapValidationError(f"Cannot resolve {type(item).__name__}; expected a swap or a swap trade")
        if not isinstance(context, SwapContext):
            raise SwapValidationError("Resolution needs a SwapContext")
        steps = self._steps
        if through is not None:
            by_name = {s.name: s for s in steps}
            if through not in by_name:
                raise SwapValidationError(f"Unknown resolution step {through}")
            needed, stack = set(), [through]
            while stack:
                name = stack.pop()
                if name not in needed:
                    needed.add(name)
                    stack.extend(by_name[name].depends_on)
            steps = tuple(s for s in steps if s.name in needed)
        state = ResolutionState(instrument=instrument, context=context,
                                inputs=gather_inputs(instrument, context, inputs), sector=sector)
        for step in steps:
            result = step.run(state)
            state.results[step.name] = result
            if step.name != "outputs":
                state.statuses[step.name] = _status_of(result)
        return state

    def resolve(self, item, context: SwapContext, inputs: SwapResolutionInputs | None = None) -> ResolvedSwap:
        """``item`` (a swap, a sector wrapper, a version history or a SwapTrade) at the context's cutoff."""
        return self.finish(self.run(item, context, inputs))

    def finish(self, state: ResolutionState) -> ResolvedSwap:
        """The ``ResolvedSwap`` of a full run, applying the missing-data policy."""
        instrument, context = state.instrument, state.context
        unmet = unmet_requirements(state) if "amounts" in state.results else ()
        if context.missing_data_policy is MissingDataPolicy.FAIL:
            day = state.as_of.date()
            due = [f"{r.key}@{r.period_id}" for r in unmet if r.needed_by is not None and r.needed_by <= day]
            broken = [n for n, s in state.statuses.items() if s is ComponentStatus.UNRESOLVED]
            if due or broken:
                raise SwapResolutionError(f"{instrument.instrument_id} is unresolved at {state.as_of.isoformat()}: "
                                          f"requirements {due or 'met'}; components {broken or 'resolved'}")
        outputs: Outputs | None = state.results.get("outputs")
        terms = state.terms
        return ResolvedSwap(
            instrument_id=str(terms.instrument.instrument_id), source_version=terms.version, as_of=state.as_of,
            known_at=state.known_at, contract_state=outputs.contract_state if outputs else None,
            periods=state.amounts.periods if "amounts" in state.results else (),
            netting_groups=state.netting.results if "netting" in state.results else (),
            obligations=outputs.obligations if outputs else (), cashflows=outputs.cashflows if outputs else (),
            exposures=outputs.exposures if outputs else (),
            lifecycle_events=outputs.lifecycle_events if outputs else (), unresolved_requirements=unmet,
            diagnostics=tuple(state.diagnostics), components=MappingProxyType(dict(state.statuses)),
            perspective=None if state.inputs.perspective is None else state.inputs.perspective.value,
            perspective_party=_perspective_party(state.inputs),
            collateral_records=outputs.collateral_records if outputs else (),
            collateral_call=outputs.collateral_call if outputs else None,
            cleared_margin=outputs.cleared_margin if outputs else (),
            policy=context.missing_data_policy.value)


def _perspective_party(inputs: SwapResolutionInputs) -> str | None:
    if inputs.perspective is None or inputs.trade is None:
        return None
    party = inputs.trade.parties.get(inputs.perspective)
    return None if party is None else str(getattr(party, "party_id", party))


def resolve_swap(item, context: SwapContext, inputs: SwapResolutionInputs | None = None):
    """Resolve with the default steps.

    A :class:`..contracts.physical_exchange.PhysicalExchange` has no payment
    legs, so it is resolved by its obligations
    (:func:`.physical.resolve_physical_exchange`) and returns a
    ``ResolvedPhysicalExchange``; anything else returns a ``ResolvedSwap``.
    """
    from ..contracts.physical_exchange import PhysicalExchange

    if isinstance(item, PhysicalExchange):
        from .physical import resolve_physical_exchange

        return resolve_physical_exchange(item, context, inputs)
    return SwapResolutionEngine().resolve(item, context, inputs)

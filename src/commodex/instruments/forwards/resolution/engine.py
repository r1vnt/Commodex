"""Dependency-driven forward resolution (section 22.1).

Resolution runs as a graph of named steps. Each step declares the steps it
depends on and is run once they have run, so pricing can wait on quantity
and quantity can wait on elections and measurements. Every component keeps
its own status: a forward with a future floating price can still report a
fully resolved delivery schedule, a known differential and a known minimum
quantity.

Steps can be added or replaced (for example by a sector package) through
:meth:`ForwardResolutionEngine.with_step`; the graph is checked for unknown
dependencies and cycles before anything runs.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any

from ...base.observations import MissingDataPolicy
from ..context import ElectionDecisions, ForwardContext
from ..contracts.outright import ForwardContract
from ..exceptions import ForwardValidationError, MissingForwardInputError
from ..generation.exposures import generate_exposures
from ..generation.lifecycle import generate_lifecycle
from ..generation.payoffs import payoff_references
from ..references import GradeReference, LocationReference, PartyReference
from ..results.diagnostics import Diagnostic, Requirement, RequirementKind
from ..results.resolved_forward import COMPONENTS, ForwardResolution, ResolvedStructure
from ..structures.multi_leg import ForwardStructure
from .actuals import resolve_actuals
from .dates import resolution_cutoff
from .delivery import resolve_delivery
from .flexibility import resolve_flexibility
from .obligations import resolve_obligations
from .periods import resolve_periods
from .pricing import resolve_pricing
from .quantities import resolve_quantities
from .settlement import resolve_settlement


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolutionInputs:
    """Evidence and decisions supplied to resolution; nothing here is inferred.

    The contract inputs (``observations`` … ``settlement_basis_fixings``) are
    passed unchanged to the contract's own determination. ``buyer`` and
    ``seller`` are needed only to generate obligations and cashflows.
    ``delivered_quantity`` is a supplied measurement; ``schedule`` and
    ``calendar`` shape the monthly delivery allocation. ``delivered_statuses``
    chooses which delivery-record statuses count as delivered (the default
    is listed in :mod:`.actuals`).
    """

    observations: tuple = ()
    conditions: Mapping[str, bool] | None = None
    quantity: Any = None
    delivery_date: date | None = None
    location: LocationReference | None = None
    grade: GradeReference | None = None
    provisional: bool = False
    recognised: Any = None
    fx_fixing: Any = None
    formulas: Any = None
    parameters: Mapping[str, Any] | None = None
    elections: tuple = ()
    basis_fixings: Mapping[str, Any] | None = None
    settlement_elections: tuple = ()
    settlement_basis_fixings: Mapping[str, Any] | None = None
    buyer: PartyReference | None = None
    seller: PartyReference | None = None
    payment_date: date | None = None
    delivered_quantity: Any = None
    schedule: Any = None
    calendar: Any = None
    delivered_statuses: frozenset[str] | None = None

    def __post_init__(self):
        object.__setattr__(self, "observations", tuple(self.observations or ()))
        object.__setattr__(self, "elections", tuple(self.elections or ()))
        object.__setattr__(self, "settlement_elections", tuple(self.settlement_elections or ()))
        if self.payment_date is not None and type(self.payment_date) is not date:
            raise ForwardValidationError("payment_date must be a date")
        if self.delivered_statuses is not None:
            from .actuals import validate_delivered_statuses

            object.__setattr__(self, "delivered_statuses", validate_delivered_statuses(self.delivered_statuses))

    def contract_inputs(self) -> dict:
        return {"observations": self.observations, "conditions": self.conditions, "quantity": self.quantity,
                    "delivery_date": self.delivery_date, "location": self.location, "grade": self.grade,
                    "provisional": self.provisional, "recognised": self.recognised, "fx_fixing": self.fx_fixing,
                    "formulas": self.formulas, "parameters": self.parameters, "elections": self.elections,
                    "basis_fixings": self.basis_fixings, "settlement_elections": self.settlement_elections,
                    "settlement_basis_fixings": self.settlement_basis_fixings}


@dataclass(slots=True)
class ResolutionState:
    """Working state of one resolution; steps read earlier results and write their own."""

    contract: ForwardContract
    context: ForwardContext
    inputs: ResolutionInputs
    cutoff: datetime
    leg_id: str | None = None
    results: dict[str, Any] = field(default_factory=dict)
    diagnostics: list[Diagnostic] = field(default_factory=list)
    fixings: tuple = ()
    observed_fixings: tuple[str, ...] = ()
    elected_quantity: Any = None
    provider_quantity: Any = None
    location: LocationReference | None = None
    grade: GradeReference | None = None

    def __getattr__(self, name):
        # Earlier step results by name (``state.pricing``, ``state.determination``…).
        results = object.__getattribute__(self, "results")
        if name in results:
            return results[name]
        raise AttributeError(name)


@dataclass(frozen=True, slots=True)
class ResolutionStep:
    name: str
    run: Callable[[ResolutionState], Any]
    depends_on: tuple[str, ...] = ()


def _determine(state: ResolutionState):
    inputs = state.inputs.contract_inputs()
    if inputs["quantity"] is None and state.provider_quantity is not None:
        inputs["quantity"] = state.provider_quantity
    return state.contract.resolve(state.context, **inputs)


DEFAULT_STEPS = (
    ResolutionStep("periods", resolve_periods),
    ResolutionStep("actuals", resolve_actuals, ("periods",)),
    ResolutionStep("flexibility", resolve_flexibility, ("periods", "actuals")),
    ResolutionStep("quantities", resolve_quantities, ("flexibility", "actuals")),
    ResolutionStep("determination", _determine, ("quantities", "flexibility")),
    ResolutionStep("pricing", resolve_pricing, ("determination", "flexibility")),
    ResolutionStep("delivery", resolve_delivery, ("periods", "flexibility", "quantities")),
    ResolutionStep("settlement", resolve_settlement, ("determination", "periods")),
    ResolutionStep("obligations", resolve_obligations, ("settlement", "delivery")),
    ResolutionStep("lifecycle", generate_lifecycle, ("periods", "pricing", "settlement")),
    ResolutionStep("exposures", generate_exposures, ("pricing", "quantities")),
)


def _order(steps: Iterable[ResolutionStep]) -> tuple[ResolutionStep, ...]:
    by_name = {}
    for step in steps:
        if step.name in by_name:
            raise ForwardValidationError(f"Duplicate resolution step {step.name}")
        by_name[step.name] = step
    for step in by_name.values():
        if unknown := [d for d in step.depends_on if d not in by_name]:
            raise ForwardValidationError(f"Step {step.name} depends on unknown steps {unknown}")
    ordered, done, visiting = [], set(), set()

    def visit(name, path):
        if name in done:
            return
        if name in visiting:
            raise ForwardValidationError(f"Resolution steps form a cycle: {' -> '.join((*path, name))}")
        visiting.add(name)
        for dependency in by_name[name].depends_on:
            visit(dependency, (*path, name))
        visiting.discard(name)
        done.add(name)
        ordered.append(by_name[name])

    for name in by_name:
        visit(name, ())
    return tuple(ordered)


def _unwrap(item):
    if isinstance(item, ForwardContract):
        return item
    contract = getattr(item, "contract", None)
    if isinstance(contract, ForwardContract):
        return contract
    raise ForwardValidationError(f"Cannot resolve {type(item).__name__}; expected a forward contract")


class ForwardResolutionEngine:
    """Resolve forward contracts, sector wrappers and structures at an explicit cutoff."""

    __slots__ = ("_steps",)

    def __init__(self, steps: Iterable[ResolutionStep] = DEFAULT_STEPS):
        self._steps = _order(steps)

    @property
    def step_names(self) -> tuple[str, ...]:
        return tuple(step.name for step in self._steps)

    def with_step(self, step: ResolutionStep) -> ForwardResolutionEngine:
        """A new engine with ``step`` added, or replacing the step of the same name."""
        steps = [s for s in self._steps if s.name != step.name]
        return ForwardResolutionEngine((*steps, step))

    def resolve(self, item, context: ForwardContext, inputs: ResolutionInputs | None = None,
                *, leg_inputs: Mapping[str, ResolutionInputs] | None = None):
        """A :class:`ForwardResolution`, or a :class:`ResolvedStructure` for a structure.

        For a structure each live leg resolves with its own inputs from
        ``leg_inputs`` (falling back to ``inputs``) and its own parties.
        """
        if isinstance(item, ForwardStructure):
            return self._resolve_structure(item, context, inputs, leg_inputs or {})
        return self.resolve_contract(_unwrap(item), context, inputs)

    def resolve_contract(self, contract: ForwardContract, context: ForwardContext,
                         inputs: ResolutionInputs | None = None, *, leg_id: str | None = None) -> ForwardResolution:
        inputs = inputs or ResolutionInputs()
        if not isinstance(inputs, ResolutionInputs):
            raise ForwardValidationError("Expected resolution inputs")
        cutoff = resolution_cutoff(context)
        inputs, provided = _provider_elections(contract, context, inputs)
        state = ResolutionState(contract=contract, context=context, inputs=inputs, cutoff=cutoff, leg_id=leg_id,
                                fixings=contract.get_fixings())
        if provided:
            state.diagnostics.append(Diagnostic(code="elections_from_provider", component="flexibility",
                                                leg_id=leg_id, message="Elections supplied by the election provider: "
                                                + ", ".join(provided)))
        for step in self._steps:
            state.results[step.name] = step.run(state)
        return _apply_missing_data_policy(self._assemble(state), context.missing_data_policy)

    def _assemble(self, state: ResolutionState) -> ForwardResolution:
        results = state.results
        requirements: list[Requirement] = []
        seen = set()
        for name in COMPONENTS:
            for requirement in getattr(results[name], "requirements", ()):
                key = (requirement.requirement_id, requirement.leg_id)
                if key not in seen:
                    seen.add(key)
                    requirements.append(requirement)
        obligations, cashflows = results["obligations"]
        determination = results["determination"]
        instrument = state.contract.instrument
        return ForwardResolution(
            instrument_id=instrument.instrument_id, source_version=str(instrument.version), as_of=state.cutoff,
            periods=results["periods"], flexibility=results["flexibility"], quantities=results["quantities"],
            pricing=results["pricing"], delivery=results["delivery"], settlement=results["settlement"],
            lifecycle=results["lifecycle"], obligations=obligations, cashflows=cashflows,
            exposures=results["exposures"], unresolved_requirements=tuple(requirements),
            diagnostics=tuple(state.diagnostics), leg_id=state.leg_id, active=determination.active,
            payoff_references=payoff_references(state.contract), contract=state.contract,
        )

    def _resolve_structure(self, structure, context, inputs, leg_inputs) -> ResolvedStructure:
        if unknown := set(leg_inputs) - {leg.leg_id for leg in structure.legs}:
            raise ForwardValidationError(f"Inputs for unknown legs {sorted(unknown)}")
        legs, diagnostics = [], []
        for leg in structure.legs:
            if leg.terminated:
                diagnostics.append(Diagnostic(code="leg_terminated", component="structure", leg_id=leg.leg_id,
                                              message=f"Leg {leg.leg_id} is terminated and was not resolved"))
                continue
            base = leg_inputs.get(leg.leg_id, inputs) or ResolutionInputs()
            own = ResolutionInputs(**{**{f: getattr(base, f) for f in base.__dataclass_fields__},
                                      "buyer": leg.buyer, "seller": leg.seller})
            legs.append(self.resolve_contract(_unwrap(leg.contract), context, own, leg_id=leg.leg_id))
        return ResolvedStructure(structure_id=structure.structure_id, revision=structure.revision,
                                 as_of=resolution_cutoff(context), legs=tuple(legs), diagnostics=tuple(diagnostics))


def _provider_elections(contract, context, inputs) -> tuple[ResolutionInputs, tuple[str, ...]]:
    """Fill elections the inputs leave open from the context's election provider; explicit inputs win."""
    provider = context.election_provider
    if provider is None:
        return inputs, ()
    decisions = provider.get_elections(contract.instrument, context=context)
    if decisions is None:
        return inputs, ()
    if not isinstance(decisions, ElectionDecisions):
        raise ForwardValidationError("The election provider must return ElectionDecisions")
    changes = {}
    for field_name, value in (("quantity", decisions.quantity), ("delivery_date", decisions.delivery_date),
                              ("location", decisions.location), ("grade", decisions.grade),
                              ("elections", decisions.price_elections),
                              ("settlement_elections", decisions.settlement_elections)):
        if value not in (None, ()) and getattr(inputs, field_name) in (None, ()):
            changes[field_name] = value
    return (replace(inputs, **changes) if changes else inputs), tuple(changes)


_DATA_KINDS = (RequirementKind.OBSERVATION, RequirementKind.FX_FIXING, RequirementKind.MEASUREMENT)


def _apply_missing_data_policy(resolution: ForwardResolution, policy: MissingDataPolicy) -> ForwardResolution:
    """``FAIL`` raises when data is missing; ``DEFER`` leaves it open.

    Fallback, provisional and carry-forward treatments are contractual: they
    run inside price resolution from the fixing's own fallback terms. The
    policy is noted, and anything still missing stays unresolved.
    """
    missing = [r for r in resolution.unresolved_requirements if r.kind in _DATA_KINDS]
    if not missing or policy is MissingDataPolicy.DEFER:
        return resolution
    names = ", ".join(r.requirement_id for r in missing)
    if policy is MissingDataPolicy.FAIL:
        raise MissingForwardInputError(f"Missing data under a fail policy: {names}")
    note = Diagnostic(code="missing_data_policy", component="pricing", leg_id=resolution.leg_id,
                      message=f"Policy {policy.value} applies only through contractual fallback terms; "
                              f"still missing: {names}")
    return replace(resolution, diagnostics=(*resolution.diagnostics, note))


_DEFAULT = ForwardResolutionEngine()


def resolve_forward(item, context: ForwardContext, inputs: ResolutionInputs | None = None, **leg_options):
    """Resolve with the default engine; see :meth:`ForwardResolutionEngine.resolve`."""
    return _DEFAULT.resolve(item, context, inputs, **leg_options)


__all__ = ["DEFAULT_STEPS", "ForwardResolutionEngine", "ResolutionInputs", "ResolutionState", "ResolutionStep",
           "resolve_forward"]

"""The futures resolution engine.

Steps run in dependency order, as in the forward resolution engine:

1. ``contract``: specification, dates, economics and listing status;
2. ``holding``: trades, corrections, transfers and assignments;
3. ``settlement``: prices, chain, corrections and variation;
4. ``margin``: supplied requirements, balances and calls;
5. ``expiry``: the holding's outcome;
6. ``delivery``: tenders, assignment, adjustments and invoice;
7. ``outputs``: lifecycle events, obligations, cash flows and exposures.

Two further steps run when their records are supplied: ``limits`` (the
holding against supplied position limits) and ``reconciliation`` (the
derived chain against clearing statements).

Records come from ``FuturesResolutionInputs`` first and otherwise from the
context's providers, asked as of the knowledge cutoff.

An instrument with no holding still resolves; the holding-dependent steps
are then not applicable. Each step records its own status, so components
resolve independently. ``FuturesContext.effective_at`` is the time
evaluated and ``FuturesContext.as_of`` the knowledge cutoff.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from types import MappingProxyType
from typing import Any

from ...cashflows.references import PartyReference
from ..base import FuturesHolding, FuturesInstrument
from ..context import FuturesContext, MissingDataPolicy
from ..delivery.handoff import DeliveryCase
from ..exceptions import FuturesResolutionError, FuturesValidationError
from ..exposure.contracts import position_exposures
from ..exposure.delivery import delivery_exposures
from ..margin.account import MarginAccount
from ..margin.calls import CallPolicy
from ..margin.requirements import MarginRequirementBook
from ..positions.ledger import PositionLedger
from ..positions.limits import AggregationGroup, LimitExemption, PositionLimitLevel
from ..requirements import FuturesRequirement, requirements_for
from ..results.diagnostics import ComponentStatus, Diagnostic, Severity
from ..results.resolved_future import ResolvedFuture
from ..settlement.chain import ChainSession
from ..settlement.final import FinalPrice, FinalPriceStatus
from ..settlement.intraday import IntradayCall
from ..settlement.prices import SettlementPriceBook
from .contract import resolve_contract
from .delivery import resolve_delivery
from .expiry import known_final_price, resolve_expiry
from .limits import resolve_limits
from .observations import average_final_from_observations
from .positions import resolve_holding
from .reconciliation import ClearingStatement, resolve_reconciliation
from .settlement import resolve_margin, resolve_settlement

__all__ = [
    "DEFAULT_STEPS",
    "FuturesResolutionEngine",
    "FuturesResolutionInputs",
    "Outputs",
    "ResolutionState",
    "ResolutionStep",
    "gather_inputs",
    "resolve_accounts",
    "resolve_future",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesResolutionInputs:
    """Records supplied to one resolution. Everything is optional: missing records leave parts unresolved."""

    account_id: str | None = None
    holder: PartyReference | None = None
    clearing_house: PartyReference | None = None
    ledger: PositionLedger | None = None
    prices: SettlementPriceBook | None = None
    sessions: Sequence[ChainSession] = ()
    chain_start: datetime | None = None
    initial_price: object | None = None
    intraday_calls: Sequence[IntradayCall] = ()
    margin_account: MarginAccount | None = None
    margin_requirements: MarginRequirementBook | None = None
    call_policy: CallPolicy | None = None
    final_price: FinalPrice | None = None
    delivery_cases: Sequence[DeliveryCase] = ()
    chain_entry: object | None = None  # listing.chain.ChainEntry, for the listing record's status
    statements: Sequence[ClearingStatement] = ()
    limit_levels: Sequence[PositionLimitLevel] = ()
    limit_exemptions: Sequence[LimitExemption] = ()
    limit_rule_versions: Mapping[str, str] | None = None
    limit_groups: Sequence[AggregationGroup] = ()  # supplied aggregation; never inferred
    related_holdings: Sequence[FuturesHolding] = ()  # holdings in other contracts a limit or group covers

    def __post_init__(self):
        for name in ("sessions", "intraday_calls", "delivery_cases", "statements", "limit_levels",
                     "limit_exemptions", "limit_groups", "related_holdings"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if self.limit_rule_versions is not None:
            object.__setattr__(self, "limit_rule_versions", MappingProxyType(dict(self.limit_rule_versions)))


@dataclass(slots=True)
class ResolutionState:
    """Working state of one resolution: steps read earlier results by name and add their own."""

    instrument: FuturesInstrument
    context: FuturesContext
    inputs: FuturesResolutionInputs
    results: dict[str, Any] = field(default_factory=dict)
    statuses: dict[str, ComponentStatus] = field(default_factory=dict)
    diagnostics: list[Diagnostic] = field(default_factory=list)

    @property
    def as_of(self) -> datetime:
        return self.context.effective_at

    @property
    def known_at(self) -> datetime:
        return self.context.cutoff

    def diagnose(self, step: str, code: str, message: str, severity: Severity = Severity.INFO) -> None:
        self.diagnostics.append(Diagnostic(step=step, code=code, message=message, severity=severity))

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


@dataclass(frozen=True, slots=True, kw_only=True)
class Outputs:
    lifecycle_events: tuple
    obligations: tuple
    cashflows: tuple
    exposures: tuple


def generate_outputs(state: ResolutionState) -> Outputs:
    delivery = state.delivery
    handoff = delivery.handoff if delivery is not None else None
    exposures = position_exposures(state.holding) if state.holding is not None else ()
    if delivery is not None and delivery.cases:
        exposures = (*exposures, *(e for e in delivery_exposures(delivery.cases, as_of=state.as_of)
                                   if state.inputs.account_id is None or e.account_id == str(state.inputs.account_id)))
    return Outputs(lifecycle_events=state.contract.events,
                   obligations=handoff.obligations if handoff is not None else (),
                   cashflows=(*state.settlement.cashflows, *(handoff.cashflows if handoff is not None else ())),
                   exposures=tuple(exposures))


DEFAULT_STEPS = (
    ResolutionStep("contract", resolve_contract),
    ResolutionStep("holding", resolve_holding, ("contract",)),
    ResolutionStep("settlement", resolve_settlement, ("contract", "holding")),
    ResolutionStep("margin", resolve_margin, ("holding",)),
    ResolutionStep("expiry", resolve_expiry, ("contract", "holding", "settlement")),
    ResolutionStep("delivery", resolve_delivery, ("holding", "expiry")),
    ResolutionStep("limits", resolve_limits, ("holding",)),
    ResolutionStep("reconciliation", resolve_reconciliation, ("settlement",)),
    ResolutionStep("outputs", generate_outputs, ("contract", "holding", "settlement", "delivery")),
)


def _ask(provider, method, *args, **kwargs):
    return getattr(provider, method)(*args, **kwargs) if provider is not None else None


def gather_inputs(instrument: FuturesInstrument, context: FuturesContext,
                  inputs: FuturesResolutionInputs | None = None) -> FuturesResolutionInputs:
    """``inputs`` completed from the context's providers, asked as of the cutoff.

    A record supplied directly always wins; a provider is asked only for
    what is missing. Providers must not return records received after the
    cutoff; anything they do return is still filtered by its own times.
    """
    inputs = inputs or FuturesResolutionInputs()
    iid, known_at, day = str(instrument.instrument_id), context.cutoff, context.effective_at.date()
    account = None if inputs.account_id is None else str(inputs.account_id)
    found: dict[str, Any] = {}
    if inputs.prices is None and (book := _ask(context.settlement_price_provider, "settlement_prices", iid,
                                               known_at=known_at)) is not None:
        found["prices"] = book
    if inputs.final_price is None and (final := _ask(context.settlement_price_provider, "final_price", iid,
                                                     known_at=known_at)) is not None:
        found["final_price"] = final
    if inputs.final_price is None and "final_price" not in found and context.observation_provider is not None \
            and (average := average_final_from_observations(instrument, context)) is not None:
        found["final_price"] = average  # an estimate until every fixing is observed
    if inputs.ledger is None and (ledger := _ask(context.trade_provider, "position_ledger", iid,
                                                 known_at=known_at)) is not None:
        found["ledger"] = ledger
    if inputs.chain_entry is None and context.chain_provider is not None:
        entries = context.chain_provider.listed_contracts(str(instrument.product_id), known_at=known_at)
        match = [e for e in entries if str(e.instrument.instrument_id) == iid]
        if match:
            found["chain_entry"] = match[0]
    if not inputs.delivery_cases and context.delivery_assignment_provider is not None:
        found["delivery_cases"] = tuple(context.delivery_assignment_provider.delivery_cases(iid, known_at=known_at))
    if account is not None:
        if inputs.margin_requirements is None and (book := _ask(
                context.margin_requirement_provider, "margin_requirements", account, known_at=known_at)) is not None:
            found["margin_requirements"] = book
        if not inputs.statements and context.statement_provider is not None:
            found["statements"] = tuple(context.statement_provider.statements(account, iid, known_at=known_at))
        limits = context.position_limit_provider
        if limits is not None and not inputs.limit_levels:
            found["limit_levels"] = tuple(limits.limit_levels(str(instrument.product_id), on=day,
                                                              known_at=known_at))
            if not inputs.limit_exemptions:
                found["limit_exemptions"] = tuple(limits.exemptions(account, on=day, known_at=known_at))
    return replace(inputs, **found) if found else inputs


def _order(steps: Iterable[ResolutionStep]) -> tuple[ResolutionStep, ...]:
    by_name: dict[str, ResolutionStep] = {}
    for step in steps:
        if step.name in by_name:
            raise FuturesValidationError(f"Duplicate resolution step {step.name}")
        by_name[step.name] = step
    for step in by_name.values():
        if unknown := [d for d in step.depends_on if d not in by_name]:
            raise FuturesValidationError(f"Step {step.name} depends on unknown steps {unknown}")
    ordered, done, visiting = [], set(), set()

    def visit(name, path):
        if name in done:
            return
        if name in visiting:
            raise FuturesValidationError(f"Resolution steps form a cycle: {' -> '.join((*path, name))}")
        visiting.add(name)
        for dependency in by_name[name].depends_on:
            visit(dependency, (*path, name))
        visiting.discard(name)
        done.add(name)
        ordered.append(by_name[name])

    for name in by_name:
        visit(name, ())
    return tuple(ordered)


def _status_of(name: str, result) -> ComponentStatus:
    if result is None:
        return ComponentStatus.NOT_APPLICABLE
    status = getattr(result, "status", None)
    if isinstance(status, ComponentStatus):
        return status
    if name == "expiry":
        return ComponentStatus.RESOLVED if result.is_flat else ComponentStatus.UNRESOLVED
    return ComponentStatus.RESOLVED


def unmet_requirements(state: ResolutionState) -> tuple[FuturesRequirement, ...]:
    """The contract's requirements not met by what is known at the cutoff, in requirement order."""
    instrument, inputs, day = state.instrument, state.inputs, state.as_of.date()
    final = known_final_price(state)
    final_known = final is not None and final.status is FinalPriceStatus.FINAL
    latest = state.settlement.latest_price
    unmet = []
    for item in requirements_for(instrument).items:
        name = item.requirement_id.rsplit(":", 1)[-1]
        if name == "daily_settlement":
            last_session = max((s.session for s in inputs.sessions if s.session <= day), default=None)
            met = latest is not None and (last_session is None or latest.session >= last_session)
        elif name == "clearing_statement":
            met = inputs.account_id is None or inputs.ledger is not None
        elif name in ("final_price", "final_average"):
            met = final_known
        elif item.event_type is not None:
            met = instrument.event_date(item.event_type) is not None
        elif name == "delivery_record":
            delivery = state.delivery
            met = delivery is not None and bool(delivery.cases) and all(
                c.transferred_at is not None and c.transferred_at <= state.as_of for c in delivery.cases)
        else:
            met = False
        if not met:
            unmet.append(item)
    return tuple(unmet)


def _due(item: FuturesRequirement, day: date) -> bool:
    return item.recurring or (item.due is not None and item.due <= day)


class FuturesResolutionEngine:
    """Resolve listed futures, and optionally one account's holding, at an explicit cutoff."""

    __slots__ = ("_steps",)

    def __init__(self, steps: Iterable[ResolutionStep] = DEFAULT_STEPS):
        self._steps = _order(steps)

    @property
    def step_names(self) -> tuple[str, ...]:
        return tuple(step.name for step in self._steps)

    def with_step(self, step: ResolutionStep) -> FuturesResolutionEngine:
        """A new engine with ``step`` added, or replacing the step of the same name."""
        return FuturesResolutionEngine((*(s for s in self._steps if s.name != step.name), step))

    def resolve(self, item, context: FuturesContext, inputs: FuturesResolutionInputs | None = None
                ) -> ResolvedFuture:
        """``item`` (a FuturesInstrument or a sector wrapper of one) at the context's cutoff."""
        instrument = item if isinstance(item, FuturesInstrument) else getattr(item, "contract", None)
        if not isinstance(instrument, FuturesInstrument):
            raise FuturesValidationError(f"Cannot resolve {type(item).__name__}; expected a futures contract")
        if not isinstance(context, FuturesContext):
            raise FuturesValidationError("Resolution needs a FuturesContext")
        state = ResolutionState(instrument=instrument, context=context,
                                inputs=gather_inputs(instrument, context, inputs))
        for step in self._steps:
            result = step.run(state)
            state.results[step.name] = result
            if step.name != "outputs":
                status = _status_of(step.name, result)
                if status is ComponentStatus.NOT_APPLICABLE and any(
                        d.step == step.name and d.severity is Severity.UNRESOLVED for d in state.diagnostics):
                    status = ComponentStatus.UNRESOLVED  # the step applied but could not be evaluated
                state.statuses[step.name] = status
        unmet = unmet_requirements(state) if "settlement" in state.results else ()
        if context.missing_data_policy is MissingDataPolicy.FAIL:
            due = [r.requirement_id for r in unmet if _due(r, state.as_of.date())]
            broken = [n for n, s in state.statuses.items() if s is ComponentStatus.UNRESOLVED]
            if due or broken:
                raise FuturesResolutionError(f"{instrument.instrument_id} is unresolved at {state.as_of.isoformat()}: "
                                             f"requirements {due or 'met'}; components {broken or 'resolved'}")
        outputs: Outputs | None = state.results.get("outputs")
        version = instrument.version
        return ResolvedFuture(
            instrument_id=str(instrument.instrument_id),
            source_version=getattr(version, "value", version), as_of=state.as_of, known_at=state.known_at,
            listing_status=state.contract.listing_status, holding=state.results.get("holding"),
            settlement=state.settlement, margin=state.results.get("margin"), expiry=state.results.get("expiry"),
            delivery=state.results.get("delivery"), limits=state.results.get("limits"),
            reconciliation=state.results.get("reconciliation"),
            lifecycle_events=outputs.lifecycle_events if outputs else (),
            obligations=outputs.obligations if outputs else (), cashflows=outputs.cashflows if outputs else (),
            exposures=outputs.exposures if outputs else (), components=state.statuses,
            unresolved_requirements=unmet, diagnostics=tuple(state.diagnostics))


    def resolve_accounts(self, item, context: FuturesContext, inputs: FuturesResolutionInputs | None = None, *,
                         accounts: Iterable[str] | None = None,
                         holders: Mapping[str, PartyReference] | None = None) -> Mapping[str, ResolvedFuture]:
        """One resolution per account, in account order.

        ``accounts`` defaults to every account with events in the contract.
        Each account's holder is taken from ``holders``, else a holder party
        named after the account; the clearing house, prices and sessions are
        shared. A margin account belonging to another account is not used.
        """
        instrument = item if isinstance(item, FuturesInstrument) else getattr(item, "contract", None)
        if not isinstance(instrument, FuturesInstrument):
            raise FuturesValidationError(f"Cannot resolve {type(item).__name__}; expected a futures contract")
        base = gather_inputs(instrument, context, replace(inputs or FuturesResolutionInputs(), account_id=None))
        if accounts is None:
            if base.ledger is None:
                raise FuturesValidationError("Resolving every account needs a position ledger or a trade provider")
            accounts = base.ledger.accounts_in(instrument.instrument_id)
        holders = dict(holders or {})
        results = {}
        for account in sorted({str(a) for a in accounts}):
            margin = base.margin_account
            if margin is not None and str(margin.account_id) != account:
                margin = None
            per_account = replace(base, account_id=account, margin_account=margin,
                                  holder=holders.get(account) or PartyReference(party_id=account, role="holder"))
            results[account] = self.resolve(instrument, context, per_account)
        return MappingProxyType(results)


def resolve_future(item, context: FuturesContext, inputs: FuturesResolutionInputs | None = None) -> ResolvedFuture:
    """Resolve with the default steps."""
    return FuturesResolutionEngine().resolve(item, context, inputs)


def resolve_accounts(item, context: FuturesContext, inputs: FuturesResolutionInputs | None = None, *,
                     accounts: Iterable[str] | None = None,
                     holders: Mapping[str, PartyReference] | None = None) -> Mapping[str, ResolvedFuture]:
    """Resolve every account (or the given accounts) with the default steps."""
    return FuturesResolutionEngine().resolve_accounts(item, context, inputs, accounts=accounts, holders=holders)

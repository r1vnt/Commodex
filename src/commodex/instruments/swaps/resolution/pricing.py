"""Steps 4 and 5: feature elections, then the fixings each period prices on.

Elections are supplied records. An election that changes periods, volume
or price takes effect through the amended version it produced (step 1): the
engine checks each election against the swap's features and reports
features still waiting for one, but never infers an exercise.

Fixings come from the supplied market inputs first. For a benchmark with
none supplied, published fixing records (supplied, or from the fixing
provider as of the cutoff) are resolved day by day under the swap's
fallback terms, and each day's decision is kept so a period can show which
fallback step set it and who decided it. Fixings dated after the evaluated
day are dropped.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from types import MappingProxyType

from ...base.observations import MissingDataPolicy
from ..base import SwapInstrument
from ..enums import FeatureKind
from ..features.application import (
    ElectionApplication,
    PriceFeatures,
    apply_elections,
    automatic_features,
)
from ..features.elections import FeatureElection, review_elections
from ..legs.base import LegInputs
from ..pricing.common_pricing import pricing_inputs
from ..pricing.disruption import (
    DisruptionReport,
    FallbackStep,
    FallbackTerms,
    resolve_fixings,
)
from ..results.diagnostics import ComponentStatus, Severity
from ..terms import SwapFeature

__all__ = ["ElectionResult", "FeatureElection", "FeatureResult", "PricingResult", "election_inputs", "feature_inputs",
           "resolve_elections", "resolve_features", "resolve_pricing"]


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectionResult:
    """Elections sorted under the swap's rights, and what the accepted ones changed."""

    elections: tuple[FeatureElection, ...]  # accepted
    outstanding: tuple[SwapFeature, ...]  # rights that need an election and have none (or conflicting ones)
    application: ElectionApplication
    original: SwapInstrument | None = None  # the terms before an extension or cancellation moved them
    status: ComponentStatus = ComponentStatus.RESOLVED


@dataclass(frozen=True, slots=True, kw_only=True)
class FeatureResult:
    """The automatic price features (bounds, participation) applied to each leg."""

    application: PriceFeatures
    status: ComponentStatus = ComponentStatus.RESOLVED


@dataclass(frozen=True, slots=True, kw_only=True)
class PricingResult:
    inputs: LegInputs  # what every leg is evaluated from, common pricing applied
    reports: Mapping[str, DisruptionReport] = field(default_factory=dict)  # benchmark -> fallback decisions
    status: ComponentStatus = ComponentStatus.RESOLVED


def resolve_elections(state) -> ElectionResult | None:
    """Elections sorted under the swap's rights, and the accepted ones applied.

    Invalid, late or conflicting elections are not applied. An accepted
    extension or cancellation moves the termination date, so this step runs
    before the schedules: the ``terms`` result is replaced by the effective
    terms (the original is kept on the result). Elected volumes reach every
    leg through the quantity and pricing inputs. An election that cannot be
    applied is reported as unresolved; nothing is guessed.
    """
    instrument = state.terms.instrument
    if not any(f.needs_election for f in instrument.features):
        return None
    review = review_elections(instrument.features, state.inputs.elections, known_at=state.known_at)
    application = apply_elections(instrument, review.accepted, calendar=state.context.calendar)
    for feature_id, reason in application.refused:
        state.diagnose("elections", "election_not_applied", f"{feature_id} cannot be applied: {reason}",
                       Severity.UNRESOLVED)
    for done in application.applied:
        state.diagnose("elections", "election_applied", f"{done.feature_id} ({done.kind.value}) {done.effect}")
    original = None
    if application.instrument is not instrument:
        original = instrument
        state.results["terms"] = replace(state.terms, instrument=application.instrument)
    for election, reason in review.refused:
        state.diagnose("elections", "election_refused", f"Election under {election.feature_id} {reason}",
                       Severity.WARNING)
    for feature_id, found in review.conflicting:
        state.diagnose("elections", "conflicting_elections", f"{len(found)} elections under {feature_id} "
                       "disagree; none is applied until the parties resolve it", Severity.UNRESOLVED)
    for feature in review.lapsed:
        state.diagnose("elections", "right_lapsed", f"No election under {feature.feature_id} by its deadline; the "
                       "default applies", Severity.INFO)
    pending = review.outstanding + tuple(f for f in instrument.features if str(f.feature_id) in
                                         {fid for fid, _ in review.conflicting})
    return ElectionResult(elections=review.accepted, outstanding=pending, application=application,
                          original=original,
                          status=ComponentStatus.PARTIAL if pending or application.refused
                          else ComponentStatus.RESOLVED)


def resolve_features(state) -> FeatureResult | None:
    """The automatic price features (bounds, participation) for each leg of the effective terms."""
    instrument = state.terms.instrument
    if not any(f.kind in (FeatureKind.BOUNDED, FeatureKind.PARTICIPATION) for f in instrument.features):
        return None
    application = automatic_features(instrument)
    for feature_id, reason in application.refused:
        state.diagnose("features", "feature_not_applied", f"{feature_id} cannot be applied: {reason}",
                       Severity.UNRESOLVED)
    for done in application.applied:
        state.diagnose("features", "feature_applied", f"{done.feature_id} ({done.kind.value}) {done.effect}")
    return FeatureResult(application=application,
                         status=ComponentStatus.PARTIAL if application.refused else ComponentStatus.RESOLVED)


def election_inputs(state, inputs: LegInputs) -> LegInputs:
    """``inputs`` with the volumes accepted elections give later periods."""
    result = state.results.get("elections")
    if result is None or not result.application.quantity_overrides:
        return inputs
    return replace(inputs, quantity_overrides={**inputs.quantity_overrides,
                                               **result.application.quantity_overrides})


def feature_inputs(state, inputs: LegInputs) -> LegInputs:
    """``inputs`` with the elected volumes and the automatic price features."""
    inputs = election_inputs(state, inputs)
    result = state.results.get("features")
    if result is None or not result.application.price_features:
        return inputs
    return replace(inputs, price_features={**inputs.price_features, **result.application.price_features})


def _benchmark_days(state) -> dict[str, tuple[date, date]]:
    spans: dict[str, tuple[date, date]] = {}
    for windows in state.schedules.windows.values():
        for w in windows:
            start, end = spans.get(w.benchmark_id, (w.start, w.end))
            spans[w.benchmark_id] = (min(start, w.start), max(end, w.end))
    return spans


def _agent_determinations(state, benchmark_id: str, days, terms: FallbackTerms) -> dict[date, Decimal]:
    """The calculation agent's prices for ``benchmark_id``: supplied first, then the provider, as of the cutoff.

    Asked only when the fallback sequence in force reaches the calculation agent.
    """
    if FallbackStep.CALCULATION_AGENT not in terms.sequence or not days:
        return {}
    supplied = state.inputs.agent_determinations.get(benchmark_id)
    if supplied is not None:
        return {d: Decimal(str(v)) for d, v in supplied.items()}
    provider = state.context.calculation_agent_provider
    if provider is None:
        return {}
    found = provider.determinations(str(state.terms.instrument.instrument_id), benchmark_id, tuple(days),
                                    known_at=state.known_at) or {}
    return {d: Decimal(str(v)) for d, v in found.items()}


def _contract_prices(state, schedule, day: date) -> dict[str, dict[date, Decimal]]:
    """Each pinned contract's prices known at the cutoff: supplied first, then the fixing provider by fixing key."""
    supplied = state.inputs.contract_prices
    provider = state.context.fixing_provider
    keys = sorted({f.future.fixing_key for f in schedule.fixings if f.future is not None})
    out: dict[str, dict[date, Decimal]] = {}
    for key in keys:
        if key in supplied:
            out[key] = {d: Decimal(str(v)) for d, v in supplied[key].items() if d <= day}
        elif provider is not None:
            latest: dict[date, object] = {}
            records = provider.published_fixings(key, schedule.period_start, min(schedule.period_end, day),
                                                 known_at=state.known_at)
            for r in sorted(records, key=lambda r: (r.day, r.version)):
                if r.received_at <= state.known_at and r.day <= day:
                    latest[r.day] = r
            out[key] = {d: r.value for d, r in latest.items()}
    return out


def _pinned_fixings(state, fixings: dict[str, dict[date, Decimal]], day: date) -> None:
    """Fill each pinned period's benchmark from the contract pinned on each fixing day (never a continuous series)."""
    supplied = state.inputs.market.fixings if state.inputs.market is not None else {}
    for (leg_id, period_id), schedule in sorted(state.schedules.pinned.items()):
        benchmark_id = schedule.rule.benchmark_id
        if benchmark_id in supplied:
            continue  # market fixings supplied for the benchmark win
        series, missing = schedule.series(_contract_prices(state, schedule, day))
        fixings.setdefault(benchmark_id, {}).update({d: v for d, v in series.items() if d <= day})
        due = [m for m in missing if date.fromisoformat(m.rsplit("@", 1)[1]) <= day]
        if due:
            state.diagnose("pricing", "pinned_contract_price_missing", f"{leg_id} {period_id} has no price for "
                           f"{len(due)} pinned day(s), first {due[0]}", Severity.UNRESOLVED, leg_id=leg_id,
                           period_id=period_id)


def resolve_pricing(state) -> PricingResult:
    instrument = state.terms.instrument
    market = state.inputs.market or LegInputs()
    day = state.as_of.date()
    fixings = {b: {d: v for d, v in series.items() if d <= day} for b, series in market.fixings.items()}
    _pinned_fixings(state, fixings, day)
    reports: dict[str, DisruptionReport] = {}
    provider = state.context.fixing_provider
    policy = state.context.missing_data_policy
    for benchmark_id, (start, end) in _benchmark_days(state).items():
        if benchmark_id in fixings:
            continue
        terms = state.inputs.fallback_terms.get(benchmark_id) or FallbackTerms()
        if policy is MissingDataPolicy.FALLBACK and FallbackStep.CALCULATION_AGENT not in terms.sequence:
            agent_role = instrument.conventions.calculation_agent
            if agent_role is None:
                state.diagnose("pricing", "no_calculation_agent", f"The fallback policy cannot hand days of "
                               f"{benchmark_id} to a calculation agent: the swap's conventions name none",
                               Severity.WARNING)
            else:
                terms = replace(terms, sequence=(*terms.sequence, FallbackStep.CALCULATION_AGENT),
                                calculation_agent=agent_role.value)
                state.diagnose("pricing", "policy_fallback", f"The fallback policy hands days of {benchmark_id} "
                               f"that the contract's fallback sequence leaves empty to the calculation agent "
                               f"({agent_role.value})")
        cessations = [c for c in state.inputs.cessations if c.benchmark_id == benchmark_id]
        wanted = {benchmark_id} | {c.replacement_id for c in cessations if c.replacement_id}
        if benchmark_id in terms.alternates:
            wanted.add(terms.alternates[benchmark_id][0])
        records = [r for r in state.inputs.published if r.benchmark_id in wanted]
        if not records and provider is not None:
            records = [r for b in sorted(wanted)
                       for r in provider.published_fixings(b, start, end, known_at=state.known_at)]
        records = [r for r in records if r.received_at <= state.known_at]
        days, _ = market.fixing_days(benchmark_id, start, min(end, day))
        agent = _agent_determinations(state, benchmark_id, days, terms)
        if not records and not agent and not cessations:
            continue
        report = resolve_fixings(benchmark_id, days, records, terms, as_of=state.known_at,
                                 agent_determinations=agent, cessations=cessations,
                                 method_changes=[m for m in state.inputs.method_changes
                                                 if m.benchmark_id == benchmark_id],
                                 dealer_quotes=state.inputs.dealer_quotes.get(benchmark_id))
        reports[benchmark_id] = report
        fixings[benchmark_id] = dict(report.fixings)
        if report.referred_to_agent:
            state.diagnose("pricing", "calculation_agent", f"{benchmark_id} has too many disrupted days; the "
                           "calculation agent must decide", Severity.UNRESOLVED)
    inputs = replace(market, fixings=fixings, volumes={**market.volumes, **state.quantities.volumes})
    inputs = feature_inputs(state, pricing_inputs(instrument, inputs))
    status = ComponentStatus.PARTIAL if any(not r.final for r in reports.values()) else ComponentStatus.RESOLVED
    return PricingResult(inputs=inputs, reports=MappingProxyType(reports), status=status)

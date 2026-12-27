"""Steps 6 to 8: one gross amount per leg period, netting groups, and the outputs.

Every leg evaluates each of its periods alone; netting runs afterwards on
those gross amounts through the swap payment engine, by payment date,
currency, parties and agreement. A group with any unresolved leg makes no
payment and produces no obligation or cash flow.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..enums import AmountStatus, PeriodChange, QuantityKind
from ..exposure.outstanding import OutstandingExposure, outstanding_exposure
from ..exposure.volume import QuantityBasis
from ..lifecycle.amendments import PeriodKey
from ..lifecycle.state import contract_state
from ..results.diagnostics import ComponentStatus, Severity
from ..results.period_result import SwapPeriodResult
from ..results.settlement_result import NettingGroupResult, netting_group_results
from ..settlement.determination import PeriodStatus, determine_periods
from ..settlement.netting import NettingGroup, netting_groups

__all__ = ["AmountsResult", "NettingResult", "Outputs", "generate_outputs", "resolve_amounts", "resolve_netting"]


@dataclass(frozen=True, slots=True, kw_only=True)
class AmountsResult:
    statuses: tuple[PeriodStatus, ...]
    periods: tuple[SwapPeriodResult, ...]
    status: ComponentStatus = ComponentStatus.RESOLVED


@dataclass(frozen=True, slots=True, kw_only=True)
class NettingResult:
    groups: tuple[NettingGroup, ...]
    results: tuple[NettingGroupResult, ...]
    status: ComponentStatus = ComponentStatus.RESOLVED


@dataclass(frozen=True, slots=True, kw_only=True)
class Outputs:
    contract_state: object
    lifecycle_events: tuple
    obligations: tuple
    cashflows: tuple
    exposure: OutstandingExposure | None
    collateral_records: tuple = ()
    collateral_call: object = None  # collateral.bilateral.CollateralCall under bilateral terms
    cleared_margin: tuple = ()  # collateral.cleared.ClearedMarginLine records for the reported perspective

    @property
    def exposures(self) -> tuple:
        e = self.exposure
        return () if e is None else (*e.commodity, *e.currency, *e.fx, *e.credit, *e.net_credit)


def _period_result(state, status: PeriodStatus, *, metered=frozenset(), hourly=frozenset()) -> SwapPeriodResult:
    leg_id, period_id = str(status.leg_id), str(status.period_id)
    period = state.schedules.period(leg_id, period_id)
    leg = state.terms.instrument.leg(leg_id)
    amount = status.amount
    if (leg_id, period_id) in metered:  # settled by the hour on supplied metered volumes: actual, not contracted
        quantity, basis = amount.quantity, QuantityBasis.ACTUAL
    elif (leg_id, period_id) in hourly:  # settled by the hour: the volume of the hours actually delivered
        quantity, basis = amount.quantity, QuantityBasis.CONTRACTED
    else:
        quantity, basis = state.quantities.quantities.get((leg_id, period_id),
                                                          (amount.quantity, QuantityBasis.CONTRACTED))
    known = {o.benchmark_id: tuple(o.used) for o in amount.observations}
    missing = {o.benchmark_id: tuple(o.missing) for o in amount.observations if o.missing}
    fallbacks = []
    for o in amount.observations:
        report = state.pricing.reports.get(o.benchmark_id)
        if report is not None:
            days = set(o.expected)
            fallbacks += [d for d in report.decisions if d.day in days and d.disrupted]
    resolved = amount.status is AmountStatus.RESOLVED
    estimate = amount.status is AmountStatus.PROVISIONAL and state.context.shows_estimates
    return SwapPeriodResult(
        leg_id=leg_id, period_id=period_id, accrual_start=period.accrual_start, accrual_end=period.accrual_end,
        payment_date=status.payment_date, determination_date=status.determination_date, state=status.state,
        fixing_state=status.fixing_state, determination_state=status.determination_state,
        payment_state=status.payment_state, status=amount.status, quantity=quantity,
        unit=leg.quantity_rule.unit, quantity_basis=basis, known_fixings=known, missing_fixings=missing,
        average=amount.price if resolved else None,
        provisional_average=amount.price if estimate else None,
        provisional_amount=amount.amount if estimate else None,
        estimate_withheld=amount.status is AmountStatus.PROVISIONAL and not estimate,
        fallbacks=tuple(fallbacks), gross_amount=amount.amount if resolved else None,
        currency=str(amount.currency), paid=status.paid, amount=amount)


def _hourly_amounts(state) -> tuple:
    """A power sector's hour-by-hour amounts, when the resolved item is its wrapper and hourly prices are supplied."""
    if state.sector is None or not state.inputs.hourly_prices:
        return ()
    if state.terms.instrument is not state.sector.swap:
        state.diagnose("amounts", "hourly_settlement_skipped", "Hourly prices were supplied, but the version in "
                       "force is not the sector wrapper's swap; settled on the ordinary path", Severity.WARNING)
        return ()
    from ..sectors.power import settle_by_the_hour

    amounts = settle_by_the_hour(state.sector, state.inputs.hourly_prices, state.inputs.hourly_volumes,
                                 inputs=state.pricing.inputs, calendar=state.context.calendar)
    if amounts is None:
        state.diagnose("amounts", "hourly_settlement_skipped", f"{type(state.sector).__name__} is not settled by "
                       "the hour with these inputs (a VPPA needs metered hourly volumes; a base or peak swap needs "
                       "hourly volumes or an hourly rate)", Severity.INFO)
        return ()
    state.diagnose("amounts", "hourly_settlement", f"Settled hour by hour as {type(state.sector).__name__}")
    return amounts


def _feature_transform(state):
    """Each version's terms with the termination date the accepted extension or cancellation gives them."""
    features = getattr(state, "features", None)
    if features is None or features.application is None or features.original is None:
        return None
    from ..features.application import apply_features

    elections = features.elections
    calendar = state.context.calendar
    return lambda instrument: apply_features(instrument, elections, calendar=calendar).instrument


def resolve_amounts(state) -> AmountsResult:
    hourly = _hourly_amounts(state)
    history = state.terms.history
    if history is not None and len(history.versions) > 1 and not hourly:
        # Each period under the version that governs it: an amendment never re-prices a period it did not change.
        statuses = history.determine(state.pricing.inputs, as_of=state.as_of.date(), cutoff=state.known_at,
                                     payments=state.inputs.payments, corrections=state.inputs.corrections,
                                     calendar=state.context.calendar, transform=_feature_transform(state))
    else:
        statuses = determine_periods(state.terms.instrument, state.pricing.inputs, as_of=state.as_of.date(),
                                     payments=state.inputs.payments, corrections=state.inputs.corrections,
                                     calendar=state.context.calendar, amounts=hourly)
    production = {str(leg.leg_id) for leg in state.terms.instrument.legs
                  if leg.quantity_rule.kind is QuantityKind.PRODUCTION_LINKED}
    settled = {(str(a.leg_id), str(a.period_id)) for a in hourly if a.quantity is not None}
    metered = {key for key in settled if key[0] in production}
    periods = tuple(_period_result(state, s, metered=metered, hourly=settled) for s in statuses)
    day = state.as_of.date()
    overdue = [p for p in periods if p.determination_date <= day and not p.resolved]
    for p in overdue:
        state.diagnose("amounts", "undetermined", f"{p.leg_id} {p.period_id} was due to be determined on "
                       f"{p.determination_date} and is not", Severity.UNRESOLVED, leg_id=p.leg_id,
                       period_id=p.period_id)
    status = ComponentStatus.UNRESOLVED if overdue else (
        ComponentStatus.PARTIAL if any(not p.resolved for p in periods) else ComponentStatus.RESOLVED)
    return AmountsResult(statuses=statuses, periods=periods, status=status)


def _period_trades(state) -> dict[tuple[str, str], object]:
    """Each period's parties after novations: the latest version that transferred it, else the original trade."""
    history = state.terms.history
    if history is None or len(history.versions) < 2:
        return {}
    original = history.versions[0].trade or state.terms.trade
    in_force = history.in_force(state.known_at).version
    out = {}
    for s in state.amounts.statuses:
        key = PeriodKey(s.leg_id, s.period_id)
        owner = original
        for version in history.versions[1:]:
            if version.version > in_force or version.trade is None:
                continue
            change = version.affects(key)
            if change is not None and change.change is PeriodChange.TRANSFERRED:
                owner = version.trade
        if owner is not None:
            out[(str(s.leg_id), str(s.period_id))] = owner
    return out


def resolve_netting(state) -> NettingResult:
    instrument = state.terms.instrument
    groups = netting_groups(instrument, state.pricing.inputs, trade=state.terms.trade,
                            convention=state.inputs.netting_convention,
                            amounts=tuple(s.amount for s in state.amounts.statuses), calendar=state.context.calendar,
                            period_trades=_period_trades(state))
    results = netting_group_results(groups, contract_id=str(instrument.instrument_id))
    status = ComponentStatus.RESOLVED if all(g.payable for g in groups) else ComponentStatus.PARTIAL
    return NettingResult(groups=groups, results=results, status=status)


def role_trade(instrument):
    """A stand-in trade whose parties are the swap's roles, as netting keys use them without a trade record."""
    from datetime import UTC, datetime, time

    from ...base.parties import PartyReference
    from ..base import SwapTrade
    return SwapTrade(trade_id=f"{instrument.instrument_id}-ROLES", instrument=instrument,
                     executed_at=datetime.combine(instrument.trade_date, time(0), UTC),
                     parties={r: PartyReference(party_id=r.value) for r in instrument.roles})


def _termination_cashflows(state, terminated_on) -> tuple:
    """The supplied closeout amount as cash flows once the swap is terminated; never estimated."""
    amount = state.inputs.termination_amount
    if terminated_on is None:
        if amount is not None:
            state.diagnose("outputs", "termination_amount_unused", "A termination amount was supplied but the "
                           "swap has no termination date; it was not paid", Severity.WARNING)
        return ()
    if amount is None:
        state.diagnose("outputs", "termination_amount_missing", f"The swap terminated on {terminated_on} and no "
                       "termination amount has been supplied", Severity.UNRESOLVED)
        return ()
    trade = state.terms.trade
    if trade is None:
        trade = role_trade(state.terms.instrument)
        state.diagnose("outputs", "parties_are_roles", "No trade record was supplied, so the termination payment "
                       "names the roles as parties; map them to real parties before paying", Severity.WARNING)
    from ..lifecycle.termination import closeout_cashflows
    return closeout_cashflows(trade, amount, closeout_date=terminated_on,
                              event_id=f"{state.terms.instrument.instrument_id}-TERMINATION")


def generate_outputs(state) -> Outputs:
    instrument = state.terms.instrument
    day = state.as_of.date()
    terminated_on = state.inputs.terminated_on
    contract = contract_state(instrument, state.amounts.statuses, as_of=day, terminated_on=terminated_on)
    events = []
    if state.terms.history is not None:
        events = [(v.recorded_at, v.kind.value, v.amendment_id) for v in state.terms.history.versions]
    events += [(e.made_at, f"election:{e.decision}", e.feature_id)
               for e in (state.features.elections if state.features is not None else ())]
    obligations = tuple(o for r in state.netting.results for o in r.output_obligations)
    cashflows = tuple(p.cashflow for g in state.netting.groups if g.payable for p in g.payments
                      if p.cashflow is not None) + _termination_cashflows(state, terminated_on)
    exposure = None
    if state.inputs.perspective is not None:
        exposure = outstanding_exposure(instrument, as_of=day, perspective=state.inputs.perspective,
                                        inputs=state.pricing.inputs, payments=state.inputs.payments,
                                        expected_volumes=state.inputs.expected_volumes, pinned=state.schedules.pinned,
                                        trade=state.terms.trade, convention=state.inputs.netting_convention,
                                        calendar=state.context.calendar)
    records, call, margin = _collateral(state)
    return Outputs(contract_state=contract, lifecycle_events=tuple(sorted(events, key=lambda e: e[0])),
                   obligations=obligations, cashflows=cashflows, exposure=exposure, collateral_records=records,
                   collateral_call=call, cleared_margin=margin)


def _collateral(state):
    """Supplied collateral records, checked and as known at the cutoff, with the agreed call on them."""
    from ..collateral.bilateral import bilateral_call
    from ..collateral.cleared import cleared_margin
    from ..collateral.records import (
        CollateralRecord,
        CollateralRecordKind,
        latest_records,
    )
    from ..collateral.resettable import ResetRecord
    from ..exceptions import SwapValidationError

    instrument = state.terms.instrument
    known = []
    for record in state.inputs.collateral_records:
        if not isinstance(record, (CollateralRecord, ResetRecord)):
            raise SwapValidationError(f"Collateral records are CollateralRecord or ResetRecord; got "
                                      f"{type(record).__name__}")
        dated = record.as_of if isinstance(record, CollateralRecord) else record.reset_date
        if dated < instrument.trade_date:
            label = record.record_id if isinstance(record, CollateralRecord) else f"reset {record.reset_date}"
            state.diagnose("outputs", "collateral_before_trade", f"{label} is dated {dated}, before the swap was "
                           f"traded on {instrument.trade_date}; it is ignored", Severity.WARNING)
            continue
        if record.received_at > state.known_at:
            label = record.record_id if isinstance(record, CollateralRecord) else f"reset {record.reset_date}"
            state.diagnose("outputs", "collateral_after_cutoff", f"{label} was received after the cutoff and is "
                           "ignored", Severity.WARNING)
            continue
        known.append(record)
    known.sort(key=lambda r: (r.as_of, r.record_id) if isinstance(r, CollateralRecord) else (r.reset_date, ""))
    terms = instrument.collateral_terms
    collateral = [r for r in known if isinstance(r, CollateralRecord)]
    call = None
    bilateral = [r for r in collateral if not r.cleared]
    if terms is not None and not terms.cleared and bilateral:
        latest = latest_records(bilateral)
        exposure = latest.get((CollateralRecordKind.EXPOSURE, terms_margin(latest)))
        if exposure is not None:
            balance = latest.get((CollateralRecordKind.BALANCE, exposure.margin_type))
            call = bilateral_call(terms, exposure, balance, roles=instrument.roles)
    margin = ()
    cleared = [r for r in collateral if r.cleared]
    if cleared:
        margin = cleared_margin(cleared, poster=state.inputs.perspective)
    return tuple(known), call, margin


def terms_margin(latest):
    """The margin type bilateral calls are made on: variation margin, unless only another type was supplied."""
    from ..collateral.records import CollateralRecordKind, MarginType
    types = {m for (k, m) in latest if k is CollateralRecordKind.EXPOSURE}
    return MarginType.VARIATION_MARGIN if MarginType.VARIATION_MARGIN in types or not types else min(types)


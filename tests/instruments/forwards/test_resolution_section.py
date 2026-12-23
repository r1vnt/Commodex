"""Section 22: forward instrument resolution."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest

from commodex.instruments.forwards import (
    CommodityReference,
    ForwardContext,
    ForwardDeliveryTerms,
    ForwardInstrument,
    ForwardQuantityTerms,
    ForwardSettlementTerms,
    ForwardValidationError,
    PartyReference,
    SpecificationReference,
)
from commodex.instruments.forwards import contracts as c
from commodex.instruments.forwards import exposure as ex
from commodex.instruments.forwards import pricing as p
from commodex.instruments.forwards import structures as st
from commodex.instruments.forwards.generation import pending_observations
from commodex.instruments.forwards.resolution import (
    ForwardResolutionEngine,
    ResolutionInputs,
    ResolutionStep,
    resolve_forward,
)
from commodex.instruments.forwards.results import ComponentStatus as S
from commodex.instruments.forwards.results import RequirementKind
from commodex.instruments.observables.types import (
    ObservableReference,
    Observation,
    ObservationKey,
    ObservationValue,
)

TRADE = date(2027, 1, 4)
FIX_DAY = date(2027, 1, 29)
PAY = date(2027, 3, 10)
EARLY = ForwardContext(as_of=datetime(2027, 1, 15, tzinfo=UTC))
LATE = ForwardContext(as_of=datetime(2027, 2, 5, tzinfo=UTC))
QUOTE = {"currency": "USD", "quotation_unit": "USD/bbl"}
BUYER, SELLER = PartyReference(party_id="BUYER"), PartyReference(party_id="SELLER")
A = c.PriceFixing(name="A", reference=ObservableReference(observable_id="BRENT"),
                  key=ObservationKey(observation_date=FIX_DAY))


def observed(fixing, price, published=datetime(2027, 1, 30, tzinfo=UTC)):
    return Observation(observation_id=fixing.name, observable_reference=fixing.reference, observation_key=fixing.key,
                       value=ObservationValue(value_type="decimal", value=D(price), unit="USD/bbl", currency="USD"),
                       published_at=published, status="final")


def instrument(pricing, *, quantity=1000, method="physical", iid="F1"):
    return ForwardInstrument(
        instrument_id=iid, commodity=CommodityReference(commodity_id="OIL"),
        specification=SpecificationReference(specification_id="OIL-SPEC"), trade_date=TRADE,
        quantity_terms=ForwardQuantityTerms(quantity=quantity, unit="bbl"), pricing_terms=pricing,
        delivery_terms=ForwardDeliveryTerms(delivery_start=date(2027, 2, 1), delivery_end=date(2027, 2, 28)),
        settlement_terms=ForwardSettlementTerms(settlement_method=method, settlement_currency="USD"),
        maturity_date=date(2027, 2, 28),
    )


def floating(**extra):
    return c.deliverable(instrument(p.differential_price(A, 2, **QUOTE), **extra), direction="buy")


PARTIES = {"buyer": BUYER, "seller": SELLER, "payment_date": PAY}


class TestIndependentComponents:
    def test_floating_price_open_but_delivery_and_quantity_known(self) -> None:
        result = resolve_forward(floating(), EARLY, ResolutionInputs(**PARTIES))
        assert result.pricing.status is S.PARTIAL and result.pricing.differential == 2
        assert result.pricing.pending_fixings == ("A",) and result.pricing.unit_price is None
        assert result.delivery.status is S.RESOLVED and result.delivery.signed_quantity == 1000
        assert [a.quantity for a in result.delivery.schedule] == [1000]
        assert result.quantities.status is S.RESOLVED and result.quantities.minimum == 1000
        assert result.periods.status is S.RESOLVED
        assert result.settlement.status is S.UNRESOLVED and result.settlement.balance is None
        assert result.status is S.PARTIAL and not result.is_resolved
        (fix,) = pending_observations(result)
        assert (fix.requirement_id, fix.kind, fix.due) == ("fixing:A", RequirementKind.OBSERVATION, FIX_DAY)
        # The delivery obligation is already known; the payment waits for the price.
        assert [o.obligation_id for o in result.obligations] == ["F1:1:delivery"] and result.cashflows.items == ()
        assert [e.fixing_date for e in result.exposures if e.exposure_type == "fixing"] == [FIX_DAY]

    def test_fully_resolved_generates_obligations_and_cashflows(self) -> None:
        result = resolve_forward(floating(), LATE, ResolutionInputs(observations=(observed(A, 80),), **PARTIES))
        assert result.status is S.RESOLVED and result.unresolved_requirements == ()
        assert result.pricing.unit_price == 82 and result.settlement.balance.amount == -82000
        delivery, payment = result.obligations
        assert delivery.quantity.quantity == 1000 and payment.due_date == PAY
        assert len(result.cashflows.items) == 1
        assert not ex.awaiting_price(result.exposures)  # the fixing is reported as determined
        assert result.payoff_references[0][0] == "price"
        summary = result.summary()
        assert summary.cashflows == result.cashflows.items and summary.unresolved_requirements == ()

    def test_observation_published_after_cutoff_is_pending(self) -> None:
        late_print = observed(A, 80, published=datetime(2027, 2, 10, tzinfo=UTC))
        result = resolve_forward(floating(), LATE, ResolutionInputs(observations=(late_print,), **PARTIES))
        assert result.pricing.pending_fixings == ("A",) and result.settlement.balance is None

    def test_quantity_election_open_keeps_bounds(self) -> None:
        contract = c.flexible(c.deliverable(instrument(p.fixed_price(75, **QUOTE)), direction="buy"),
                              quantity_range=(900, 1100))
        result = resolve_forward(contract, EARLY, ResolutionInputs(**PARTIES))
        assert result.flexibility.status is S.UNRESOLVED and result.flexibility.outstanding == ("quantity",)
        assert (result.quantities.status, result.quantities.minimum, result.quantities.maximum) == (
            S.PARTIAL, 900, 1100)
        assert result.pricing.status is S.RESOLVED and result.pricing.unit_price == 75  # fixed price needs no quantity
        assert result.delivery.status is S.PARTIAL
        assert {r.requirement_id for r in result.unresolved_requirements} >= {"election:quantity", "quantity"}
        elected = resolve_forward(contract, EARLY, ResolutionInputs(quantity=950, **PARTIES))
        assert elected.settlement.balance.amount == -71250 and elected.quantities.elected == 950
        with pytest.raises(ForwardValidationError):
            resolve_forward(contract, EARLY, ResolutionInputs(quantity=1200, **PARTIES))

    def test_cash_settled_has_no_delivery(self) -> None:
        contract = c.cash_settled(instrument(p.fixed_price(70, **QUOTE), quantity=10000, method="cash"),
                                  reference=A, direction="buy")
        result = resolve_forward(contract, LATE, ResolutionInputs(observations=(observed(A, 78),), **PARTIES))
        assert result.delivery.status is S.NOT_APPLICABLE
        assert result.settlement.balance.amount == 80000 and result.pricing.settlement_price == 78
        (payment,) = result.obligations
        assert payment.due_date == PAY

    def test_conditions_and_missing_parties(self) -> None:
        contract = replace(floating(), condition_id="permit")
        waiting = resolve_forward(contract, LATE, ResolutionInputs(observations=(observed(A, 80),), **PARTIES))
        assert waiting.active is None and "condition:permit" in {r.requirement_id for r in waiting.unresolved_requirements}
        off = resolve_forward(contract, LATE, ResolutionInputs(conditions={"permit": False}, **PARTIES))
        assert off.status is S.INACTIVE and off.obligations == ()
        anonymous = resolve_forward(floating(), LATE, ResolutionInputs(observations=(observed(A, 80),),
                                                                       payment_date=PAY))
        assert anonymous.obligations == () and anonymous.diagnostics[0].code == "parties_missing"


class TestLifecycleAndStructures:
    def test_lifecycle_events_follow_evidence(self) -> None:
        early = resolve_forward(floating(), EARLY, ResolutionInputs(**PARTIES))
        kinds = {e.payload["forward_event"]: str(e.status) for e in early.lifecycle.events}
        assert kinds["forward_execution"] == "occurred" and kinds["fixing_completion"] == "scheduled"
        assert kinds["final_payment"] == "scheduled"
        stale = resolve_forward(floating(), LATE, ResolutionInputs(**PARTIES))
        assert {e.payload["forward_event"]: str(e.status) for e in stale.lifecycle.events}["fixing_completion"] == (
            "pending")  # the date passed but the fixing was not supplied
        done = resolve_forward(floating(), LATE, ResolutionInputs(observations=(observed(A, 80),), **PARTIES))
        assert {e.payload["forward_event"]: str(e.status) for e in done.lifecycle.events}["fixing_completion"] == (
            "occurred")
        assert all(str(e.status) != "occurred" for e in done.lifecycle.events
                   if e.payload["forward_event"] == "final_payment")

    def test_structure_legs_resolve_independently(self) -> None:
        purchase = st.StructureLeg(leg_id="BUY", contract=floating(), buyer=BUYER, seller=SELLER)
        sale_contract = c.deliverable(instrument(p.fixed_price(85, **QUOTE), iid="F2"), direction="sell")
        sale = st.StructureLeg(leg_id="SELL", contract=sale_contract, buyer=PartyReference(party_id="MILL"),
                               seller=BUYER)
        package = st.multi_leg("PKG", [purchase, sale])
        resolved = resolve_forward(package, EARLY, ResolutionInputs(payment_date=PAY))
        assert resolved.leg("BUY").pricing.status is S.PARTIAL
        assert resolved.leg("SELL").status is S.RESOLVED and resolved.leg("SELL").settlement.balance.amount == 85000
        assert resolved.status is S.PARTIAL
        sale_payment = resolved.leg("SELL").obligations[-1]
        assert sale_payment.payer_reference.party_id == "MILL"  # the leg's own counterparty
        assert all(e.leg_id == "SELL" for e in resolved.leg("SELL").exposures)
        assert {r.leg_id for r in resolved.unresolved_requirements} == {"BUY"}
        with pytest.raises(ForwardValidationError):
            resolve_forward(package, EARLY, ResolutionInputs(), leg_inputs={"NOPE": ResolutionInputs()})
        ended = package.terminate_leg("BUY", reason="agreed")
        partial = resolve_forward(ended, EARLY, ResolutionInputs(payment_date=PAY))
        assert [leg.leg_id for leg in partial.legs] == ["SELL"] and partial.diagnostics[0].code == "leg_terminated"


class TestEngine:
    def test_custom_steps_and_graph_checks(self) -> None:
        seen = []
        engine = ForwardResolutionEngine().with_step(
            ResolutionStep("audit", lambda state: seen.append(state.pricing.status), ("pricing",)))
        assert engine.step_names.index("audit") > engine.step_names.index("pricing")
        engine.resolve(floating(), EARLY, ResolutionInputs(**PARTIES))
        assert seen == [S.PARTIAL]
        with pytest.raises(ForwardValidationError, match="unknown"):
            ForwardResolutionEngine().with_step(ResolutionStep("bad", lambda s: None, ("missing",)))
        with pytest.raises(ForwardValidationError, match="cycle"):
            ForwardResolutionEngine((ResolutionStep("a", lambda s: None, ("b",)),
                                     ResolutionStep("b", lambda s: None, ("a",))))

    def test_requires_explicit_cutoff_and_contract(self) -> None:
        with pytest.raises(ForwardValidationError):
            resolve_forward(floating(), ForwardContext())
        with pytest.raises(ForwardValidationError):
            resolve_forward(object(), EARLY)
        assert resolve_forward(floating(), EARLY).as_of == EARLY.as_of.value - timedelta(0)


# --------------------------------------------------------------------------- section 23: context and protocols

from commodex.instruments.base.observations import MissingDataPolicy
from commodex.instruments.forwards import protocols as fp
from commodex.instruments.forwards.context import ElectionDecisions
from commodex.instruments.forwards.exceptions import MissingForwardInputError


class Elections:
    def __init__(self, decisions):
        self.decisions = decisions

    def get_elections(self, instrument, *, context):
        return self.decisions


class Deliveries:
    def get_delivery_records(self, instrument, *, context):
        return ()


class Specs:
    def resolve(self, reference, *, effective_date=None, as_of=None):
        return None


AS_OF = datetime(2027, 2, 5, tzinfo=UTC)


class TestContextAndProtocols:
    def test_providers_are_optional_and_checked(self) -> None:
        bare = ForwardContext(as_of=AS_OF)
        assert bare.missing_data_policy is MissingDataPolicy.DEFER and bare.forward_curve_provider is None
        # A fixed-price forward resolves with no providers and no forward curve at all.
        fixed = c.deliverable(instrument(p.fixed_price(75, **QUOTE)), direction="buy")
        assert resolve_forward(fixed, bare, ResolutionInputs(**PARTIES)).status is S.RESOLVED
        ForwardContext(as_of=AS_OF, delivery_provider=Deliveries())  # the Spot delivery provider protocol
        with pytest.raises(ForwardValidationError, match="election_provider"):
            ForwardContext(as_of=AS_OF, election_provider=object())
        specs = Specs()
        assert ForwardContext(as_of=AS_OF, specification_provider=specs).specification_resolver is specs
        assert ForwardContext(as_of=AS_OF, specification_resolver=specs).specification_provider is specs
        with pytest.raises(ForwardValidationError):
            ForwardContext(as_of=AS_OF, specification_provider=specs, specification_resolver=Specs())

    def test_election_provider_fills_open_elections(self) -> None:
        contract = c.flexible(c.deliverable(instrument(p.fixed_price(75, **QUOTE)), direction="buy"),
                              quantity_range=(900, 1100))
        context = ForwardContext(as_of=AS_OF, election_provider=Elections(ElectionDecisions(quantity=950)))
        result = resolve_forward(contract, context, ResolutionInputs(**PARTIES))
        assert result.settlement.balance.amount == -71250
        assert result.diagnostics[0].code == "elections_from_provider"
        explicit = resolve_forward(contract, context, ResolutionInputs(quantity=1000, **PARTIES))
        assert explicit.settlement.balance.amount == -75000  # supplied inputs win
        nothing = ForwardContext(as_of=AS_OF, election_provider=Elections(None))
        assert resolve_forward(contract, nothing, ResolutionInputs(**PARTIES)).flexibility.status is S.UNRESOLVED

    def test_missing_data_policy(self) -> None:
        strict = ForwardContext(as_of=AS_OF, missing_data_policy="fail")
        with pytest.raises(MissingForwardInputError, match="fixing:A"):
            resolve_forward(floating(), strict, ResolutionInputs(**PARTIES))
        assert resolve_forward(floating(), strict, ResolutionInputs(observations=(observed(A, 80),),
                                                                    **PARTIES)).status is S.RESOLVED
        noted = resolve_forward(floating(), ForwardContext(as_of=AS_OF, missing_data_policy="fallback"),
                                ResolutionInputs(**PARTIES))
        assert noted.diagnostics[-1].code == "missing_data_policy" and noted.pricing.status is S.PARTIAL

    def test_existing_definitions_satisfy_protocols(self) -> None:
        contract = floating()
        terms = contract.instrument
        assert isinstance(ForwardResolutionEngine(), fp.ForwardResolver)
        assert isinstance(terms.pricing_terms, fp.ForwardPricingProtocol)
        assert isinstance(terms.delivery_terms, fp.ForwardDeliveryProtocol)
        assert isinstance(terms.settlement_terms, fp.ForwardSettlementProtocol)
        assert isinstance(terms.quantity_terms, fp.ForwardQuantityProtocol)
        flexible = c.flexible(contract, quantity_range=(900, 1100))
        assert isinstance(flexible.choices, fp.ForwardFlexibilityProtocol)
        assert isinstance(st.StructureLeg(leg_id="L", contract=contract, buyer=BUYER, seller=SELLER),
                          fp.ForwardLegProtocol)
        assert isinstance(Deliveries(), fp.DeliveryRecordProvider)


# --------------------------------------------------------------------------- provider outcomes and section 24 API

from types import SimpleNamespace

from commodex.core.units.registry import Q_
from commodex.instruments.forwards.generation import Forward
from commodex.instruments.lifecycle.delivery.types import DeliveryRecord


class Records:
    def __init__(self, *records):
        self.records = records

    def get_delivery_records(self, instrument, *, context):
        return self.records


class Measurements:
    def __init__(self, *items):
        self.items = items

    def get_measurements(self, instrument, *, context):
        return self.items


class Nominations:
    def __init__(self, *states):
        self.states = states

    def get_nominations(self, instrument, *, context):
        return self.states


def delivery(did, qty, status="completed", iid="F1", unit="bbl"):
    return DeliveryRecord(delivery_id=did, instrument_id=iid, quantity=D(qty), quantity_unit=unit,
                          delivered_at=datetime(2027, 2, 3, tzinfo=UTC), delivery_location="Hub", status=status)


def metered(basis="metered"):
    inst = replace(instrument(p.fixed_price(75, **QUOTE)),
                   quantity_terms=ForwardQuantityTerms(quantity=1000, unit="bbl", basis=basis))
    return c.deliverable(inst, direction="buy")


class TestProviderOutcomes:
    def test_metered_quantity_from_confirmed_deliveries(self) -> None:
        provider = Records(delivery("D1", 600), delivery("D2", 350), delivery("D3", 100, "pending_confirmation"),
                           delivery("X", 999, iid="OTHER"))
        result = resolve_forward(metered(), ForwardContext(as_of=AS_OF, delivery_provider=provider),
                                 ResolutionInputs(**PARTIES))
        assert result.quantities.payable == 950 and result.settlement.balance.amount == -71250
        assert (result.delivery.actuals.delivered, result.delivery.actuals.unconfirmed) == (950, 100)
        assert result.quantities.contracted == 1000  # the contract is never overwritten
        assert result.diagnostics[0].code == "quantity_from_provider"
        explicit = resolve_forward(metered(), ForwardContext(as_of=AS_OF, delivery_provider=provider),
                                   ResolutionInputs(quantity=900, **PARTIES))
        assert explicit.quantities.payable == 900

    def test_measurements_and_nominations(self) -> None:
        readings = Measurements(SimpleNamespace(quantity=Q_(159, "m^3"), published_at=datetime(2027, 2, 2, tzinfo=UTC)),
                                SimpleNamespace(quantity=Q_(1, "bbl"), published_at=datetime(2027, 3, 1, tzinfo=UTC)))
        measured = resolve_forward(metered(), ForwardContext(as_of=AS_OF, measurement_provider=readings),
                                   ResolutionInputs(**PARTIES))
        assert round(measured.quantities.payable) == 1000  # 159 m3 in barrels; the late reading is ignored
        live = SimpleNamespace(nominated_quantity=D(800), quantity_unit="bbl", status="confirmed")
        state = SimpleNamespace(instrument_id="F1", active_nomination=lambda: live)
        nominated = resolve_forward(metered("nominated"), ForwardContext(as_of=AS_OF,
                                                                          nomination_provider=Nominations(state)),
                                    ResolutionInputs(**PARTIES))
        assert nominated.quantities.payable == 800 and nominated.delivery.actuals.nominated == 800

    def test_fixed_quantity_keeps_outstanding_delivery(self) -> None:
        fixed = c.deliverable(instrument(p.fixed_price(75, **QUOTE)), direction="buy")
        result = resolve_forward(fixed, ForwardContext(as_of=AS_OF, delivery_provider=Records(delivery("D1", 600))),
                                 ResolutionInputs(**PARTIES))
        assert result.quantities.payable == 1000 and result.quantities.delivered == 600
        assert result.delivery.outstanding_quantity == 400 and result.quantities.outstanding_delivery == 400
        with pytest.raises(ForwardValidationError):
            resolve_forward(fixed, ForwardContext(as_of=AS_OF, delivery_provider=Records(delivery("D1", 5, unit="kg"))),
                            ResolutionInputs(**PARTIES))


class TestForwardApi:
    def test_public_api(self) -> None:
        contract = floating()
        api = Forward(contract, inputs=ResolutionInputs(**PARTIES))
        early = EARLY
        (need,) = api.required_observables(early)
        assert (need.kind, need.observable_id, need.observation_date, need.satisfied) == (
            "fixing", "BRENT", FIX_DAY, False)
        assert api.required_inputs(early) == ()
        assert next(str(e.status) for e in api.generate_lifecycle(early).events) == "occurred"
        payoffs = api.generate_payoffs(early)
        assert [(x.role, x.monetary, x.sign) for x in payoffs] == [("price", True, -1), ("commodity_transfer", False, 1)]
        (projection,) = api.generate_projections(early)
        assert not projection.determined and projection.waiting_for == ("fixing:A",) and projection.payment_date == PAY
        later = ResolutionInputs(observations=(observed(A, 80),), **PARTIES)
        assert api.generate_cashflows(LATE, later).items[0].amount.value == 82000
        assert api.generate_projections(LATE, later)[0].amount.amount == -82000
        assert len(api.generate_obligations(LATE, later)) == 2 and api.generate_exposures(LATE, later)
        assert api.resolve(LATE, later).status is S.RESOLVED

    def test_contract_methods_and_missing_parties(self) -> None:
        contract = floating()
        assert contract.resolution(LATE, ResolutionInputs(observations=(observed(A, 80),),
                                                          **PARTIES)).status is S.RESOLVED
        assert contract.resolve(LATE).outstanding  # the existing single determination is unchanged
        needs = contract.required_inputs(EARLY, ResolutionInputs(payment_date=PAY))
        assert [r.requirement_id for r in needs] == ["parties"]
        cash = c.cash_settled(instrument(p.fixed_price(70, **QUOTE), quantity=10000, method="cash"),
                              reference=A, direction="buy")
        roles = [(x.role, x.sign) for x in cash.generate_payoffs(EARLY)]
        assert roles == [("price", -1), ("settlement_reference", 1)]


class TestConfigurableChoices:
    def test_payment_allocation_splits_exactly(self) -> None:
        from commodex.instruments.forwards.periods.effective_dates import ForwardPeriods

        first, second = date(2027, 3, 10), date(2027, 4, 10)
        inst = replace(instrument(p.fixed_price(D("75.01"), **QUOTE), quantity=1000),
                       periods=ForwardPeriods(payment_dates=(first, second)))
        contract = c.deliverable(inst, direction="buy")
        inputs = ResolutionInputs(buyer=BUYER, seller=SELLER)
        waiting = contract.generate_projections(LATE, inputs)
        assert [x.waiting_for for x in waiting] == [("payment_allocation",)] * 2
        split = contract.generate_projections(LATE, inputs, allocation={first: 1, second: 2})
        # -75,010 split one third / two thirds: -25,003.33 then the exact remainder.
        assert [x.amount.amount for x in split] == [D("-25003.33"), D("-50006.67")]
        assert sum(x.amount.amount for x in split) == D(-75010)
        with pytest.raises(ForwardValidationError):
            contract.generate_projections(LATE, inputs, allocation={first: 1})

    def test_delivered_statuses_are_configurable(self) -> None:
        provider = Records(delivery("D1", 600, "completed"), delivery("D2", 300, "in_progress"))
        context = ForwardContext(as_of=AS_OF, delivery_provider=provider)
        default = resolve_forward(metered(), context, ResolutionInputs(**PARTIES))
        assert default.quantities.payable == 900
        strict = resolve_forward(metered(), context, ResolutionInputs(delivered_statuses={"completed", "accepted"},
                                                                      **PARTIES))
        assert strict.quantities.payable == 600 and strict.delivery.actuals.unconfirmed == 300
        with pytest.raises(ForwardValidationError):
            ResolutionInputs(delivered_statuses={"completed", "rejected"})
        with pytest.raises(ForwardValidationError):
            ResolutionInputs(delivered_statuses={"nonsense"})

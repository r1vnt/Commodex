"""Section 9: forward physical fulfilment."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from commodex.core.calendar.periods.types import PricingPeriodContext
from commodex.core.calendar.physical.power_delivery import (
    create_power_convention,
    power_delivery,
)
from commodex.core.calendar.types import TimeInterval, UTCTimestamp
from commodex.core.conventions.delivery import (
    DeliveryDocumentationConvention,
    RiskTransferConvention,
    SubstitutionConvention,
    SubstitutionOption,
    TitleTransferConvention,
)
from commodex.core.conventions.quantity.tolerances import QuantityToleranceRule
from commodex.instruments.base import delivery as shared
from commodex.instruments.base.types import PartyReference
from commodex.instruments.forwards.delivery import (
    CapacityRestriction,
    CargoNomination,
    CargoSchedule,
    CargoTerms,
    Curtailment,
    DeliveryNomination,
    DeliveryScheduleHistory,
    DeliveryWindow,
    DestinationRestriction,
    DestinationRight,
    FlowDeliveryLedger,
    FlowObservation,
    ForwardDelivery,
    ForwardDeliveryObligation,
    ForwardDeliveryStatus,
    ImbalanceReference,
    LocationSubstitution,
    NominationDecision,
    NominationRequirement,
    NoticeRequirement,
    RegistryTerms,
    RegistryUnits,
    SubstitutionRequest,
    WarehouseTerms,
    WindowKind,
    accept,
    apply_substitution,
    by_delivery_day,
    cancel,
    cargo_obligation,
    check_notice,
    delivery_month,
    dispute,
    elect_destination,
    extinguish,
    fail,
    grid_ledger,
    instrument_delivery_state,
    missing_documents,
    obligations_from_schedule,
    outstanding,
    record_document,
    record_inspection,
    record_registry_transfer,
    record_risk,
    record_title,
    record_warehouse_transfer,
    registry_obligation,
    reject,
    requirements_from,
    resolve_cargo_nominations,
    resolve_dispute,
    warehouse_obligation,
)
from commodex.instruments.forwards.exceptions import ForwardValidationError
from commodex.instruments.forwards.quantities import (
    FlowRate,
    QuantityAmount,
    monthly_schedule,
)
from commodex.instruments.lifecycle.delivery import InspectionRecord
from commodex.instruments.lifecycle.nominations import NominationStatus, QuantityStage
from commodex.instruments.lifecycle.state.enums import DeliveryState
from commodex.instruments.spot import delivery as spot_delivery

FIVE_PERCENT = QuantityToleranceRule.symmetric_percentage(Decimal("0.05"))
SELLER = PartyReference(party_id="SELLER", role="seller")
BUYER = PartyReference(party_id="BUYER", role="buyer")


def at(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


def bbl(value) -> QuantityAmount:
    return QuantityAmount(value, "bbl")


def window() -> DeliveryWindow:
    return DeliveryWindow("W-MAR", at(2027, 3, 1), at(2027, 3, 11))


def obligation(**terms) -> ForwardDeliveryObligation:
    base = {"tolerance": FIVE_PERCENT}
    base.update(terms)
    return ForwardDeliveryObligation("OB1", "FWD-1", bbl(100_000), window(), "TERM-A", **base)


def inspection(passed=True, delivery_id="D1") -> InspectionRecord:
    return InspectionRecord(inspection_id=f"I-{delivery_id}-{passed}", instrument_id="FWD-1", inspector_id="SURVEYOR",
                            inspected_at=at(2027, 3, 6), location="TERM-A", passed=passed, delivery_id=delivery_id)


def deliver(delivery, delivery_id="D1", quantity=100_000, day=3, **extra):
    return delivery.record_delivery(delivery_id=delivery_id, quantity=bbl(quantity), delivered_at=at(2027, 3, day),
                                    source_id="TERMINAL", **extra)


# -- 9.1 shared infrastructure and generic delivery ------------------------------------------


def test_spot_reuses_the_shared_delivery_terms_instead_of_owning_them():
    assert spot_delivery.CommercialDeliveryTerms is shared.CommercialDeliveryTerms
    assert spot_delivery.DeliveryLocations is shared.DeliveryLocations
    assert spot_delivery.IncotermTerms is shared.IncotermTerms


def test_windows_narrow_only_inside_their_parent():
    month = delivery_month(2027, 3)
    assert month.kind is WindowKind.DELIVERY_MONTH and month.duration == timedelta(days=31)
    slot = month.narrowed("SLOT", at(2027, 3, 10), at(2027, 3, 12))
    assert month.covers(slot)
    with pytest.raises(ForwardValidationError, match="inside"):
        month.narrowed("BAD", at(2027, 3, 30), at(2027, 4, 2))
    spec = month.to_lifecycle(instrument_id="FWD-1", delivery_location="TERM-A")
    assert spec.window_id == "2027-03"


def test_requirements_stay_fixed_while_outcomes_accumulate():
    delivery = deliver(ForwardDelivery.open(obligation()), quantity=60_000)
    assert delivery.obligation.quantity == bbl(100_000)
    assert delivery.delivered == bbl(60_000)
    assert outstanding(delivery, as_of=at(2027, 3, 5)).outstanding == bbl(40_000)
    with pytest.raises(ForwardValidationError, match="eligible"):
        deliver(delivery, "D2", 10_000, location="ELSEWHERE")


def test_partial_fulfilment_and_overdue_commitments():
    delivery = deliver(ForwardDelivery.open(obligation()), quantity=90_000)
    before, after = outstanding(delivery, as_of=at(2027, 3, 5)), outstanding(delivery, as_of=at(2027, 3, 12))
    assert before.outstanding_to_minimum == bbl(5_000) and not before.overdue
    assert after.overdue and not after.fulfilled
    topped_up = deliver(delivery, "D2", 6_000, day=8)
    assert outstanding(topped_up, as_of=at(2027, 3, 12)).fulfilled


def test_substitution_keeps_the_original_obligation():
    convention = SubstitutionConvention(scope="location_only", permitted_options=(SubstitutionOption(location_id="TERM-B"),))
    original = obligation(substitution=convention)
    assert original.eligible_locations == ("TERM-A", "TERM-B")
    result = apply_substitution(original, SubstitutionRequest("SELLER", at(2027, 2, 1), location="TERM-B",
                                                              counterparty_consented=True))
    assert result.original.location == "TERM-A" and result.substituted.location == "TERM-B"
    with pytest.raises(ForwardValidationError, match="consent"):
        apply_substitution(original, SubstitutionRequest("SELLER", at(2027, 2, 1), location="TERM-B"))


def test_multiple_deliveries_and_revised_schedules():
    schedule = monthly_schedule({(2027, 1): 30_000, (2027, 2): 30_000, (2027, 3): 40_000}, "bbl")
    obligations = obligations_from_schedule(schedule, instrument_id="FWD-1", location="TERM-A")
    history = DeliveryScheduleHistory.original("SCHED", obligations, effective_at=at(2026, 12, 1))
    moved = [replace(obligations[1], quantity=bbl(25_000)), replace(obligations[2], quantity=bbl(45_000)), obligations[0]]
    revised = history.revise(moved, effective_at=at(2027, 1, 15), reason="buyer requested shift")
    assert revised.current.total == history.current.total == bbl(100_000)
    assert revised.as_of(at(2027, 1, 1)).obligation("DEL-2027-02").quantity == bbl(30_000)
    assert revised.changes(1) == {"DEL-2027-02": "changed", "DEL-2027-03": "changed"}
    with pytest.raises(ForwardValidationError, match="total"):
        history.revise(obligations[:2], effective_at=at(2027, 1, 15), reason="drop March")
    plan = revised.current.to_lifecycle_plan(plan_id="PLAN-1")
    assert len(plan.tranches) == 3


# -- nominations ---------------------------------------------------------------------------


def test_quantity_timing_and_location_nominations():
    requirement = NominationRequirement("BUYER", fields=("quantity", "timing", "location"), notice=timedelta(days=10))
    delivery = ForwardDelivery.open(obligation(nomination=requirement))
    slot = window().narrowed("SLOT", at(2027, 3, 4), at(2027, 3, 6))
    noms = [
        DeliveryNomination("N1", "OB1", "SELLER", at(2027, 2, 1), bbl(100_000), slot, "TERM-A"),
        DeliveryNomination("N2", "OB1", "BUYER", at(2027, 2, 2), bbl(120_000), slot, "TERM-A"),
        DeliveryNomination("N3", "OB1", "BUYER", at(2027, 2, 3), bbl(97_000), slot, "TERM-Z"),
        DeliveryNomination("N4", "OB1", "BUYER", at(2027, 2, 4), bbl(97_000), slot, "TERM-A"),
        DeliveryNomination("N5", "OB1", "BUYER", at(2027, 2, 25), bbl(99_000), slot, "TERM-A"),
    ]
    for nomination in noms:
        delivery = delivery.with_nomination(nomination)
    view = delivery.nomination_view(as_of=at(2027, 2, 26))
    assert view.nomination.nomination_id == "N4" and view.status is NominationStatus.SUBMITTED
    assert [n.nomination_id for n, _ in view.rejected] == ["N1", "N2", "N3", "N5"]
    assert view.deadline == at(2027, 2, 19)
    delivery = delivery.with_decision(NominationDecision("N4", "partially_confirmed", at(2027, 2, 20),
                                                         confirmed_quantity=bbl(96_000)))
    assert delivery.nomination_view(as_of=at(2027, 2, 21)).confirmed_quantity == bbl(96_000)
    assert delivery.status(as_of=at(2027, 2, 21)) is ForwardDeliveryStatus.CONFIRMED


# -- 9.2 cargo -----------------------------------------------------------------------------


def cargo_terms(**extra) -> CargoTerms:
    loading = DeliveryWindow("LOAD", at(2027, 4, 10), at(2027, 4, 20), WindowKind.LOADING)
    base = {
        "arrival_window": DeliveryWindow("ARRIVE", at(2027, 5, 1), at(2027, 5, 6), WindowKind.ARRIVAL),
        "tolerance": FIVE_PERCENT,
        "destinations": DestinationRestriction(prohibited=frozenset({"EMBARGOED"})),
        "destination_rights": (DestinationRight("BUYER", frozenset({"ROTTERDAM", "WILHELMSHAVEN"}), timedelta(days=5)),),
        "notices": (NoticeRequirement("ETA-7D", "SELLER", timedelta(days=7)),),
        "vessel_nominator": "BUYER",
        "linked_obligations": ("FREIGHT-CP-001",),
    }
    base.update(extra)
    return CargoTerms("CARGO-1", "FWD-1", delivery_month(2027, 4), loading, bbl(650_000), "LOAD-TERM", **base)


def test_cargo_windows_laycan_and_notices():
    terms = cargo_terms()
    narrowed = terms.with_laycan(at(2027, 4, 12), at(2027, 4, 14))
    assert terms.laycan is None and narrowed.effective_window.kind is WindowKind.LAYCAN
    with pytest.raises(ForwardValidationError, match="inside"):
        terms.with_laycan(at(2027, 4, 19), at(2027, 4, 22))
    check_notice(terms, "ETA-7D", given_at=at(2027, 4, 2), party="SELLER")
    with pytest.raises(ForwardValidationError, match="deadline"):
        check_notice(terms, "ETA-7D", given_at=at(2027, 4, 5), party="SELLER")
    with pytest.raises(ValueError):
        cargo_terms(laycan=DeliveryWindow("LC", at(2027, 4, 1), at(2027, 4, 3), WindowKind.LAYCAN))


def test_cargo_vessel_terminal_and_destinations():
    terms = cargo_terms()
    noms = [CargoNomination("CARGO-1", "BUYER", at(2027, 3, 20), vessel="MT ALPHA"),
            CargoNomination("CARGO-1", "BUYER", at(2027, 3, 25), vessel="MT BRAVO", terminal="BERTH 2")]
    assert resolve_cargo_nominations(terms, noms, as_of=at(2027, 3, 22)) == {"vessel": "MT ALPHA", "terminal": None}
    assert resolve_cargo_nominations(terms, noms, as_of=at(2027, 4, 1)) == {"vessel": "MT BRAVO", "terminal": "BERTH 2"}
    with pytest.raises(ForwardValidationError, match="Only BUYER"):
        resolve_cargo_nominations(terms, [CargoNomination("CARGO-1", "SELLER", at(2027, 3, 1), vessel="X")],
                                  as_of=at(2027, 4, 1))
    election = elect_destination(terms, party="BUYER", destination="ROTTERDAM", elected_at=at(2027, 4, 1))
    assert election.destination == "ROTTERDAM"
    for party, destination, when in [("SELLER", "ROTTERDAM", at(2027, 4, 1)), ("BUYER", "EMBARGOED", at(2027, 4, 1)),
                                     ("BUYER", "ROTTERDAM", at(2027, 4, 8))]:
        with pytest.raises(ForwardValidationError):
            elect_destination(terms, party=party, destination=destination, elected_at=when)


def test_partial_cargo_and_revised_programme():
    terms = cargo_terms(partial_permitted=True)
    delivery = ForwardDelivery.open(cargo_obligation(terms))
    assert delivery.obligation.linked_obligations == ("FREIGHT-CP-001",)
    loaded = delivery.record_delivery(delivery_id="BL-1", quantity=bbl(400_000), delivered_at=at(2027, 4, 15),
                                      source_id="TERMINAL", location="LOAD-TERM")
    assert outstanding(loaded, as_of=at(2027, 4, 21)).outstanding == bbl(250_000)
    programme = CargoSchedule.original("PROG", [terms], agreed_at=at(2027, 1, 1))
    later = replace(terms, loading_window=DeliveryWindow("LOAD2", at(2027, 4, 20), at(2027, 4, 28), WindowKind.LOADING))
    revised = programme.revise([later], revised_at=at(2027, 3, 1), reason="terminal maintenance")
    assert revised.as_of(at(2027, 2, 1))[0].loading_window.window_id == "LOAD"
    assert revised.current[0].loading_window.window_id == "LOAD2"


# -- 9.3 pipeline and grid ----------------------------------------------------------------


@pytest.fixture
def week_schedule():
    known = UTCTimestamp(datetime(2026, 12, 1, tzinfo=UTC))
    now = UTCTimestamp(datetime(2026, 12, 10, tzinfo=UTC))
    convention = create_power_convention("SYNTHETIC.POWER", timezone="UTC", published_at=known, recorded_at=known,
                                         effective_from=date(2026, 1, 1), resolution=timedelta(hours=1))
    return power_delivery("2027-W01", convention, context=PricingPeriodContext(now, now, strict=False))


def test_grid_requirements_versus_reported_outcomes(week_schedule):
    ledger = grid_ledger("GRID-1", week_schedule, location="ZONE-A", rate=FlowRate(10, "MW"))
    first, second = ledger.requirements[0].interval, ledger.requirements[1].interval
    ledger = ledger.record(FlowObservation(first, "nominated", QuantityAmount(10, "MWh"), at(2027, 1, 3), "TSO"))
    ledger = ledger.record(FlowObservation(first, "confirmed", QuantityAmount(10, "MWh"), at(2027, 1, 3, 12), "TSO"))
    ledger = ledger.record(FlowObservation(first, "metered", QuantityAmount("9.6", "MWh"), at(2027, 1, 5), "METER"))
    ledger = ledger.record(FlowObservation(first, "metered", QuantityAmount("9.7", "MWh"), at(2027, 1, 9), "METER"))
    ledger = ledger.reference_imbalance(ImbalanceReference(first, "IMB-0001", at(2027, 1, 10)))
    position = ledger.position(first)
    assert position.confirmed and position.stage(QuantityStage.METERED) == QuantityAmount("9.7", "MWh")
    assert position.shortfall == QuantityAmount("0.3", "MWh") and position.imbalances[0].reference == "IMB-0001"
    assert ledger.position(first, as_of=at(2027, 1, 6)).stage("metered") == QuantityAmount("9.6", "MWh")
    assert not ledger.position(second).confirmed and len(ledger.unconfirmed()) == 167
    assert ledger.required_total() == QuantityAmount(1_680, "MWh")
    assert by_delivery_day(ledger)[date(2027, 1, 4)] == QuantityAmount(240, "MWh")
    quantities = ledger.to_lifecycle_quantities()
    assert quantities.get_stage("metered") == Decimal("9.7") and quantities.contracted_quantity == 1_680


def test_pipeline_curtailment_capacity_and_location_substitution(week_schedule):
    convention = SubstitutionConvention(scope="location_only", permitted_options=(SubstitutionOption(location_id="EXIT-B"),),
                                        requires_counterparty_consent=False)
    requirements = requirements_from(week_schedule, location="EXIT-A", rate=FlowRate(240, "MMBtu/day"))
    ledger = FlowDeliveryLedger("PIPE-1", requirements, substitution=convention)
    hour = ledger.requirements[10].interval
    ledger = ledger.curtail(Curtailment(TimeInterval(at(2027, 1, 4, 10), at(2027, 1, 4, 12)), at(2027, 1, 4),
                                        "compressor outage", allowed=QuantityAmount(4, "MMBtu")))
    ledger = ledger.restrict(CapacityRestriction(TimeInterval(at(2027, 1, 4), at(2027, 1, 5)), QuantityAmount(6, "MMBtu"),
                                                 at(2027, 1, 3)))
    position = ledger.position(hour)
    assert position.requirement.quantity == QuantityAmount(10, "MMBtu")
    assert position.deliverable == QuantityAmount(4, "MMBtu") and position.curtailed == QuantityAmount(6, "MMBtu")
    assert ledger.position(ledger.requirements[3].interval).deliverable == QuantityAmount(6, "MMBtu")
    stop = ledger.curtail(Curtailment(TimeInterval(at(2027, 1, 5), at(2027, 1, 5, 1)), at(2027, 1, 4), "interruptible",
                                      interruption=True))
    assert stop.position(stop.requirements[24].interval).interrupted
    moved = ledger.substitute_location(LocationSubstitution(TimeInterval(at(2027, 1, 6), at(2027, 1, 7)), "EXIT-A",
                                                            "EXIT-B", at(2027, 1, 5)))
    day3 = moved.requirements[48].interval
    assert moved.position(day3).location == "EXIT-B" and moved.position(day3).requirement.location == "EXIT-A"
    with pytest.raises(ForwardValidationError, match="delivered at EXIT-B"):
        moved.record(FlowObservation(day3, "metered", QuantityAmount(10, "MMBtu"), at(2027, 1, 7), "METER", "EXIT-A"))
    with pytest.raises(ForwardValidationError):
        ledger.substitute_location(LocationSubstitution(hour, "EXIT-A", "EXIT-Z", at(2027, 1, 5)))


# -- 9.1 warehouse and registry ------------------------------------------------------------


def test_warehouse_and_registry_transfers():
    terms = WarehouseTerms("LME-ROTTERDAM-1", approved_warehouses=frozenset({"LME-ROTTERDAM-2"}), brand_or_grade="CU-A")
    tonnes = QuantityAmount(500, "t")
    delivery = ForwardDelivery.open(warehouse_obligation("WH-1", "FWD-1", tonnes, window(), terms))
    delivery = record_warehouse_transfer(delivery, terms, delivery_id="WAR-1", entitlement_reference="WARRANT-778",
                                         quantity=tonnes, transferred_at=at(2027, 3, 2), source_id="LME")
    # A warrant transfer is accepted on transfer under the shared lifecycle rules.
    assert delivery.delivered == tonnes and delivery.status(as_of=at(2027, 3, 3)) is ForwardDeliveryStatus.ACCEPTED
    with pytest.raises(ForwardValidationError, match="approved"):
        record_warehouse_transfer(delivery, terms, delivery_id="WAR-2", entitlement_reference="W", quantity=tonnes,
                                  transferred_at=at(2027, 3, 2), source_id="LME", warehouse_id="OTHER")
    registry = RegistryTerms("EU-REGISTRY", "ACC-SELLER", "ACC-BUYER", frozenset({"EUA"}), frozenset({2026, 2027}))
    units = QuantityAmount(10_000, "t")
    allowance = ForwardDelivery.open(registry_obligation("REG-1", "FWD-1", units, window(), registry))
    good = RegistryUnits("EUA", 2027, "ACC-SELLER", "ACC-BUYER")
    allowance = record_registry_transfer(allowance, registry, good, delivery_id="TX-1", transfer_reference="TX-1",
                                         quantity=units, transferred_at=at(2027, 3, 3), source_id="REGISTRY")
    assert allowance.delivered == units
    with pytest.raises(ForwardValidationError, match="vintage"):
        record_registry_transfer(allowance, registry, replace(good, vintage=2019), delivery_id="TX-2",
                                 transfer_reference="TX-2", quantity=units, transferred_at=at(2027, 3, 3),
                                 source_id="REGISTRY")


# -- independent title, risk, inspection, acceptance -------------------------------------


def test_title_and_risk_transfer_are_independent_and_follow_the_terms():
    terms = shared.CommercialDeliveryTerms(
        deliverer=SELLER, recipient=BUYER,
        title=TitleTransferConvention(trigger="payment", transfer_point="TERM-A", requires_payment=True),
        risk=RiskTransferConvention(trigger="flange_passage", transfer_point="TERM-A flange"),
        documentation=DeliveryDocumentationConvention(requirements=("bill_of_lading", "quality_certificate")),
    )
    delivery = deliver(ForwardDelivery.open(obligation(terms=terms)))
    risked = record_risk(delivery, trigger="flange_passage", transferred_at=at(2027, 3, 3), from_party="SELLER",
                         to_party="BUYER", source_id="TERMINAL")
    assert risked.state.risk_transferred and not risked.state.title_transferred
    with pytest.raises(ForwardValidationError, match="payment evidence"):
        record_title(risked, trigger="payment", transferred_at=at(2027, 3, 20), from_party="SELLER", to_party="BUYER",
                     source_id="BANK")
    with pytest.raises(ForwardValidationError, match="passes on"):
        record_title(risked, trigger="delivery", transferred_at=at(2027, 3, 3), from_party="SELLER", to_party="BUYER",
                     source_id="X")
    titled = record_title(risked, trigger="payment", transferred_at=at(2027, 3, 20), from_party="SELLER",
                          to_party="BUYER", source_id="BANK", payment_reference="PAY-1")
    assert titled.state.title_transferred
    assert missing_documents(titled) == ("bill_of_lading", "quality_certificate")
    documented = record_document(titled, category="bill_of_lading", document_id="BL-1", occurred_at=at(2027, 3, 3),
                                 issuer_id="MASTER", source_id="CARRIER")
    assert missing_documents(documented) == ("quality_certificate",)


def test_acceptance_needs_a_passed_inspection_when_required():
    delivery = deliver(ForwardDelivery.open(obligation(inspection_required=True, acceptance_required=True)))
    assert delivery.status(as_of=at(2027, 3, 4)) is ForwardDeliveryStatus.AWAITING_INSPECTION
    with pytest.raises(ForwardValidationError, match="inspection"):
        accept(delivery, delivery_id="D1", accepted_at=at(2027, 3, 7), accepted_by="BUYER", source_id="B")
    failed = record_inspection(delivery, inspection(passed=False), source_id="SURVEYOR")
    assert failed.status(as_of=at(2027, 3, 7)) is ForwardDeliveryStatus.AWAITING_INSPECTION
    rejected = reject(failed, delivery_id="D1", reason="off-specification", rejected_at=at(2027, 3, 7),
                      rejected_by="BUYER", source_id="B")
    assert rejected.status(as_of=at(2027, 3, 8)) is ForwardDeliveryStatus.REJECTED
    passed = record_inspection(delivery, inspection(), source_id="SURVEYOR")
    accepted = accept(passed, delivery_id="D1", accepted_at=at(2027, 3, 7), accepted_by="BUYER", source_id="B")
    assert accepted.status(as_of=at(2027, 3, 8)) is ForwardDeliveryStatus.ACCEPTED


# -- 9.4 statuses ----------------------------------------------------------------------------


def test_status_progression_through_nomination_and_delivery():
    requirement = NominationRequirement("BUYER", fields=("quantity",), notice=timedelta(days=10))
    delivery = ForwardDelivery.open(obligation(nomination=requirement, inspection_required=True))
    seen = [delivery.status(as_of=at(2027, 2, 1))]
    delivery = delivery.with_nomination(DeliveryNomination("N1", "OB1", "BUYER", at(2027, 2, 2), bbl(100_000)))
    seen.append(delivery.status(as_of=at(2027, 2, 3)))
    delivery = delivery.with_decision(NominationDecision("N1", "confirmed", at(2027, 2, 4)))
    seen.append(delivery.status(as_of=at(2027, 2, 5)))
    delivery = delivery.commence(started_at=at(2027, 3, 2), source_id="TERMINAL")
    seen.append(delivery.status(as_of=at(2027, 3, 2)))
    delivery = deliver(delivery, quantity=60_000)
    seen.append(delivery.status(as_of=at(2027, 3, 4)))
    seen.append(delivery.status(as_of=at(2027, 3, 12)))
    delivery = deliver(delivery, "D2", 40_000, day=5)
    seen.append(delivery.status(as_of=at(2027, 3, 6)))
    delivery = record_inspection(delivery, inspection(delivery_id="D2"), source_id="SURVEYOR")
    seen.append(delivery.status(as_of=at(2027, 3, 7)))
    assert seen == ["awaiting_nomination", "nominated", "confirmed", "in_progress", "in_progress",
                    "partially_delivered", "awaiting_inspection", "delivered"]
    scheduled = ForwardDelivery.open(obligation())
    assert scheduled.status(as_of=at(2027, 2, 1)) is ForwardDeliveryStatus.SCHEDULED


def test_obligation_level_statuses_reuse_lifecycle_obligation_status():
    delivery = deliver(ForwardDelivery.open(obligation()), quantity=50_000)
    disputed = dispute(delivery, at=at(2027, 3, 4), reason="quantity disagreement")
    assert disputed.status(as_of=at(2027, 3, 5)) is ForwardDeliveryStatus.DISPUTED
    assert disputed.status(as_of=at(2027, 3, 3)) is ForwardDeliveryStatus.IN_PROGRESS
    resolved = resolve_dispute(disputed, at=at(2027, 3, 6), reason="settled by survey")
    assert resolved.status(as_of=at(2027, 3, 7)) is ForwardDeliveryStatus.IN_PROGRESS
    assert fail(delivery, at=at(2027, 3, 12), reason="supplier default").status() is ForwardDeliveryStatus.FAILED
    cancelled = cancel(ForwardDelivery.open(obligation()), at=at(2027, 2, 1), reason="mutual agreement")
    assert cancelled.status() is ForwardDeliveryStatus.CANCELLED
    with pytest.raises(ForwardValidationError, match="already cancelled"):
        deliver(cancelled)
    netted = extinguish(ForwardDelivery.open(obligation()), at=at(2027, 2, 1), by="netting", reason="book-out")
    assert netted.status() is ForwardDeliveryStatus.EXTINGUISHED
    assert netted.status_changes[0].extinguished_by == "netting"


def test_instrument_level_delivery_state_comes_from_obligation_statuses():
    S = ForwardDeliveryStatus
    assert instrument_delivery_state([S.SCHEDULED, S.CONFIRMED]) is DeliveryState.PENDING
    assert instrument_delivery_state([S.IN_PROGRESS, S.SCHEDULED]) is DeliveryState.IN_PROGRESS
    assert instrument_delivery_state([S.ACCEPTED, S.SCHEDULED]) is DeliveryState.PARTIAL
    assert instrument_delivery_state([S.ACCEPTED, S.EXTINGUISHED]) is DeliveryState.COMPLETE
    assert instrument_delivery_state([S.ACCEPTED, S.DISPUTED]) is DeliveryState.PARTIAL
    assert instrument_delivery_state([S.CANCELLED]) is DeliveryState.NOT_APPLICABLE
    assert len(list(ForwardDeliveryStatus)) == 14

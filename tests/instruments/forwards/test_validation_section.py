"""Section 27: forward validation and exceptions, plus the section 26 follow-ups."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest

import commodex.instruments.forwards as fwd
from commodex.instruments.base import exceptions as base_errors
from commodex.instruments.forwards import (
    CommodityReference,
    ForwardContext,
    ForwardDeliveryTerms,
    ForwardInstrument,
    ForwardQuantityTerms,
    ForwardSettlementTerms,
    PartyReference,
    SpecificationReference,
)
from commodex.instruments.forwards import contracts as c
from commodex.instruments.forwards import exceptions as e
from commodex.instruments.forwards import lifecycle as lc
from commodex.instruments.forwards import pricing as p
from commodex.instruments.forwards import structures as st
from commodex.instruments.forwards.factory import FAMILIES, ForwardFactory
from commodex.instruments.forwards.freight.forward_freight import FreightForward
from commodex.instruments.forwards.registry import (
    ForwardRegistry,
    ForwardRegistryLookupError,
)
from commodex.instruments.forwards.resolution import ResolutionInputs, resolve_forward
from commodex.instruments.forwards.validation import (
    IssueKind,
    ValidationCategory,
    validate_construction,
    validate_forward,
)
from commodex.instruments.lifecycle.delivery.types import DeliveryRecord
from commodex.instruments.observables.types import ObservableReference, ObservationKey

TRADE = date(2027, 1, 4)
QUOTE = {"currency": "USD", "quotation_unit": "USD/bbl"}
AS_OF = datetime(2027, 1, 15, tzinfo=UTC)
PARTIES = {"buyer": PartyReference(party_id="BUYER"), "seller": PartyReference(party_id="SELLER"),
           "payment_date": date(2027, 3, 10)}
A = c.PriceFixing(name="A", reference=ObservableReference(observable_id="BRENT"),
                  key=ObservationKey(observation_date=date(2027, 1, 29)))

SPEC_NAMES = ["ForwardInstrumentError", "ForwardValidationError", "ForwardResolutionError", "InvalidForwardContractError", "InvalidForwardPriceError", "InvalidForwardQuantityError", "InvalidForwardPeriodError", "InvalidForwardSettlementError", "InvalidForwardDeliveryError", "UnsupportedForwardTypeError", "UnsupportedForwardConventionError", "MissingForwardSpecificationError", "MissingForwardFixingError", "MissingForwardReferenceError", "MissingDeliveryScheduleError", "ForwardQuantityToleranceError", "ForwardAllocationError", "InvalidForwardElectionError", "InvalidNominationError", "FlexibilityConstraintError", "IncompatibleForwardLegError", "InvalidForwardStripError", "OverlappingDeliveryPeriodError", "IncompatibleBasisReferenceError", "InvalidForwardAmendmentError", "InvalidForwardTerminationError", "UnresolvedForwardError", "ForwardSerialisationError", "DuplicateForwardRegistrationError"]


def instrument(pricing, *, quantity=1000, iid="F1", **changes):
    inst = ForwardInstrument(
        instrument_id=iid, commodity=CommodityReference(commodity_id="OIL"),
        specification=SpecificationReference(specification_id="OIL-SPEC"), trade_date=TRADE,
        quantity_terms=ForwardQuantityTerms(quantity=quantity, unit="bbl"), pricing_terms=pricing,
        delivery_terms=ForwardDeliveryTerms(delivery_start=date(2027, 2, 1), delivery_end=date(2027, 2, 28)),
        settlement_terms=ForwardSettlementTerms(settlement_method="physical", settlement_currency="USD"),
        maturity_date=date(2027, 2, 28),
    )
    return replace(inst, **changes) if changes else inst


def fixed(**kw):
    return c.deliverable(instrument(p.fixed_price(75, **QUOTE), **kw), direction="buy")


def paid_early(iid="F1", price=75):
    """Constructs fine, but pays before the trade date: a temporal fault."""
    inst = instrument(p.fixed_price(price, **QUOTE), iid=iid)
    return replace(inst, periods=replace(inst.periods, payment_dates=(date(2026, 12, 1),)))


def floating():
    return c.deliverable(instrument(p.differential_price(A, 2, **QUOTE)), direction="buy")


class Records:
    def __init__(self, *records):
        self.records = records

    def get_delivery_records(self, instrument, *, context):
        return self.records


def delivery(did, qty, status="completed", rejected="0"):
    return DeliveryRecord(delivery_id=did, instrument_id="F1", quantity=D(qty), quantity_unit="bbl",
                          delivered_at=datetime(2027, 1, 10, tzinfo=UTC), delivery_location="Hub", status=status,
                          rejected_quantity=D(rejected))


class TestExceptions:
    def test_spec_tree_and_shared_bases(self) -> None:
        for name in SPEC_NAMES:
            cls = getattr(e, name)
            assert issubclass(cls, e.ForwardInstrumentError) and getattr(fwd, name) is cls
        assert e.ForwardInstrumentError is e.ForwardError
        # Shared Base errors with the same meaning are reused as bases.
        assert issubclass(e.InvalidForwardQuantityError, base_errors.InvalidInstrumentQuantityError)
        assert issubclass(e.IncompatibleForwardLegError, base_errors.IncompatibleInstrumentLegError)
        assert issubclass(e.UnsupportedForwardTypeError, base_errors.UnsupportedInstrumentCapabilityError)
        assert issubclass(e.ForwardSerialisationError, base_errors.InstrumentSerialisationError)
        # Awaiting information is never an invalid contract.
        for missing in (e.MissingForwardFixingError, e.UnresolvedForwardError, e.MissingForwardSpecificationError):
            assert issubclass(missing, e.MissingForwardInputError)
            assert not issubclass(missing, e.ForwardValidationError)
        assert not issubclass(e.UnsupportedForwardTypeError, e.ForwardValidationError)
        from commodex.instruments.forwards import registry
        assert registry.DuplicateForwardRegistrationError is e.DuplicateForwardRegistrationError
        assert issubclass(ForwardRegistryLookupError, e.MissingForwardReferenceError)
        assert e.OverlappingDeliveryPeriodError("x").code == "FWD_OVERLAPPING_PERIOD"

    def test_factory_raises_specific_errors(self) -> None:
        with pytest.raises(e.UnsupportedForwardTypeError):
            ForwardFactory.sector("whale_oil", direction="buy")
        with pytest.raises(e.InvalidForwardQuantityError):
            ForwardFactory.create(commodity="OIL", instrument_id="X", trade_date=TRADE, specification="S",
                                  quantity=10, pricing=p.fixed_price(70, **QUOTE))


class TestValidationKinds:
    def test_awaiting_a_fixing_is_valid_but_incomplete(self) -> None:
        report = validate_forward(resolve_forward(floating(), ForwardContext(as_of=AS_OF), ResolutionInputs(**PARTIES)))
        assert report.is_valid and not report.is_complete and report.is_performing
        market = report.of_kind(IssueKind.INCOMPLETE_MARKET_DATA)
        assert market and market[0].category is ValidationCategory.PRICING and market[0].due == date(2027, 1, 29)
        with pytest.raises(e.MissingForwardFixingError):
            report.raise_for_incomplete()
        report.raise_for_invalid()  # nothing invalid

    def test_fully_determined_fixed_forward(self) -> None:
        report = validate_forward(resolve_forward(fixed(), ForwardContext(as_of=AS_OF), ResolutionInputs(**PARTIES)))
        assert report.is_valid and report.is_complete, report.issues

    def test_structural_problems_are_invalid_with_typed_errors(self) -> None:
        bad = paid_early()
        report = validate_forward(bad)
        assert not report.is_valid and report.invalid[0].category is ValidationCategory.TEMPORAL
        with pytest.raises(e.InvalidForwardPeriodError):
            report.raise_for_invalid()
        with pytest.raises(e.InvalidForwardPeriodError):
            validate_forward(bad, strict=True)
        built, failed = validate_construction(
            ForwardFactory.create, commodity="OIL", instrument_id="X", trade_date=TRADE, specification="S",
            quantity=10, pricing=p.fixed_price(70, **QUOTE))
        assert built is None and failed.invalid[0].category is ValidationCategory.QUANTITY

    def test_non_performance_is_separate_from_invalidity(self) -> None:
        provider = Records(delivery("D1", 600), delivery("D2", 400, status="rejected", rejected="400"))
        result = resolve_forward(fixed(), ForwardContext(as_of=AS_OF, delivery_provider=provider),
                                 ResolutionInputs(**PARTIES))
        report = validate_forward(result)
        assert report.is_valid and not report.is_performing
        failure, = report.of_kind(IssueKind.NON_PERFORMANCE)
        assert failure.reference == "D2" and "400 bbl rejected" in failure.message

    def test_conflicting_external_records(self) -> None:
        contract = fixed()
        confirmed = replace(contract.instrument, quantity_terms=ForwardQuantityTerms(quantity=1200, unit="bbl"))
        report = validate_forward(contract, confirmed_terms=confirmed)
        assert report.is_valid and report.has_conflicts and not report.is_complete
        assert "quantity_terms" in report.of_kind(IssueKind.CONFLICTING_RECORD)[0].message
        provider = Records(delivery("D1", 600), delivery("D1", 650))
        result = resolve_forward(fixed(), ForwardContext(as_of=AS_OF, delivery_provider=provider),
                                 ResolutionInputs(**PARTIES))
        assert validate_forward(result).has_conflicts

    def test_overdue_requirements_stay_open_events(self) -> None:
        late = datetime(2027, 2, 5, tzinfo=UTC)  # fixing A was due 29 Jan and never supplied
        report = validate_forward(resolve_forward(floating(), ForwardContext(as_of=late), ResolutionInputs(**PARTIES)))
        overdue, = report.overdue
        assert overdue.kind is IssueKind.INCOMPLETE_MARKET_DATA and "overdue since 2027-01-29" in overdue.message
        assert report.is_valid and report.is_performing  # late is not a breach

    def test_conversions_turn_warnings_off_or_into_errors(self) -> None:
        tonnes = c.deliverable(instrument(p.fixed_price(500, currency="USD", quotation_unit="USD/t")),
                               direction="buy")
        assert validate_forward(tonnes).warnings
        assert not validate_forward(tonnes, quantity_conversion=D("7.33")).warnings
        strict = validate_forward(tonnes, require_conversions=True)
        assert not strict.is_valid and strict.invalid[0].category is ValidationCategory.PRICING

    def test_unsupported_input(self) -> None:
        with pytest.raises(e.UnsupportedForwardTypeError):
            validate_forward(object())


class TestCategories:
    def test_specification_and_historical(self) -> None:
        contract = fixed()
        missing = validate_forward(contract, require_specification=True)
        assert missing.is_valid and missing.of_kind(IssueKind.INCOMPLETE_MARKET_DATA)[0].category is (
            ValidationCategory.SPECIFICATION)

        class Spec:  # the fields the checks read
            commodity_id, product_id, quality, delivery = "GAS", None, None, None
            specification_id, version = "OIL-SPEC", "3"

            def is_effective(self, day, *, as_of=None):
                return as_of is None or as_of >= datetime(2027, 2, 1, tzinfo=UTC)

        report = validate_forward(contract, specification=Spec(), as_of=AS_OF)
        cats = {i.category for i in report.invalid}
        assert ValidationCategory.SPECIFICATION in cats and ValidationCategory.HISTORICAL in cats
        resolved = resolve_forward(contract, ForwardContext(as_of=AS_OF), ResolutionInputs(**PARTIES))
        early = validate_forward(resolved, as_of=datetime(2027, 1, 10, tzinfo=UTC))
        assert any("after the validation time" in i.message for i in early.invalid)

    def test_lifecycle_amendments_against_settled_periods(self) -> None:
        original = instrument(p.fixed_price(75, **QUOTE))
        amendment = lc.ForwardAmendment(
            amendment_id="A1", kind="quantity", reason="more volume", effective_date=date(2027, 1, 20),
            recorded_at=datetime(2027, 1, 18, tzinfo=UTC), affected_periods=("2027-02",),
            amended_terms=replace(original, version=2, quantity_terms=ForwardQuantityTerms(quantity=1200, unit="bbl")))
        record = lc.ContractTermsRecord.open(original, recorded_at=datetime(2027, 1, 4, tzinfo=UTC)).amend(amendment)
        assert validate_forward(original, terms_record=record).is_valid
        # Settled before the amendment was recorded: retrospective, so invalid.
        report = validate_forward(original, terms_record=record,
                                  settled_periods={"2027-02": datetime(2027, 1, 17, tzinfo=UTC)})
        issue, = report.in_category(ValidationCategory.LIFECYCLE)
        assert issue.reference == "A1"
        with pytest.raises(e.InvalidForwardAmendmentError):
            report.raise_for_invalid()
        # Settled after the amendment was recorded: not retrospective.
        assert validate_forward(original, terms_record=record,
                                settled_periods={"2027-02": datetime(2027, 1, 25, tzinfo=UTC)}).is_valid
        # Settlement time unknown: a warning that asks for it.
        unknown = validate_forward(original, terms_record=record, settled_periods=("2027-02",))
        assert unknown.is_valid and "give the settlement time" in unknown.warnings[0].message
        later = validate_forward(original, terms_record=record, as_of=AS_OF)
        assert later.is_valid and later.warnings[0].reference == "A1"  # recorded after the validation time

    def test_structure_validated_leg_by_leg(self) -> None:
        buy = st.StructureLeg(leg_id="BUY", contract=floating(), **{k: PARTIES[k] for k in ("buyer", "seller")})
        bad = c.deliverable(paid_early("F2", 85), direction="sell")
        sell = st.StructureLeg(leg_id="SELL", contract=bad, buyer=PartyReference(party_id="MILL"),
                               seller=PARTIES["buyer"])
        report = validate_forward(st.multi_leg("PKG", [buy, sell]))
        assert {i.leg_id for i in report.invalid} == {"SELL"}
        with pytest.raises(e.InvalidForwardPeriodError, match=r"\[SELL\]"):
            report.raise_for_invalid()

    def test_temporal_and_custom_checks(self) -> None:
        assert validate_forward(paid_early(), categories=["pricing", "quantity"]).is_valid  # temporal not run

        def house_rule(target):
            if target.instrument.quantity_terms.quantity > 500:
                raise e.FlexibilityConstraintError("House limit is 500 bbl")
            return ()

        custom = validate_forward(fixed(), checks={"flexibility": house_rule}, categories=["flexibility"])
        assert custom.invalid[0].error_type is e.FlexibilityConstraintError


class TestSection26FollowUps:
    def test_registry_latest_and_freight_wrapper_and_exports(self) -> None:
        registry = ForwardRegistry()
        registry.register("pricing", "fixed", p.fixed_price, version="2")
        registry.register("pricing", "fixed", p.floating_price, version="10")
        with pytest.raises(ForwardRegistryLookupError, match="latest=True"):
            registry.get("pricing", "fixed")
        assert registry.get("pricing", "fixed", latest=True) is p.floating_price  # 10 > 2 numerically
        assert FAMILIES["freight"].wrapper is FreightForward
        assert fwd.ForwardFactory is ForwardFactory and fwd.validate_forward is validate_forward
        assert fwd.ForwardRegistry is ForwardRegistry

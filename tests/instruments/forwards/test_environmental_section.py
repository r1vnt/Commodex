"""Section 18: environmental forwards."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest

from commodex.instruments.forwards import (
    CommodityReference,
    ForwardDeliveryTerms,
    ForwardInstrument,
    ForwardQuantityTerms,
    ForwardSettlementTerms,
    ForwardValidationError,
    SpecificationReference,
)
from commodex.instruments.forwards import contracts as c
from commodex.instruments.forwards import environmental as env
from commodex.instruments.forwards import pricing as p
from commodex.instruments.forwards.quantities import QuantityAmount
from commodex.instruments.observables.entitlements import EntitlementIssuanceObservation
from commodex.instruments.observables.types import ObservableReference, ObservationKey

TRADE = date(2026, 11, 2)
T = "tCO2e"


def q(value, unit=T) -> QuantityAmount:
    return QuantityAmount(value, unit)


def instrument(*, quantity=50000, unit=T, method="physical", start=date(2027, 1, 1), end=date(2027, 12, 31)):
    terms = p.fixed_price(20, currency="USD", quotation_unit=f"USD/{unit}")
    return ForwardInstrument(
        instrument_id="E", commodity=CommodityReference(commodity_id="VCU"),
        specification=SpecificationReference(specification_id="VCU-SPEC"), trade_date=TRADE,
        quantity_terms=ForwardQuantityTerms(quantity=quantity, unit=unit), pricing_terms=terms,
        delivery_terms=ForwardDeliveryTerms(delivery_start=start, delivery_end=end),
        settlement_terms=ForwardSettlementTerms(settlement_method=method, settlement_currency="USD"),
        maturity_date=end,
    )


def contract(**terms):
    inst = instrument(**terms)
    if terms.get("method") != "cash":
        return c.deliverable(inst, direction="buy")
    fixing = c.PriceFixing(name="IDX", reference=ObservableReference(observable_id="IDX"),
                           key=ObservationKey(observation_date=date(2027, 12, 31)))
    return c.cash_settled(inst, reference=p.indexed_price(fixing, currency="USD", quotation_unit=f"USD/{T}"),
                          direction="buy")


CRITERIA = env.EligibilityCriteria(
    programme_id="VCS", registry_id="VERRA", vintages=env.VintageRange(2024, 2027), projects=("P1", "P2"),
    excluded_methodologies=("VM0007",),
)


def batch(bid="B1", qty=30000, *, issued=date(2027, 4, 1), vintage=2026, project="P1", unit=T,
          verification="verified", **extra):
    return env.CertificateBatch(batch_id=bid, programme_id=extra.pop("programme", "VCS"),
                                registry_id=extra.pop("registry", "VERRA"), quantity=q(qty, unit), vintage=vintage,
                                project_id=project, verification=verification, issued_on=issued, **extra)


def future(**extra):
    terms = {"contract": contract(), "criteria": CRITERIA, "source": "future_issuance",
                 "expected_issuance_start": date(2027, 1, 1), "expected_issuance_end": date(2027, 6, 30)}
    terms.update(extra)
    return env.CarbonOffsetForward(**terms)


def issued(rid, b, *, on=date(2027, 4, 2), confirmed=True):
    return env.IssuanceRecord(record_id=rid, batch=b, reported_on=on, confirmed=confirmed, source="registry")


def transfer(rid, b, qty, on=date(2027, 5, 1)):
    return env.TransferRecord(record_id=rid, batch=b, quantity=q(qty, b.quantity.unit), transferred_on=on,
                              registry_reference=f"TX-{rid}")


# --------------------------------------------------------------------------- 18.2 eligibility


class TestEligibility:
    def test_criteria(self) -> None:
        assert CRITERIA.problems(batch()) == ()
        bad = batch(vintage=2020, project="P9", methodology="VM0007", verification=None, programme="GS",
                    compliance_period="2027")
        assert len(CRITERIA.problems(bad)) == 5  # programme, vintage, project, methodology, verification
        with pytest.raises(ForwardValidationError):
            env.EligibilityCriteria(programme_id="VCS", registry_id="VERRA", methodologies=("A",),
                                    excluded_methodologies=("A",))

    def test_forward_terms(self) -> None:
        with pytest.raises(ForwardValidationError):
            env.CarbonOffsetForward(contract=contract(method="cash"), criteria=CRITERIA)
        with pytest.raises(ForwardValidationError):  # future issuance needs an expected issuance period
            env.CarbonOffsetForward(contract=contract(), criteria=CRITERIA, source="future_issuance")
        with pytest.raises(ForwardValidationError):
            future(minimum_issued=q(60000))
        with pytest.raises(ForwardValidationError):
            env.CarbonOffsetForward(contract=contract(), criteria=CRITERIA, source="conditional")
        forward = future()
        assert (forward.transfer_start, forward.transfer_end) == (date(2027, 1, 1), date(2027, 12, 31))


# --------------------------------------------------------------------------- 18.3 issuance and delivery


class TestFutureIssuance:
    def test_commitment_expected_confirmed_transferred(self) -> None:
        forward = future()
        forecast = env.ExpectedIssuance(record_id="F1", quantity=q(50000), expected_on=date(2027, 4, 1),
                                        source="project developer")
        before = env.environmental_position(forward, as_of=date(2027, 3, 1), expected=[forecast])
        assert before.status is env.DeliveryStatus.AWAITING_ISSUANCE
        assert (before.committed, before.expected_issuance, before.confirmed_issuance, before.deliverable_now) == (
            q(50000), q(50000), q(0), q(0))

        b1 = batch()
        provisional = env.environmental_position(forward, as_of=date(2027, 4, 10), expected=[forecast],
                                                 issuances=[issued("I0", b1, confirmed=False)])
        assert provisional.reported_issuance == q(30000) and provisional.deliverable_now == q(0)

        records = {"expected": [forecast], "issuances": [issued("I1", b1)]}
        confirmed = env.environmental_position(forward, as_of=date(2027, 4, 10), **records)
        assert confirmed.status is env.DeliveryStatus.PARTIALLY_ISSUED
        assert confirmed.deliverable_now == q(30000)

        moved = env.environmental_position(forward, as_of=date(2027, 5, 10), transfers=[transfer("T1", b1, 20000)],
                                           **records)
        assert moved.status is env.DeliveryStatus.PARTIALLY_TRANSFERRED
        assert (moved.committed, moved.confirmed_issuance, moved.delivered, moved.outstanding,
                moved.deliverable_now) == (q(50000), q(30000), q(20000), q(30000), q(10000))

    def test_partial_issuance_rules(self) -> None:
        records = {"issuances": [issued("I1", batch(qty=45000))]}
        after = date(2027, 7, 15)
        reduced = env.environmental_position(future(), as_of=after, **records)
        assert reduced.obligation == q(45000) and reduced.committed == q(50000)
        kept = env.environmental_position(future(partial_issuance="replace"), as_of=after, **records)
        assert kept.obligation == q(50000)
        failed = env.environmental_position(future(minimum_issued=q(48000)), as_of=after, **records)
        assert failed.status is env.DeliveryStatus.ISSUANCE_FAILED and failed.obligation == q(0)
        early = env.environmental_position(future(), as_of=date(2027, 5, 1), **records)
        assert early.obligation == q(50000)  # the issuance period is still open

    def test_rejected_transfers(self) -> None:
        forward = future()
        unissued = batch("B2", issued=None)
        wrong = batch("B3", project="P9")
        position = env.environmental_position(forward, as_of=date(2027, 6, 1), transfers=[
            transfer("T1", unissued, 100), transfer("T2", wrong, 100),
            transfer("T3", batch("B4"), 100, on=date(2026, 12, 1))])
        assert position.transferred == q(0)
        assert set(position.rejected) >= {"T1", "T2", "T3"}

    def test_invalidation_replacement_and_compensation(self) -> None:
        forward = future(replacement_days=30, compensation=env.CompensationTerms(
            method="fixed_per_unit", per_unit=10, reference="Clause 9"))
        b1 = batch(qty=50000)
        base = {"issuances": [issued("I1", b1)], "transfers": [transfer("T1", b1, 50000)]}
        loss = env.InvalidationRecord(record_id="X1", batch_id="B1", quantity=q(5000),
                                      invalidated_on=date(2027, 8, 1), reason="reversal")
        open_ = env.environmental_position(forward, as_of=date(2027, 8, 15), invalidations=[loss], **base)
        assert (open_.delivered, open_.outstanding, open_.shortfall) == (q(45000), q(5000), q(0))
        late = env.environmental_position(forward, as_of=date(2027, 9, 15), invalidations=[loss], **base)
        assert late.replacement_overdue == q(5000) and late.compensation.amount == 50000
        swap = env.ReplacementRecord(record_id="R1", invalidation_id="X1",
                                     transfer=transfer("T2", batch("B5", 5000, project="P2"), 5000, on=date(2027, 8, 20)))
        fixed = env.environmental_position(forward, as_of=date(2027, 9, 15), invalidations=[loss],
                                           replacements=[swap], **base)
        assert fixed.status is env.DeliveryStatus.DELIVERED and fixed.compensation is None

    def test_shortfall_after_transfer_period(self) -> None:
        forward = env.CarbonOffsetForward(contract=contract(), criteria=CRITERIA, compensation=env.CompensationTerms(
            method="replacement_cost", per_unit=1, reference="Clause 9"))
        position = env.environmental_position(forward, as_of=date(2028, 1, 5), replacement_price=25,
                                              transfers=[transfer("T1", batch(qty=40000), 40000)])
        assert position.status is env.DeliveryStatus.SHORTFALL
        assert position.shortfall == q(10000) and position.compensation.amount == 260000

    def test_conditional(self) -> None:
        forward = env.CarbonOffsetForward(contract=contract(), criteria=CRITERIA, source="conditional",
                                          conditions=("corresponding_adjustment", "registry_approval"),
                                          condition_deadline=date(2027, 6, 30))
        approve = env.ConditionRecord(condition="registry_approval", satisfied=True, recorded_on=date(2027, 3, 1),
                                      source="registry")
        pending = env.environmental_position(forward, as_of=date(2027, 4, 1), conditions=[approve])
        assert pending.status is env.DeliveryStatus.AWAITING_CONDITIONS and pending.deliverable_now == q(0)
        lapsed = env.environmental_position(forward, as_of=date(2027, 7, 1), conditions=[approve])
        assert lapsed.status is env.DeliveryStatus.CONDITION_FAILED and lapsed.obligation == q(0)
        refused = env.ConditionRecord(condition="corresponding_adjustment", satisfied=False,
                                      recorded_on=date(2027, 4, 2), source="host country")
        assert env.environmental_position(forward, as_of=date(2027, 4, 5), conditions=[approve, refused]).status \
            is env.DeliveryStatus.CONDITION_FAILED
        met = env.ConditionRecord(condition="corresponding_adjustment", satisfied=True,
                                  recorded_on=date(2027, 4, 2), source="host country")
        assert env.environmental_position(forward, as_of=date(2027, 4, 5), conditions=[approve, met]
                                          ).deliverable_now == q(50000)

    def test_retirement(self) -> None:
        forward = env.CarbonOffsetForward(contract=contract(), criteria=CRITERIA, retirement=env.RetirementInstruction(
            kind="retirement", beneficiary="Buyer plc", deadline=date(2027, 12, 31)))
        b1 = batch(qty=50000)
        retired = env.RetirementRecord(record_id="RT1", batch_id="B1", quantity=q(30000), kind="retirement",
                                       retired_on=date(2027, 6, 1), registry_reference="RET-1")
        position = env.environmental_position(forward, as_of=date(2027, 7, 1), transfers=[transfer("T1", b1, 50000)],
                                              retirements=[retired])
        assert position.retirement_outstanding == q(20000)

    def test_issuance_from_observation(self) -> None:
        observation = EntitlementIssuanceObservation(
            issuance_id="ISS-1", entitlement_reference="B1", entitlement_kind="carbon_credit",
            registry_reference="VERRA", issued_quantity=D(30000), unit=T,
            issued_at=datetime(2027, 4, 1, tzinfo=UTC), vintage_year=2026, status="final")
        record = env.issuance_from_observation(observation, programme_id="VCS", project_id="P1",
                                               verification="verified")
        assert record.confirmed and record.batch.issued_on == date(2027, 4, 1)
        assert env.environmental_position(future(), as_of=date(2027, 4, 5), issuances=[record]
                                          ).confirmed_issuance == q(30000)
        provisional = EntitlementIssuanceObservation(
            issuance_id="ISS-2", entitlement_reference="B2", entitlement_kind="carbon_credit",
            registry_reference="VERRA", issued_quantity=D(1000), unit=T,
            issued_at=datetime(2027, 4, 1, tzinfo=UTC), vintage_year=2026, status="provisional")
        assert not env.issuance_from_observation(provisional, programme_id="VCS").confirmed


# --------------------------------------------------------------------------- families


EUA = env.EligibilityCriteria(programme_id="EU-ETS", registry_id="UR", compliance_periods=("2026", "2027"),
                              accepted_verification=())


class TestFamilies:
    def test_carbon_allowances(self) -> None:
        surrender = env.RetirementInstruction(kind="surrender", compliance_period="2027", deadline=date(2028, 9, 30))
        forward = env.CarbonAllowanceForward(contract=contract(), criteria=EUA, scheme="EU ETS", phase="4",
                                             retirement=surrender)
        good = batch(programme="EU-ETS", registry="UR", compliance_period="2027", verification=None,
                     attributes={"phase": "4"})
        assert forward.eligible(good)
        assert not forward.eligible(batch(programme="EU-ETS", registry="UR", compliance_period="2027",
                                          verification=None, attributes={"phase": "3"}))
        with pytest.raises(ForwardValidationError):
            env.CarbonAllowanceForward(contract=contract(), criteria=CRITERIA, scheme="EU ETS")
        with pytest.raises(ForwardValidationError):
            env.CarbonAllowanceForward(contract=contract(), criteria=EUA, scheme="EU ETS", retirement=env.RetirementInstruction(
                kind="surrender", compliance_period="2027", deadline=date(2027, 9, 30)))

    def test_carbon_offsets(self) -> None:
        forward = env.CarbonOffsetForward(contract=contract(), criteria=CRITERIA, categories=("removal",),
                                          corresponding_adjustment_required=True)
        assert forward.eligible(batch(attributes={"category": "removal", "corresponding_adjustment": "yes"}))
        assert len(forward.batch_problems(batch(attributes={"category": "avoidance"}))) == 2

    def test_renewable_certificates(self) -> None:
        go = env.EligibilityCriteria(programme_id="AIB", registry_id="NL-REG", accepted_verification=())
        forward = env.RenewableCertificateForward(
            contract=contract(quantity=1000, unit="MWh"), criteria=go, certificate_kind="guarantee_of_origin",
            technologies=("wind",), countries=("NL",), production_start=date(2027, 1, 1),
            production_end=date(2027, 12, 31))
        assert forward.certificates_for(QuantityAmount(D("1234.7"), "MWh")) == QuantityAmount(1234, "MWh")
        good = batch(programme="AIB", registry="NL-REG", unit="MWh", qty=500, verification=None,
                     produced_from=date(2027, 3, 1), produced_to=date(2027, 3, 31),
                     attributes={"technology": "wind", "country": "NL"})
        assert forward.eligible(good)
        bad = batch(programme="AIB", registry="NL-REG", unit="MWh", qty=500, verification=None,
                    produced_from=date(2026, 12, 1), produced_to=date(2026, 12, 31),
                    attributes={"technology": "solar", "country": "DE"})
        assert len(forward.batch_problems(bad)) == 3
        with pytest.raises(ForwardValidationError):
            env.RenewableCertificateForward(contract=contract(), criteria=go, certificate_kind="rec")

    def test_production_linked_certificates(self) -> None:
        go = env.EligibilityCriteria(programme_id="AIB", registry_id="NL-REG", accepted_verification=())
        forward = env.RenewableCertificateForward(
            contract=contract(quantity=1000, unit="MWh"), criteria=go, certificate_kind="guarantee_of_origin",
            source="production_linked", production_share=1, expected_issuance_start=date(2027, 2, 1),
            expected_issuance_end=date(2028, 1, 31))
        output = [env.ProductionRecord(record_id=f"M{i}", quantity=QuantityAmount(v, "MWh"),
                                       period_end=date(2027, i, 28), facility="WF-1") for i, v in ((1, 300), (2, 200))]
        position = env.environmental_position(forward, as_of=date(2027, 3, 1), production=output)
        assert position.obligation == QuantityAmount(500, "MWh") and position.committed == QuantityAmount(1000, "MWh")

    def test_renewable_fuel_credits(self) -> None:
        rins = env.EligibilityCriteria(programme_id="RFS", registry_id="EMTS", accepted_verification=())
        forward = env.RenewableFuelCreditForward(contract=contract(quantity=100000, unit="count"), criteria=rins,
                                                 credit_kind="rin", categories=("D5",), also_accepted={"D5": ("D4",)})
        for category, ok in (("D5", True), ("D4", True), ("D6", False)):
            assert forward.eligible(batch(programme="RFS", registry="EMTS", unit="count", verification=None,
                                          attributes={"category": category})) is ok
        with pytest.raises(ForwardValidationError):
            env.RenewableFuelCreditForward(contract=contract(unit="count"), criteria=rins, credit_kind="rego",
                                           categories=("D5",))

    def test_biomethane_and_general_attributes(self) -> None:
        gas = env.EligibilityCriteria(programme_id="ERGaR", registry_id="DENA", accepted_verification=())
        forward = env.BiomethaneCertificateForward(contract=contract(quantity=5000, unit="MWh"), criteria=gas,
                                                   chain_of_custody="mass_balance", feedstocks=("manure",))
        ok = batch(programme="ERGaR", registry="DENA", unit="MWh", qty=100, verification=None,
                   attributes={"feedstock": "manure", "chain_of_custody": "mass_balance"})
        assert forward.eligible(ok)
        assert len(forward.batch_problems(batch(programme="ERGaR", registry="DENA", unit="MWh", qty=100,
                                                verification=None, attributes={"feedstock": "maize"}))) == 2
        plastic = env.EnvironmentalAttributeForward(
            contract=contract(), criteria=CRITERIA, attribute_type="plastic_credit",
            required_attributes={"material": "PET"}, claim_references=("plastic neutrality",))
        assert plastic.eligible(batch(attributes={"material": "PET"}))
        assert not plastic.eligible(batch(attributes={"material": "HDPE"}))


class TestEnvironmentalOptions:
    COMP = env.CompensationTerms(method="fixed_per_unit", per_unit=10, reference="Clause 9")

    def test_below_minimum_as_seller_default(self) -> None:
        records = {"issuances": [issued("I1", batch(qty=45000))]}
        released = env.environmental_position(future(minimum_issued=q(48000), compensation=self.COMP),
                                              as_of=date(2027, 7, 15), **records)
        assert released.compensation is None
        default = env.environmental_position(
            future(minimum_issued=q(48000), below_minimum="seller_default", compensation=self.COMP),
            as_of=date(2027, 7, 15), **records)
        assert default.status is env.DeliveryStatus.ISSUANCE_FAILED
        assert default.shortfall == q(50000) and default.compensation.amount == 500000

    def test_compensating_released_units(self) -> None:
        b1 = batch(qty=45000)
        records = {"issuances": [issued("I1", b1)], "transfers": [transfer("T1", b1, 45000)]}
        plain = env.environmental_position(future(compensation=self.COMP), as_of=date(2028, 1, 5), **records)
        assert plain.released == q(5000) and plain.compensation is None
        paid = env.environmental_position(future(compensation=self.COMP, compensate_released=True),
                                          as_of=date(2028, 1, 5), **records)
        assert paid.compensation.amount == 50000

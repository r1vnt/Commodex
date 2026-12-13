from datetime import date
from decimal import Decimal

import pytest

from commodex.core.conventions import settlement
from commodex.core.conventions.settlement import (
    AlternativeSettlementMechanism,
    AlternativeSettlementRequest,
    CashObligation,
    PhysicalObligation,
    SettlementElection,
    SettlementMethod,
    SettlementPeriod,
    alternative,
    default_alternative_convention,
    evaluate_alternative_settlement,
    validate_alternative_eligibility,
)


@pytest.mark.parametrize("name", alternative.__all__)
def test_public_exports(name):
    assert name in settlement.__all__
    assert getattr(settlement, name) is getattr(alternative, name)


def test_all_eight_alternative_mechanisms_have_distinct_rules():
    expected = (
        "ALTERNATIVE_DELIVERY_PROCEDURE",
        "EXCHANGE_FOR_PHYSICAL",
        "EXCHANGE_FOR_RISK",
        "EXCHANGE_FOR_RELATED_POSITIONS",
        "BOOK_TRANSFER",
        "MUTUALLY_AGREED_ALTERNATIVE_DELIVERY",
        "CASH_SUBSTITUTION",
        "CONTRACTUAL_SETTLEMENT_ELECTION",
    )
    assert tuple(m.name for m in AlternativeSettlementMechanism) == expected
    convs = {m: default_alternative_convention(m) for m in AlternativeSettlementMechanism}

    # Venue-governed exchange mechanisms require venue authorisation
    for m in (
        AlternativeSettlementMechanism.ALTERNATIVE_DELIVERY_PROCEDURE,
        AlternativeSettlementMechanism.EXCHANGE_FOR_PHYSICAL,
        AlternativeSettlementMechanism.EXCHANGE_FOR_RISK,
        AlternativeSettlementMechanism.EXCHANGE_FOR_RELATED_POSITIONS,
    ):
        assert convs[m].eligibility.requires_venue_rule_authorisation is True

    # EFP vs EFR produce genuinely distinct obligation outcomes
    assert convs[AlternativeSettlementMechanism.EXCHANGE_FOR_PHYSICAL].outcome.requires_physical_obligation is True
    assert convs[AlternativeSettlementMechanism.EXCHANGE_FOR_RISK].outcome.allows_physical_obligations is False
    assert convs[AlternativeSettlementMechanism.EXCHANGE_FOR_RISK].outcome.requires_cash_obligation is True

    # ADP requires clearing house release
    assert convs[AlternativeSettlementMechanism.ALTERNATIVE_DELIVERY_PROCEDURE].eligibility.requires_clearing_house_release is True

    # Contractual election does not require bilateral consent by default, unlike bilateral mechanisms
    assert convs[AlternativeSettlementMechanism.CONTRACTUAL_SETTLEMENT_ELECTION].eligibility.requires_mutual_consent is False
    assert convs[AlternativeSettlementMechanism.BOOK_TRANSFER].eligibility.requires_mutual_consent is True


def test_mechanisms_are_not_interchangeable_and_enforce_contractual_requirements():
    efp_conv = default_alternative_convention(
        AlternativeSettlementMechanism.EXCHANGE_FOR_PHYSICAL,
        venue_id="NYMEX",
        election_deadline=date(2026, 5, 20),
    )

    # Cannot submit an EFR request against an EFP convention
    wrong_mech = AlternativeSettlementRequest(
        request_id="req-1",
        contract_id="CLM26",
        mechanism=AlternativeSettlementMechanism.EXCHANGE_FOR_RISK,
        request_date=date(2026, 5, 19),
        initiating_party_id="party-a",
        counterparty_id="party-b",
        base_method=SettlementMethod.PHYSICAL,
        venue_id="NYMEX",
        mutual_consent_obtained=True,
        related_position_id="SWAP-1",
    )
    with pytest.raises(ValueError, match="not interchangeable"):
        validate_alternative_eligibility(efp_conv, wrong_mech)

    # Wrong venue rejected
    wrong_venue = AlternativeSettlementRequest(
        request_id="req-2",
        contract_id="CLM26",
        mechanism=AlternativeSettlementMechanism.EXCHANGE_FOR_PHYSICAL,
        request_date=date(2026, 5, 19),
        initiating_party_id="party-a",
        counterparty_id="party-b",
        base_method=SettlementMethod.PHYSICAL,
        venue_id="ICE-EUROPE",
        mutual_consent_obtained=True,
        related_position_id="PHYS-1",
        references={
            "exchange_rule_reference": "Rule 538",
            "futures_position_id": "CLM26-POS-1",
            "related_physical_position_id": "PHYS-1",
            "counterparty_consent_reference": "CONSENT-1",
        },
    )
    with pytest.raises(ValueError, match="does not match convention venue"):
        validate_alternative_eligibility(efp_conv, wrong_venue)

    # Missing mutual consent rejected
    no_consent = AlternativeSettlementRequest(
        request_id="req-3",
        contract_id="CLM26",
        mechanism=AlternativeSettlementMechanism.EXCHANGE_FOR_PHYSICAL,
        request_date=date(2026, 5, 19),
        initiating_party_id="party-a",
        counterparty_id="party-b",
        base_method=SettlementMethod.PHYSICAL,
        venue_id="NYMEX",
        mutual_consent_obtained=False,
        related_position_id="PHYS-1",
        references={
            "exchange_rule_reference": "Rule 538",
            "futures_position_id": "CLM26-POS-1",
            "related_physical_position_id": "PHYS-1",
            "counterparty_consent_reference": "CONSENT-1",
        },
    )
    with pytest.raises(ValueError, match="mutual counterparty consent"):
        validate_alternative_eligibility(efp_conv, no_consent)

    # Missing mandatory references rejected
    missing_refs = AlternativeSettlementRequest(
        request_id="req-4",
        contract_id="CLM26",
        mechanism=AlternativeSettlementMechanism.EXCHANGE_FOR_PHYSICAL,
        request_date=date(2026, 5, 19),
        initiating_party_id="party-a",
        counterparty_id="party-b",
        base_method=SettlementMethod.PHYSICAL,
        venue_id="NYMEX",
        mutual_consent_obtained=True,
        related_position_id="PHYS-1",
        references={"exchange_rule_reference": "Rule 538"},
    )
    with pytest.raises(ValueError, match="Missing mandatory contractual references"):
        validate_alternative_eligibility(efp_conv, missing_refs)


def test_adp_cash_substitution_and_contractual_election_end_to_end():
    # 1. ADP requires clearing house release
    adp_conv = default_alternative_convention(
        AlternativeSettlementMechanism.ALTERNATIVE_DELIVERY_PROCEDURE,
        venue_id="NYMEX",
    )
    adp_req_no_release = AlternativeSettlementRequest(
        request_id="adp-1",
        contract_id="CLM26",
        mechanism=AlternativeSettlementMechanism.ALTERNATIVE_DELIVERY_PROCEDURE,
        request_date=date(2026, 5, 22),
        initiating_party_id="seller",
        counterparty_id="buyer",
        base_method=SettlementMethod.PHYSICAL,
        venue_id="NYMEX",
        mutual_consent_obtained=True,
        clearing_house_released=False,
        references={
            "exchange_rule_reference": "NYMEX-ADP-200",
            "adp_agreement_reference": "ADP-AG-01",
            "clearing_house_release_reference": "CH-REL-01",
        },
    )
    with pytest.raises(ValueError, match="clearing house release"):
        validate_alternative_eligibility(adp_conv, adp_req_no_release)

    # 2. Cash substitution replaces physical obligation with CashObligation only
    cs_conv = default_alternative_convention(AlternativeSettlementMechanism.CASH_SUBSTITUTION)
    cs_req = AlternativeSettlementRequest(
        request_id="cs-1",
        contract_id="FWD-COAL-1",
        mechanism=AlternativeSettlementMechanism.CASH_SUBSTITUTION,
        request_date=date(2026, 6, 1),
        initiating_party_id="seller",
        counterparty_id="buyer",
        base_method=SettlementMethod.PHYSICAL,
        mutual_consent_obtained=True,
        references={
            "cash_substitution_basis_reference": "CLAUSE-14.2",
            "substitution_price_reference": "API2-JUN26",
        },
    )
    cash_ob = CashObligation(
        obligation_id="cs-ob-1",
        contract_id="FWD-COAL-1",
        payer_id="seller",
        receiver_id="buyer",
        due_date=date(2026, 6, 5),
        convention_id=cs_conv.convention_id,
        reference_version=cs_conv.version,
        amount=Decimal("42000.00"),
        currency="USD",
    )
    phys_ob = PhysicalObligation(
        obligation_id="p-bad",
        contract_id="FWD-COAL-1",
        payer_id="seller",
        receiver_id="buyer",
        due_date=date(2026, 6, 5),
        convention_id=cs_conv.convention_id,
        reference_version=cs_conv.version,
        quantity=Decimal("1000"),
        quantity_unit="mt",
        commodity_id="COAL",
        delivery_location="ARA",
        delivery_period=SettlementPeriod(date(2026, 6, 1), date(2026, 7, 1)),
    )
    with pytest.raises(ValueError, match="PhysicalObligation is not permitted"):
        evaluate_alternative_settlement(
            cs_conv,
            request=cs_req,
            settlement_date=date(2026, 6, 5),
            obligations=[phys_ob],
        )

    res_cs = evaluate_alternative_settlement(
        cs_conv,
        request=cs_req,
        settlement_date=date(2026, 6, 5),
        obligations=[cash_ob],
    )
    assert res_cs.method is SettlementMethod.CASH
    assert res_cs.cash_obligations == (cash_ob,)
    assert res_cs.metadata["extinguishes_original_obligation"] is True

    # 3. Contractual settlement election
    el_conv = default_alternative_convention(
        AlternativeSettlementMechanism.CONTRACTUAL_SETTLEMENT_ELECTION,
        election_deadline=date(2026, 5, 25),
    )
    election = SettlementElection(
        election_id="el-1",
        contract_id="OPT-1",
        electing_party_id="buyer",
        elected_method=SettlementMethod.CASH,
        election_date=date(2026, 5, 20),
    )
    el_req = AlternativeSettlementRequest(
        request_id="req-el-1",
        contract_id="OPT-1",
        mechanism=AlternativeSettlementMechanism.CONTRACTUAL_SETTLEMENT_ELECTION,
        request_date=date(2026, 5, 20),
        initiating_party_id="buyer",
        counterparty_id="seller",
        base_method=SettlementMethod.OPTIONAL,
        election=election,
        references={
            "contract_election_clause_reference": "SECTION-7",
            "election_notice_reference": "NOTICE-2026-05",
        },
    )
    res_el = evaluate_alternative_settlement(
        el_conv,
        request=el_req,
        settlement_date=date(2026, 6, 1),
        obligations=[cash_ob],
    )
    assert res_el.method is SettlementMethod.CASH
    assert res_el.election is election

    projected = el_conv.to_settlement_convention()
    assert projected.parameters["alternative_mechanism"] == "contractual_settlement_election"

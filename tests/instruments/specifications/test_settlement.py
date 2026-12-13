import json

import pytest

from commodex.core.conventions.benchmarks import FallbackAction, FallbackStep
from commodex.core.conventions.payment import PaymentLagRule
from commodex.instruments.specifications import (
    ProductSpecification, SettlementSpecification, SpecificationOverride,
)
from commodex.instruments.specifications.settlement import (
    AlternativeEligibilityRule, AlternativeSettlementMechanism, AveragingConvention,
    BenchmarkCorrectionPolicy, BenchmarkFallbackPolicy, HybridSettlementConvention,
    HybridSettlementLeg, PaymentTermsRule, PhysicalDeliveryMechanism, RoundingSchedule,
    SettlementConvention, SettlementCurrencyRule, SettlementElectionPolicy, SettlementEvent,
    SettlementMethod, SettlementOption, SettlementOutcome as Outcome, SettlementPriceRule,
    SettlementQuantityRule, SettlementReferenceSpecification, SettlementType, StageRoundingRule,
)


def product(terms, delivery=None):
    return ProductSpecification(
        specification_id="TEST:OIL", version="1", product_id="OIL", commodity_id="CRUDE",
        name="Synthetic oil", instrument_type="future", market_type="exchange",
        quotation={"currency": "USD"}, quantity={"unit": "bbl"}, lifecycle={"monthly": True},
        settlement=terms, delivery=delivery,
    )


def check_round_trip(spec):
    restored = ProductSpecification.from_dict(json.loads(json.dumps(spec.to_dict())))
    assert restored == spec
    assert restored.fingerprint() == spec.fingerprint()
    assert restored.settlement.outcomes == spec.settlement.outcomes


def test_election_is_not_a_bundle_of_simultaneous_obligations():
    routes = [
        SettlementOption("efp", method="physical",
                         delivery_mechanism=AlternativeSettlementMechanism.EXCHANGE_FOR_PHYSICAL),
        SettlementOption("cash", method="cash", reference=SettlementReferenceSpecification(
            SettlementPriceRule("index", benchmark_id="TEST:INDEX"))),
    ]
    policy = SettlementElectionPolicy(routes, AlternativeEligibilityRule(), "efp")
    routes.clear()
    terms = SettlementSpecification(
        method=SettlementType.OPTIONAL, election_policy=policy,
        variation=SettlementConvention("TEST:DAILY", "1", "net_cash", event="daily_variation"),
    )
    assert terms.daily_settlement_method is SettlementMethod.NET_CASH
    assert terms.final_settlement_method is SettlementMethod.OPTIONAL
    assert policy.options[1].reference.benchmark_id == "TEST:INDEX"
    assert terms.outcomes == {Outcome.CONDITIONAL_ELECTION, Outcome.PHYSICAL_DELIVERY,
                              Outcome.CASH_OBLIGATION}
    with pytest.raises(ValueError, match="delivery"):
        product(terms)
    check_round_trip(product(terms, {"region": "TEST"}))


def test_cash_terms_and_revisions():
    terms = SettlementSpecification(
        method="cash", calendar_id="TEST:CAL", settlement_lag_days=2,
        reference=SettlementReferenceSpecification(
            SettlementPriceRule("benchmark", benchmark_id="TEST:INDEX", currency="USD"),
            averaging=AveragingConvention("arithmetic_mean"),
            correction_policy=BenchmarkCorrectionPolicy(revision_window_days=3, generates_true_up=True),
            fallback_policy=BenchmarkFallbackPolicy((
                FallbackStep(1, FallbackAction.PRIOR_OBSERVATION, max_lookback_days=2),
            )),
        ),
        currency_rule=SettlementCurrencyRule("USD"), quantity_rule=SettlementQuantityRule("bbl"),
        payment_terms=PaymentTermsRule("cash_on_delivery", "delivery_date", PaymentLagRule()),
        rounding=RoundingSchedule([StageRoundingRule("average_settlement_price", decimal_places=2)]),
        payment_events=[SettlementEvent.PROVISIONAL_SETTLEMENT],
    )
    assert terms.outcomes == {Outcome.CASH_OBLIGATION, Outcome.PROVISIONAL_PAYMENT,
                              Outcome.FINAL_PAYMENT_ADJUSTMENT}
    check_round_trip(product(terms))


def test_hybrid_uses_core_legs_and_timing():
    hybrid = HybridSettlementConvention(
        "TEST:BUNDLE", "1", "multi_leg_settlement",
        [HybridSettlementLeg("title", "physical"), HybridSettlementLeg("payment", "cash")],
        settlement_lag_days=3, calendar_id="TEST:CAL",
    )
    terms = SettlementSpecification(method="hybrid", hybrid=hybrid,
                                    delivery_mechanism=PhysicalDeliveryMechanism.REGISTRY_TRANSFER)
    assert terms.settlement_lag_days == 3
    assert terms.outcomes == {Outcome.CASH_OBLIGATION, Outcome.COMMODITY_ENTITLEMENT_TRANSFER,
                              Outcome.MULTIPLE_OBLIGATIONS}
    check_round_trip(product(terms, {"registry": "TEST"}))
    with pytest.raises(ValueError, match="lag"):
        SettlementSpecification(method="hybrid", hybrid=hybrid, settlement_lag_days=1)


def test_position_target_without_live_position():
    terms = SettlementSpecification(method="position_creation", position_instrument_id="TEST:FUT")
    assert terms.outcomes == {Outcome.FUTURES_POSITION_CREATION}
    check_round_trip(product(terms))


def test_contract_override_preserves_original_and_distinguishes_intraday_variation():
    original = product(SettlementSpecification(method="cash"))
    revised = SettlementSpecification(
        method="gross_cash",
        variation=SettlementConvention("TEST:INTRA", "1", "cash", event="intraday_variation"),
    )
    override = SpecificationOverride(original.reference, "C1", {"settlement": revised}, "Agreed")
    assert original.with_override(override).settlement == revised
    assert revised.daily_settlement_method is None
    assert original.settlement.method == SettlementMethod.CASH


@pytest.mark.parametrize("kwargs", [
    {"method": "cash", "delivery_mechanism": PhysicalDeliveryMechanism.GRID_DELIVERY},
    {"method": "cash", "settlement_lag_days": -1},
    {"method": "cash", "variation": SettlementConvention("TEST:FINAL", "1", "cash")},
    {"method": "optional"}, {"method": "hybrid"},
    {"method": "physical", "delivery_mechanism": AlternativeSettlementMechanism.CASH_SUBSTITUTION},
])
def test_incompatible_terms(kwargs):
    with pytest.raises(ValueError):
        SettlementSpecification(**kwargs)


def test_conflicting_benchmarks():
    with pytest.raises(ValueError, match="benchmark"):
        SettlementReferenceSpecification(
            SettlementPriceRule("index", benchmark_id="TEST:A"),
            averaging=AveragingConvention("arithmetic_mean", benchmark_id="TEST:B"),
        )

"""Synthetic basket payoff tests."""
from __future__ import annotations
import importlib
from datetime import datetime, timezone
from decimal import Decimal
import pytest
from commodex.instruments.payoffs.basket import (
    ArithmeticBasketPayoff,
    BasketCallPayoff,
    BasketConstituent,
    BasketPutPayoff,
    BasketWeightBasis,
    DynamicWeightBasketPayoff,
    EqualWeightedBasketPayoff,
    GeometricBasketPayoff,
    NestedBasketLeg,
    NestedBasketPayoff,
    NotionalWeightedBasketPayoff,
    QuantityWeightedBasketPayoff,
    RebalancedBasketPayoff,
    RebalancePeriodSpec,
    ReturnWeightedBasketPayoff,
    WeightedBasketPayoff,
    evaluate_basket_call,
    evaluate_basket_put,
    validate_basket_payoff,
)
from commodex.instruments.payoffs.context import ExerciseDecision
from commodex.instruments.payoffs.enums import EvaluationStatus, ExerciseTreatment, PayoffOutcomeType
from commodex.instruments.payoffs.exchange import (
    CommoditySubstitutionPayoff,
    ExchangeApplication,
    ExchangeLegSpec,
    ExchangePayoff,
    ExchangeSettlementMode,
    GradeExchangePayoff,
    IntercommodityConversionPayoff,
    LocationExchangePayoff,
    MargrabeExchangePayoff,
    evaluate_margrabe_exchange,
    validate_exchange_payoff,
)
from commodex.instruments.payoffs.spread.base import SpreadPayoffMode
from commodex.instruments.payoffs.vanilla.base import OptionPositionSide


UTC = timezone.utc


@pytest.mark.parametrize(
    "module_name",
    [
        "commodex.instruments.payoffs.basket",
        "commodex.instruments.payoffs.basket.base",
        "commodex.instruments.payoffs.basket.arithmetic",
        "commodex.instruments.payoffs.basket.geometric",
        "commodex.instruments.payoffs.basket.weighted",
        "commodex.instruments.payoffs.basket.equal_weighted",
        "commodex.instruments.payoffs.basket.notional_weighted",
        "commodex.instruments.payoffs.basket.quantity_weighted",
        "commodex.instruments.payoffs.basket.return_weighted",
        "commodex.instruments.payoffs.basket.basket_call",
        "commodex.instruments.payoffs.basket.basket_put",
        "commodex.instruments.payoffs.basket.rebalanced",
        "commodex.instruments.payoffs.basket.dynamic_weights",
        "commodex.instruments.payoffs.basket.nested",
        "commodex.instruments.payoffs.basket.validation",
        "commodex.instruments.payoffs.rainbow",
        "commodex.instruments.payoffs.rainbow.base",
        "commodex.instruments.payoffs.rainbow.best_of",
        "commodex.instruments.payoffs.rainbow.worst_of",
        "commodex.instruments.payoffs.rainbow.maximum",
        "commodex.instruments.payoffs.rainbow.minimum",
        "commodex.instruments.payoffs.rainbow.outperformance",
        "commodex.instruments.payoffs.rainbow.ranked",
        "commodex.instruments.payoffs.rainbow.nth_best",
        "commodex.instruments.payoffs.rainbow.multi_asset_digital",
        "commodex.instruments.payoffs.rainbow.conditional_basket",
        "commodex.instruments.payoffs.rainbow.validation",
        "commodex.instruments.payoffs.exchange",
        "commodex.instruments.payoffs.exchange.base",
        "commodex.instruments.payoffs.exchange.margrabe",
        "commodex.instruments.payoffs.exchange.substitution",
        "commodex.instruments.payoffs.exchange.validation",
    ],
)
def test_section14_modules_importable(module_name: str) -> None:
    mod = importlib.import_module(module_name)
    assert mod is not None


def test_arithmetic_equal_quantity_notional_and_return_baskets() -> None:
    c1 = BasketConstituent(constituent_id="wti", price_key="WTI", weight=Decimal("0.6"), initial_price=Decimal("80"))
    c2 = BasketConstituent(constituent_id="brent", price_key="BRENT", weight=Decimal("0.4"), initial_price=Decimal("85"))
    ctx = {"WTI": Decimal("88"), "BRENT": Decimal("85")}

    # Arithmetic weighted basket call: B = 0.6*88 + 0.4*85 = 52.8 + 34.0 = 86.8
    call = BasketCallPayoff(
        payoff_id="bask.call",
        currency="USD",
        constituents=(c1, c2),
        strike=Decimal("85"),
        quantity=Decimal("1000"),
    )
    res_call = call.evaluate(ctx)
    assert res_call.status is EvaluationStatus.COMPLETE
    assert res_call.value == Decimal("1800.0")
    assert evaluate_basket_call([Decimal("88"), Decimal("85")], [Decimal("0.6"), Decimal("0.4")], Decimal("85"), Decimal("1000")) == Decimal("1800.0")

    # Basket put (OTM = 0, ITM when strike = 90)
    put = BasketPutPayoff(
        payoff_id="bask.put",
        currency="USD",
        constituents=(c1, c2),
        strike=Decimal("90"),
        quantity=Decimal("100"),
    )
    assert put.evaluate(ctx).value == Decimal("320.0")
    assert evaluate_basket_put([Decimal("88"), Decimal("85")], [Decimal("0.6"), Decimal("0.4")], Decimal("90"), Decimal("100")) == Decimal("320.0")

    # Equal-weighted basket: (88 + 85)/2 = 86.5
    eq = EqualWeightedBasketPayoff(
        payoff_id="bask.eq",
        currency="USD",
        constituents=(c1, c2),
        mode=SpreadPayoffMode.LINEAR,
    )
    assert eq.weight_basis is BasketWeightBasis.EQUAL
    assert eq.evaluate(ctx).value == Decimal("86.5")

    # Quantity-weighted basket: physical quantities 500 bbl + 300 bbl
    qty_b = QuantityWeightedBasketPayoff(
        payoff_id="bask.qty",
        currency="USD",
        constituents=(
            BasketConstituent(constituent_id="wti", price_key="WTI", weight=Decimal("500")),
            BasketConstituent(constituent_id="brent", price_key="BRENT", weight=Decimal("300")),
        ),
        mode=SpreadPayoffMode.LINEAR,
    )
    assert qty_b.weight_basis is BasketWeightBasis.PHYSICAL_QUANTITY
    assert qty_b.evaluate(ctx).value == Decimal("69500")  # 500*88 + 300*85

    # Notional-weighted basket: B = sum(N_i * (S_i / S_{i,0})) = 600000*(88/80) + 400000*(85/85) = 1,060,000
    not_b = NotionalWeightedBasketPayoff(
        payoff_id="bask.notional",
        currency="USD",
        constituents=(
            BasketConstituent(constituent_id="wti", price_key="WTI", weight=Decimal("600000"), initial_price=Decimal("80")),
            BasketConstituent(constituent_id="brent", price_key="BRENT", weight=Decimal("400000"), initial_price=Decimal("85")),
        ),
        mode=SpreadPayoffMode.LINEAR,
    )
    assert not_b.weight_basis is BasketWeightBasis.MONETARY_NOTIONAL
    assert not_b.evaluate(ctx).value == Decimal("1060000.0")

    # Return-weighted basket: WTI +10%, Brent 0% => 0.6*0.10 + 0.4*0 = 0.06
    ret_b = ReturnWeightedBasketPayoff(
        payoff_id="bask.ret",
        currency="USD",
        constituents=(c1, c2),
        mode=SpreadPayoffMode.CALL,
        strike=Decimal("0.02"),
        quantity=Decimal("100000"),
    )
    assert ret_b.weight_basis is BasketWeightBasis.NORMALISED_RETURN
    assert ret_b.evaluate(ctx).value == Decimal("4000.00")

    # Gross return mode: 0.6*1.10 + 0.4*1.00 = 1.06
    ret_gross = ReturnWeightedBasketPayoff(
        payoff_id="bask.ret.gross",
        currency="USD",
        constituents=(c1, c2),
        net_return=False,
        mode=SpreadPayoffMode.LINEAR,
    )
    assert ret_gross.evaluate(ctx).value == Decimal("1.06")

    assert validate_basket_payoff(call, raise_on_error=True).is_valid
    assert isinstance(WeightedBasketPayoff(payoff_id="w", currency="USD", constituents=(c1,)), ArithmeticBasketPayoff)


def test_geometric_basket_and_positive_domain_guard() -> None:
    geo = GeometricBasketPayoff(
        payoff_id="bask.geo",
        currency="USD",
        constituents=(
            BasketConstituent(constituent_id="a", price_key="A", weight=Decimal("0.5")),
            BasketConstituent(constituent_id="b", price_key="B", weight=Decimal("0.5")),
        ),
        mode=SpreadPayoffMode.LINEAR,
    )
    # sqrt(100 * 64) = 80
    res = geo.evaluate({"A": Decimal("100"), "B": Decimal("64")})
    assert res.status is EvaluationStatus.COMPLETE
    assert abs(res.value - Decimal("80")) < Decimal("1e-24")

    with pytest.raises(ValueError, match="strictly positive"):
        geo.evaluate({"A": Decimal("-5"), "B": Decimal("64")})


def test_dynamic_rebalanced_and_nested_baskets() -> None:
    # Dynamic weights resolved from context (normalised)
    dyn = DynamicWeightBasketPayoff(
        payoff_id="bask.dyn",
        currency="USD",
        constituents=(
            BasketConstituent(constituent_id="a", price_key="A", weight=None, weight_reference="W_A"),
            BasketConstituent(constituent_id="b", price_key="B", weight=None, weight_reference="W_B"),
        ),
        mode=SpreadPayoffMode.LINEAR,
    )
    # (3*100 + 1*60) / (3 + 1) = 90
    res_dyn = dyn.evaluate({"A": Decimal("100"), "B": Decimal("60"), "W_A": Decimal("3"), "W_B": Decimal("1")})
    assert res_dyn.value == Decimal("90")

    # Rebalanced basket across 2 periods, testing both complete and partial
    c_a = BasketConstituent(constituent_id="a", price_key="A_1")
    c_b = BasketConstituent(constituent_id="b", price_key="B_1")
    reb = RebalancedBasketPayoff(
        payoff_id="bask.reb",
        currency="USD",
        constituents=(c_a, c_b),
        rebalance_periods=(
            RebalancePeriodSpec(
                period_id="Q1",
                constituent_weights={"a": Decimal("0.5"), "b": Decimal("0.5")},
                price_keys={"a": "A_1", "b": "B_1"},
            ),
            RebalancePeriodSpec(
                period_id="Q2",
                constituent_weights={"a": Decimal("0.75"), "b": Decimal("0.25")},
                price_keys={"a": "A_2", "b": "B_2"},
            ),
        ),
        mode=SpreadPayoffMode.LINEAR,
    )
    # Partial when Q2 missing
    res_partial = reb.evaluate({"A_1": Decimal("100"), "B_1": Decimal("80")})
    assert res_partial.status is EvaluationStatus.PARTIAL
    assert res_partial.value is None
    assert len(res_partial.component_results) == 2
    assert res_partial.component_results[0].value == Decimal("90")
    assert res_partial.component_results[1].status is EvaluationStatus.UNRESOLVED

    # Complete: Q1=90, Q2=0.75*120 + 0.25*80 = 110 => average = 100
    res_full = reb.evaluate({"A_1": Decimal("100"), "B_1": Decimal("80"), "A_2": Decimal("120"), "B_2": Decimal("80")})
    assert res_full.status is EvaluationStatus.COMPLETE
    assert res_full.value == Decimal("100")

    # Nested basket: 0.5 * child1 + 0.5 * child2
    child1 = EqualWeightedBasketPayoff(
        payoff_id="bask.energy",
        currency="USD",
        constituents=(
            BasketConstituent(constituent_id="wti", price_key="WTI"),
            BasketConstituent(constituent_id="brent", price_key="BRENT"),
        ),
        mode=SpreadPayoffMode.LINEAR,
    )
    child2 = EqualWeightedBasketPayoff(
        payoff_id="bask.metals",
        currency="USD",
        constituents=(
            BasketConstituent(constituent_id="cu", price_key="CU"),
            BasketConstituent(constituent_id="al", price_key="AL"),
        ),
        mode=SpreadPayoffMode.LINEAR,
    )
    nested = NestedBasketPayoff(
        payoff_id="bask.nested",
        currency="USD",
        child_legs=(
            NestedBasketLeg(leg_id="energy", child_basket=child1, weight=Decimal("0.5")),
            NestedBasketLeg(leg_id="metals", child_basket=child2, weight=Decimal("0.5")),
        ),
        mode=SpreadPayoffMode.CALL,
        strike=Decimal("100"),
        quantity=Decimal("10"),
    )
    # energy = (80+84)/2 = 82; metals = (120+136)/2 = 128; outer = 0.5*82 + 0.5*128 = 105 => call = 10*(105-100) = 50
    res_nested = nested.evaluate(
        {"WTI": Decimal("80"), "BRENT": Decimal("84"), "CU": Decimal("120"), "AL": Decimal("136")}
    )
    assert res_nested.status is EvaluationStatus.COMPLETE
    assert res_nested.value == Decimal("50")
    assert len(res_nested.component_results) == 2


def test_margrabe_cash_equivalent_exchange() -> None:
    margrabe = MargrabeExchangePayoff(
        payoff_id="ex.margrabe",
        currency="USD",
        receive_leg=ExchangeLegSpec(asset_reference="BRENT", price_key="BRENT", quantity_ratio=Decimal("1")),
        deliver_leg=ExchangeLegSpec(asset_reference="WTI", price_key="WTI", quantity_ratio=Decimal("1")),
        quantity=Decimal("1000"),
    )
    # max(1*86 - 1*81, 0) * 1000 = 5000
    res = margrabe.evaluate({"BRENT": Decimal("86"), "WTI": Decimal("81")})
    assert res.status is EvaluationStatus.COMPLETE
    assert res.outcome_type is PayoffOutcomeType.CASH
    assert res.value == Decimal("5000")
    assert evaluate_margrabe_exchange(Decimal("86"), Decimal("81"), quantity=Decimal("1000")) == Decimal("5000")
    # OTM = 0
    assert margrabe.evaluate({"BRENT": Decimal("79"), "WTI": Decimal("81")}).value == Decimal("0")


def test_physical_grade_location_and_substitution_exchanges_never_collapse_to_cash() -> None:
    grade_ex = GradeExchangePayoff(
        payoff_id="ex.grade",
        currency="USD",
        receive_leg=ExchangeLegSpec(
            asset_reference="CRUDE_SWEET",
            price_key="SWEET",
            quantity_ratio=Decimal("1"),
            unit="bbl",
            grade_reference="LIGHT_SWEET",
        ),
        deliver_leg=ExchangeLegSpec(
            asset_reference="CRUDE_SOUR",
            price_key="SOUR",
            quantity_ratio=Decimal("1.02"),
            unit="bbl",
            grade_reference="MEDIUM_SOUR",
        ),
        quantity=Decimal("10000"),
        cash_adjustment=Decimal("0.50"),
    )
    assert validate_exchange_payoff(grade_ex, raise_on_error=True).is_valid

    # Missing explicit ExerciseDecision -> UNRESOLVED (never auto-exercised!)
    res_unres = grade_ex.evaluate({"SWEET": Decimal("88"), "SOUR": Decimal("82")})
    assert res_unres.status is EvaluationStatus.UNRESOLVED
    assert "exercise_decision" in res_unres.unresolved_requirements

    # With explicit ExerciseDecision -> emits typed physical obligations, value MUST stay None!
    dec = ExerciseDecision(
        decision_id="DEC-001",
        exercised=True,
        decision_time=datetime(2026, 6, 15, 16, 0, tzinfo=UTC),
        is_confirmed_realised=True,
    )
    res_phys = grade_ex.evaluate({"exercise_decision": dec})
    assert res_phys.status is EvaluationStatus.COMPLETE
    assert res_phys.outcome_type is PayoffOutcomeType.COMPOSITE
    assert res_phys.value is None  # Critical Section 14.3 rule: NEVER collapses into cash!
    assert len(res_phys.component_results) == 3  # receive bbl, deliver bbl, cash_adjustment
    assert res_phys.component_results[0].outcome_type is PayoffOutcomeType.QUANTITY
    assert res_phys.component_results[0].quantity == Decimal("10000")
    assert res_phys.component_results[0].unit == "bbl"
    assert res_phys.component_results[1].outcome_type is PayoffOutcomeType.QUANTITY
    assert res_phys.component_results[1].quantity == Decimal("-10200.00")
    assert res_phys.component_results[2].outcome_type is PayoffOutcomeType.CASH
    assert res_phys.component_results[2].value == Decimal("-5000.00")

    obl = grade_ex.evaluate_exchange_obligation({"exercise_decision": dec})
    assert obl is not None
    assert obl.exercised is True
    assert obl.application is ExchangeApplication.GRADE_EXCHANGE
    assert obl.receive_asset == "CRUDE_SWEET"
    assert obl.receive_quantity == Decimal("10000")
    assert obl.deliver_asset == "CRUDE_SOUR"
    assert obl.deliver_quantity == Decimal("10200.00")
    assert obl.receive_grade == "LIGHT_SWEET"
    assert obl.deliver_grade == "MEDIUM_SOUR"

    # Location exchange & validation
    loc_ex = LocationExchangePayoff(
        payoff_id="ex.loc",
        currency="EUR",
        receive_leg=ExchangeLegSpec(
            asset_reference="GAS_TTF", price_key="TTF", unit="MWh", location_reference="TTF"
        ),
        deliver_leg=ExchangeLegSpec(
            asset_reference="GAS_NBP", price_key="NBP", unit="MWh", location_reference="NBP"
        ),
        quantity=Decimal("5000"),
    )
    assert validate_exchange_payoff(loc_ex, raise_on_error=True).is_valid

    # Entitlement exchange
    ent_ex = ExchangePayoff(
        payoff_id="ex.ent",
        currency="EUR",
        settlement_mode=ExchangeSettlementMode.ENTITLEMENT_EXCHANGE,
        application=ExchangeApplication.ASSET_FOR_ASSET,
        exercise_treatment=ExerciseTreatment.AUTOMATIC,
        receive_leg=ExchangeLegSpec(asset_reference="EUA_2027", price_key="EUA_27", unit="tCO2e"),
        deliver_leg=ExchangeLegSpec(asset_reference="EUA_2026", price_key="EUA_26", unit="tCO2e"),
        quantity=Decimal("1000"),
    )
    res_ent = ent_ex.evaluate({"EUA_27": Decimal("72"), "EUA_26": Decimal("68")})
    assert res_ent.status is EvaluationStatus.COMPLETE
    assert res_ent.value is None
    assert all(c.outcome_type is PayoffOutcomeType.ENTITLEMENT for c in res_ent.component_results)

    # Intercommodity conversion & substitution subclasses
    conv = IntercommodityConversionPayoff(
        payoff_id="ex.conv",
        currency="EUR",
        receive_leg=ExchangeLegSpec(asset_reference="POWER", price_key="PWR", unit="MWh"),
        deliver_leg=ExchangeLegSpec(asset_reference="GAS", price_key="GAS", quantity_ratio=Decimal("2"), unit="MWh"),
        quantity=Decimal("100"),
    )
    res_conv = conv.evaluate({"PWR": Decimal("90"), "GAS": Decimal("40")})
    assert res_conv.status is EvaluationStatus.COMPLETE
    assert res_conv.value is None
    assert conv.evaluate_exchange_obligation({"PWR": Decimal("90"), "GAS": Decimal("40")}).deliver_quantity == Decimal("200")

    sub = CommoditySubstitutionPayoff(
        payoff_id="ex.sub",
        currency="USD",
        receive_leg=ExchangeLegSpec(asset_reference="GASOIL", price_key="GO", unit="t"),
        deliver_leg=ExchangeLegSpec(asset_reference="DIESEL", price_key="ULSD", unit="t"),
        quantity=Decimal("500"),
        position_side=OptionPositionSide.WRITER,
    )
    obl_writer = sub.evaluate_exchange_obligation({"exercise_decision": dec})
    assert obl_writer is not None
    # Writer perspective swaps receive and deliver legs
    assert obl_writer.receive_asset == "DIESEL"
    assert obl_writer.deliver_asset == "GASOIL"

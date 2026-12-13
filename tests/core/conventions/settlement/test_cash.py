from datetime import date, timedelta
from decimal import Decimal

import pytest

from commodex.core.conventions import RoundingMode, settlement
from commodex.core.conventions.settlement import (
    BasketComponent,
    CashFallbackRule,
    CashObligation,
    CashPayoffBasis,
    CashReferenceMethod,
    CustomCashPayoff,
    InsufficientObservationsError,
    LinearPayoff,
    PositionSide,
    PriceObservation,
    SettlementAdjustment,
    SettlementConvention,
    SettlementCurrencyRule,
    SettlementEvent,
    SettlementMethod,
    SettlementPriceRule,
    SpreadReference,
    cash,
    evaluate_cash_settlement,
    futures_variation_settlement_amount,
    linear_cash_settlement_amount,
    resolve_reference_price,
)


@pytest.mark.parametrize("name", cash.__all__)
def test_public_exports(name):
    assert name in settlement.__all__
    assert getattr(settlement, name) is getattr(cash, name)


def test_all_fourteen_reference_methods_exist():
    expected = (
        "SINGLE_FIXING",
        "ARITHMETIC_AVERAGE",
        "WEIGHTED_AVERAGE",
        "VWAP",
        "TWAP",
        "EXCHANGE_SETTLEMENT",
        "CLOSING_PRICE",
        "OPENING_PRICE",
        "BENCHMARK_INDEX",
        "AUCTION_PRICE",
        "SPREAD_SETTLEMENT",
        "BASKET_SETTLEMENT",
        "FORMULA_SETTLEMENT",
        "FALLBACK_SETTLEMENT",
    )
    assert tuple(m.name for m in CashReferenceMethod) == expected


@pytest.mark.parametrize(
    "method",
    [
        CashReferenceMethod.SINGLE_FIXING,
        CashReferenceMethod.EXCHANGE_SETTLEMENT,
        CashReferenceMethod.CLOSING_PRICE,
        CashReferenceMethod.OPENING_PRICE,
        CashReferenceMethod.BENCHMARK_INDEX,
        CashReferenceMethod.AUCTION_PRICE,
    ],
)
def test_single_observation_reference_methods(method):
    obs = [
        PriceObservation(Decimal("74.25"), observation_date=date(2026, 5, 20), eligible=True),
        PriceObservation(Decimal("99.99"), observation_date=date(2026, 5, 19), eligible=False),
    ]
    resolved = resolve_reference_price(method, observations=obs, currency="USD")
    assert resolved.price == Decimal("74.25")
    assert resolved.method is method
    assert resolved.requested_method is method
    assert resolved.used_fallback is False
    assert resolved.observation_count == 1

    with pytest.raises(ValueError, match="exactly one"):
        resolve_reference_price(
            method,
            observations=[PriceObservation(Decimal("74")), PriceObservation(Decimal("75"))],
        )


def test_arithmetic_weighted_vwap_twap():
    arith = resolve_reference_price(
        CashReferenceMethod.ARITHMETIC_AVERAGE,
        observations=[
            PriceObservation(Decimal("70")),
            PriceObservation(Decimal("75")),
            PriceObservation(Decimal("80")),
            PriceObservation(Decimal("999"), eligible=False),
        ],
    )
    assert arith.price == Decimal("75")
    assert arith.observation_count == 3

    weighted = resolve_reference_price(
        CashReferenceMethod.WEIGHTED_AVERAGE,
        observations=[
            PriceObservation(Decimal("70"), weight=Decimal("1")),
            PriceObservation(Decimal("80"), weight=Decimal("3")),
        ],
    )
    assert weighted.price == Decimal("77.5")

    vwap = resolve_reference_price(
        CashReferenceMethod.VWAP,
        observations=[
            PriceObservation(Decimal("100"), volume=Decimal("200")),
            PriceObservation(Decimal("106"), volume=Decimal("400")),
        ],
    )
    assert vwap.price == Decimal("104")

    twap_td = resolve_reference_price(
        CashReferenceMethod.TWAP,
        observations=[
            PriceObservation(Decimal("50"), duration=timedelta(minutes=15)),
            PriceObservation(Decimal("70"), duration=timedelta(minutes=45)),
        ],
    )
    assert twap_td.price == Decimal("65")

    twap_num = resolve_reference_price(
        CashReferenceMethod.TWAP,
        observations=[
            PriceObservation(Decimal("50"), duration=Decimal("1")),
            PriceObservation(Decimal("70"), duration=Decimal("3")),
        ],
    )
    assert twap_num.price == Decimal("65")

    with pytest.raises(TypeError, match="mix timedelta"):
        resolve_reference_price(
            CashReferenceMethod.TWAP,
            observations=[
                PriceObservation(Decimal("50"), duration=timedelta(minutes=15)),
                PriceObservation(Decimal("70"), duration=Decimal("15")),
            ],
        )


def test_spread_basket_formula_and_price_rule_rounding():
    spread = resolve_reference_price(
        CashReferenceMethod.SPREAD_SETTLEMENT,
        spread=SpreadReference(Decimal("78.50"), Decimal("75.25"), primary_label="BRENT", secondary_label="WTI"),
    )
    assert spread.price == Decimal("3.25")
    assert spread.observation_count == 2

    basket_sum = resolve_reference_price(
        CashReferenceMethod.BASKET_SETTLEMENT,
        components=[
            BasketComponent("BRENT", Decimal("80"), Decimal("0.6")),
            BasketComponent("DUBAI", Decimal("75"), Decimal("0.4")),
        ],
    )
    assert basket_sum.price == Decimal("78.0")

    basket_norm = resolve_reference_price(
        CashReferenceMethod.BASKET_SETTLEMENT,
        components=[
            BasketComponent("A", Decimal("10"), Decimal("2")),
            BasketComponent("B", Decimal("20"), Decimal("2")),
        ],
        normalize_basket_weights=True,
    )
    assert basket_norm.price == Decimal("15")

    rule = SettlementPriceRule(
        rule_type="formula_settlement",
        currency="USD",
        price_unit="USD/bbl",
        rounding_mode=RoundingMode.HALF_UP,
        decimal_places=2,
        parameters={"premium": Decimal("1.115")},
    )
    formula_price = resolve_reference_price(
        price_rule=rule,
        observations=[PriceObservation(Decimal("70")), PriceObservation(Decimal("72"))],
        formula=lambda obs, params: (obs[0].price + obs[1].price) / 2 + params["premium"],
    )
    assert formula_price.unrounded_price == Decimal("72.115")
    assert formula_price.price == Decimal("72.12")
    assert formula_price.currency == "USD"
    assert formula_price.price_unit == "USD/bbl"


def test_fallback_settlement_direct_and_triggered():
    fb = CashFallbackRule(
        fallback_method=CashReferenceMethod.ARITHMETIC_AVERAGE,
        reason="Primary benchmark unavailable due to market disruption",
        observations=[PriceObservation(Decimal("71")), PriceObservation(Decimal("73"))],
    )
    direct = resolve_reference_price(CashReferenceMethod.FALLBACK_SETTLEMENT, fallback=fb)
    assert direct.price == Decimal("72")
    assert direct.used_fallback is True
    assert direct.requested_method is CashReferenceMethod.FALLBACK_SETTLEMENT
    assert direct.method is CashReferenceMethod.ARITHMETIC_AVERAGE
    assert direct.metadata["fallback_reason"] == fb.reason

    triggered = resolve_reference_price(
        CashReferenceMethod.BENCHMARK_INDEX,
        observations=[],
        fallback=fb,
    )
    assert triggered.price == Decimal("72")
    assert triggered.used_fallback is True
    assert triggered.requested_method is CashReferenceMethod.BENCHMARK_INDEX
    assert triggered.method is CashReferenceMethod.ARITHMETIC_AVERAGE

    # When primary observation exists, fallback is NOT invoked.
    primary_ok = resolve_reference_price(
        CashReferenceMethod.BENCHMARK_INDEX,
        observations=[PriceObservation(Decimal("75"))],
        fallback=fb,
    )
    assert primary_ok.price == Decimal("75")
    assert primary_ok.used_fallback is False
    assert primary_ok.method is CashReferenceMethod.BENCHMARK_INDEX

    # Without fallback, missing observations raise InsufficientObservationsError.
    with pytest.raises(InsufficientObservationsError):
        resolve_reference_price(CashReferenceMethod.BENCHMARK_INDEX, observations=[])


def test_linear_cash_settlement_formula_long_short_and_negative_prices():
    # Long: +1 * 1000 * (80 - 75) = +5000
    assert linear_cash_settlement_amount(
        PositionSide.LONG, Decimal("1000"), Decimal("80"), Decimal("75")
    ) == Decimal("5000")
    # Short: -1 * 1000 * (80 - 75) = -5000
    assert linear_cash_settlement_amount(
        PositionSide.SHORT, Decimal("1000"), Decimal("80"), Decimal("75")
    ) == Decimal("-5000")
    # Negative commodity price (e.g. WTI May 2020): +1 * 1000 * (-37.63 - 10.00) = -47630.00
    assert linear_cash_settlement_amount(
        "long", 1000, Decimal("-37.63"), Decimal("10.00")
    ) == Decimal("-47630.00")


def test_mtm_futures_final_settlement_uses_last_settled_not_contract_price():
    # Futures entered at 70, already marked to market through 78 yesterday;
    # final settlement price is 80 -> final variation must be +2 * Q, NOT +10 * Q!
    assert futures_variation_settlement_amount(
        PositionSide.LONG,
        quantity=1000,
        settlement_price=Decimal("80"),
        last_settled_price=Decimal("78"),
    ) == Decimal("2000")

    convention = SettlementConvention(
        convention_id="NYMEX-CL-FINAL-CASH",
        version="1",
        method=SettlementMethod.CASH,
        event=SettlementEvent.FINAL_SETTLEMENT,
        currency_rule=SettlementCurrencyRule(settlement_currency="USD", decimal_places=2),
    )
    ref_price = resolve_reference_price(
        CashReferenceMethod.EXCHANGE_SETTLEMENT,
        observations=[PriceObservation(Decimal("80.00"))],
    )
    # Must reject MTM position without last_settled_price
    with pytest.raises(ValueError, match="last_settled_price"):
        LinearPayoff(
            side=PositionSide.LONG,
            quantity=Decimal("1000"),
            contract_price=Decimal("70.00"),
            is_marked_to_market=True,
        )

    payoff = LinearPayoff(
        side=PositionSide.LONG,
        quantity=Decimal("1000"),
        contract_price=Decimal("70.00"),
        last_settled_price=Decimal("78.00"),
        is_marked_to_market=True,
    )
    assert payoff.basis is CashPayoffBasis.VARIATION

    result = evaluate_cash_settlement(
        convention,
        contract_id="CLM26",
        holder_id="trader-1",
        counterparty_id="clearing-house",
        settlement_date=date(2026, 5, 22),
        reference_price=ref_price,
        payoff=payoff,
    )
    assert len(result.obligations) == 1
    ob = result.cash_obligations[0]
    assert isinstance(ob, CashObligation)
    assert ob.amount == Decimal("2000.00")
    assert ob.payer_id == "clearing-house"
    assert ob.receiver_id == "trader-1"
    assert result.metadata["payoff_basis"] == "variation"


def test_non_linear_custom_payoff_and_adjustments():
    # Commodity call option: Q * max(P_final - K, 0) — NOT a linear payoff!
    strike = Decimal("75")
    qty = Decimal("1000")
    call_payoff = CustomCashPayoff(
        calculator=lambda ref, _ctx: qty * max(ref.price - strike, Decimal(0)),
        label="european_call",
    )
    convention = SettlementConvention(
        convention_id="BRENT-CALL-CASH",
        version="1",
        method=SettlementMethod.CASH,
        event=SettlementEvent.EXERCISE_SETTLEMENT,
        currency_rule=SettlementCurrencyRule(settlement_currency="USD", decimal_places=2),
    )

    # Out-of-the-money -> zero payoff -> no obligation emitted by default
    otm = resolve_reference_price(
        CashReferenceMethod.SINGLE_FIXING,
        observations=[PriceObservation(Decimal("72"))],
    )
    res_otm = evaluate_cash_settlement(
        convention,
        contract_id="BRN-C75",
        holder_id="option-buyer",
        counterparty_id="option-seller",
        settlement_date=date(2026, 6, 2),
        reference_price=otm,
        payoff=call_payoff,
    )
    assert res_otm.obligations == ()
    assert res_otm.metadata["payoff_type"] == "european_call"

    # In-the-money with fee adjustment
    itm = resolve_reference_price(
        CashReferenceMethod.SINGLE_FIXING,
        observations=[PriceObservation(Decimal("79.50"))],
    )
    fee = SettlementAdjustment(
        adjustment_id="fee-1",
        adjustment_type="fee",
        amount=Decimal("-50.00"),
        currency="USD",
    )
    res_itm = evaluate_cash_settlement(
        convention,
        contract_id="BRN-C75",
        holder_id="option-buyer",
        counterparty_id="option-seller",
        settlement_date=date(2026, 6, 2),
        reference_price=itm,
        payoff=call_payoff,
        adjustments=[fee],
    )
    assert res_itm.cash_obligations[0].amount == Decimal("4450.00")
    assert res_itm.cash_obligations[0].payer_id == "option-seller"
    assert res_itm.cash_obligations[0].receiver_id == "option-buyer"


def test_negative_payoff_flips_payer_and_physical_convention_rejected():
    cash_conv = SettlementConvention(
        convention_id="SWAP-USD",
        version="1",
        method=SettlementMethod.NET_CASH,
        currency_rule=SettlementCurrencyRule(settlement_currency="USD", decimal_places=2),
    )
    ref = resolve_reference_price(
        CashReferenceMethod.SINGLE_FIXING,
        observations=[PriceObservation(Decimal("68.00"))],
    )
    res = evaluate_cash_settlement(
        cash_conv,
        contract_id="SWAP-1",
        holder_id="long-party",
        counterparty_id="short-party",
        settlement_date=date(2026, 6, 5),
        reference_price=ref,
        payoff=LinearPayoff(
            side=PositionSide.LONG,
            quantity=Decimal("100"),
            contract_price=Decimal("70.00"),
        ),
    )
    ob = res.cash_obligations[0]
    assert ob.amount == Decimal("200.00")
    assert ob.payer_id == "long-party"
    assert ob.receiver_id == "short-party"

    phys_conv = SettlementConvention(
        convention_id="PHYS-WTI",
        version="1",
        method=SettlementMethod.PHYSICAL,
    )
    with pytest.raises(ValueError, match="does not support cash settlement"):
        evaluate_cash_settlement(
            phys_conv,
            contract_id="CLM26",
            holder_id="a",
            counterparty_id="b",
            settlement_date=date(2026, 6, 5),
            reference_price=ref,
            payoff=LinearPayoff(side="long", quantity=Decimal("100"), contract_price=Decimal("70")),
        )

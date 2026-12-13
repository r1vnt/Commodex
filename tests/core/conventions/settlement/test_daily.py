from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from commodex.core.conventions import RoundingMode, settlement
from commodex.core.conventions.settlement import (
    CashReferenceMethod,
    FuturesPosition,
    PositionSide,
    PriceObservation,
    PriceQuotationConversion,
    SettlementAdjustment,
    SettlementConvention,
    SettlementCurrencyRule,
    SettlementEvent,
    SettlementMethod,
    SettlementQuantityRule,
    VariationPriceReference,
    daily,
    daily_variation_settlement,
    final_variation_settlement,
    intraday_variation_settlement,
    resolve_reference_price,
    variation_correction_settlement,
    variation_margin_amount,
)


@pytest.mark.parametrize("name", daily.__all__)
def test_public_exports(name):
    assert name in settlement.__all__
    assert getattr(settlement, name) is getattr(daily, name)


def test_variation_margin_amount_formula_multiplier_and_quotation_conversion():
    # NYMEX WTI: 5 contracts * 1000 bbl/contract, price rises $75.10 -> $76.35
    vm_long = variation_margin_amount(
        PositionSide.LONG,
        quantity=5,
        current_price=Decimal("76.35"),
        previous_price=Decimal("75.10"),
        contract_multiplier=1000,
    )
    assert vm_long == Decimal("6250.00")

    vm_short = variation_margin_amount(
        PositionSide.SHORT,
        quantity=5,
        current_price=Decimal("76.35"),
        previous_price=Decimal("75.10"),
        contract_multiplier=1000,
    )
    assert vm_short == Decimal("-6250.00")

    # CBOT Corn: quoted in USc/bu, settles in USD, 2 contracts * 5000 bu/contract
    # Price moves 450.25 USc/bu -> 455.75 USc/bu (+5.50 USc/bu = +$0.055/bu) -> +$550.00
    corn_conv = PriceQuotationConversion.subunit(
        "USc", "USD", divisor=100, quote_price_unit="USc/bu", settlement_price_unit="USD/bu"
    )
    vm_corn = variation_margin_amount(
        PositionSide.LONG,
        quantity=2,
        current_price=Decimal("455.75"),
        previous_price=Decimal("450.25"),
        contract_multiplier=5000,
        quotation_conversion=corn_conv,
        rounding_mode=RoundingMode.HALF_UP,
        decimal_places=2,
    )
    assert vm_corn == Decimal("550.00")

    # Cross-currency conversion (e.g. quoted in EUR/MWh, settled in USD at 1.10)
    fx_conv = PriceQuotationConversion(
        quote_currency="EUR",
        settlement_currency="USD",
        price_factor=Decimal(1),
        fx_rate=Decimal("1.10"),
    )
    vm_fx = variation_margin_amount(
        PositionSide.LONG,
        quantity=10,
        current_price=Decimal("82.00"),
        previous_price=Decimal("80.00"),
        contract_multiplier=24,
        quotation_conversion=fx_conv,
    )
    assert vm_fx == Decimal("528.0000")


def test_daily_intraday_and_final_variation_lifecycle():
    # Physically delivered crude oil future still settles daily variation in cash!
    convention = SettlementConvention(
        convention_id="NYMEX-CL-DAILY",
        version="2026.1",
        method=SettlementMethod.PHYSICAL,
        event=SettlementEvent.DAILY_VARIATION,
        quantity_rule=SettlementQuantityRule(quantity_unit="bbl", contract_size=1000),
        currency_rule=SettlementCurrencyRule(
            settlement_currency="USD", rounding_mode=RoundingMode.HALF_UP, decimal_places=2
        ),
    )
    pos = FuturesPosition(
        contract_id="CLM26",
        side=PositionSide.LONG,
        quantity=Decimal("3"),
        holder_id="member-1",
        counterparty_id="cme-clearing",
    )

    # 1. Daily variation: 74.00 -> 75.50 (+$4,500.00)
    day1_prev = VariationPriceReference(Decimal("74.00"), reference_date=date(2026, 5, 18), source="NYMEX")
    day1_curr = VariationPriceReference(Decimal("75.50"), reference_date=date(2026, 5, 19), source="NYMEX")
    daily_res = daily_variation_settlement(
        convention,
        position=pos,
        previous_price=day1_prev,
        current_price=day1_curr,
        settlement_date=date(2026, 5, 20),
    )
    assert daily_res.event is SettlementEvent.DAILY_VARIATION
    assert daily_res.method is SettlementMethod.CASH
    assert daily_res.metadata["convention_method"] == "physical"
    assert daily_res.cash_obligations[0].amount == Decimal("4500.00")
    assert daily_res.cash_obligations[0].payer_id == "cme-clearing"
    assert daily_res.cash_obligations[0].receiver_id == "member-1"

    # 2. Intraday variation: 75.50 -> 74.25 (-$3,750.00, member pays clearing)
    cutoff = datetime(2026, 5, 20, 12, 0, tzinfo=timezone(timedelta(hours=-5)))
    intraday_res = intraday_variation_settlement(
        convention,
        position=pos,
        previous_price=day1_curr,
        current_price=VariationPriceReference(Decimal("74.25"), as_of=cutoff, is_official=False),
        settlement_date=date(2026, 5, 20),
        intraday_cutoff=cutoff,
    )
    assert intraday_res.event is SettlementEvent.INTRADAY_VARIATION
    assert intraday_res.metadata["intraday_cutoff"].tzinfo is UTC
    assert intraday_res.cash_obligations[0].amount == Decimal("3750.00")
    assert intraday_res.cash_obligations[0].payer_id == "member-1"
    assert intraday_res.cash_obligations[0].receiver_id == "cme-clearing"

    # 3. Final variation: last settled 74.25 -> final settlement 76.00 (+$5,250.00)
    final_ref = resolve_reference_price(
        CashReferenceMethod.EXCHANGE_SETTLEMENT,
        observations=[PriceObservation(Decimal("76.00"))],
        currency="USD",
    )
    final_res = final_variation_settlement(
        convention,
        position=pos,
        last_settled_price=Decimal("74.25"),
        final_settlement_price=final_ref,
        settlement_date=date(2026, 5, 21),
    )
    assert final_res.event is SettlementEvent.FINAL_SETTLEMENT
    assert final_res.cash_obligations[0].amount == Decimal("5250.00")
    # Net across all 3 variation events equals 3 * 1000 * (76.00 - 74.00) = 6000.00
    net_cash = (
        daily_res.metadata["signed_amount"]
        + intraday_res.metadata["signed_amount"]
        + final_res.metadata["signed_amount"]
    )
    assert net_cash == Decimal("6000.00")


def test_variation_correction_settlement_and_rounding_reconciliation():
    convention = SettlementConvention(
        convention_id="TEST-FUT-DAILY",
        version="1",
        method=SettlementMethod.CASH,
        currency_rule=SettlementCurrencyRule(
            settlement_currency="USD", rounding_mode=RoundingMode.HALF_UP, decimal_places=2
        ),
    )
    pos = FuturesPosition(
        contract_id="FUT-1",
        side=PositionSide.LONG,
        quantity=Decimal("1"),
        contract_multiplier=Decimal("1"),
        holder_id="holder",
        counterparty_id="clearing",
    )

    # Rounding reconciliation:
    # prev=10.00, orig=10.004 (settled 0.00), corrected=10.006 (should settle 0.01) -> delta = +0.01
    corr_reconciled = variation_correction_settlement(
        convention,
        position=pos,
        previous_price=Decimal("10.00"),
        original_price=Decimal("10.004"),
        corrected_price=Decimal("10.006"),
        settlement_date=date(2026, 5, 21),
        reason="Exchange restated daily settlement price",
        reference_obligation_id="FUT-1:daily_variation:2026-05-20:cash",
    )
    assert corr_reconciled.event is SettlementEvent.CORRECTION_SETTLEMENT
    assert corr_reconciled.cash_obligations[0].amount == Decimal("0.01")
    assert corr_reconciled.cash_obligations[0].payer_id == "clearing"
    assert corr_reconciled.cash_obligations[0].receiver_id == "holder"
    assert len(corr_reconciled.adjustments) == 1
    assert corr_reconciled.adjustments[0].adjustment_type == "correction"
    assert corr_reconciled.adjustments[0].amount == Decimal("0.01")
    assert corr_reconciled.adjustments[0].reference_obligation_id == "FUT-1:daily_variation:2026-05-20:cash"

    # Downward restatement without previous_price -> holder pays back clearing
    corr_down = variation_correction_settlement(
        convention,
        position=pos,
        original_price=Decimal("75.50"),
        corrected_price=Decimal("75.20"),
        settlement_date=date(2026, 5, 21),
        reason="Late settlement price revision",
        contract_multiplier=1000,
    )
    assert corr_down.cash_obligations[0].amount == Decimal("300.00")
    assert corr_down.cash_obligations[0].payer_id == "holder"
    assert corr_down.cash_obligations[0].receiver_id == "clearing"
    assert corr_down.adjustments[0].amount == Decimal("-300.00")


def test_daily_adjustments_and_error_handling():
    convention = SettlementConvention(
        convention_id="CL-DAILY",
        version="1",
        method=SettlementMethod.CASH,
        currency_rule=SettlementCurrencyRule(settlement_currency="USD", decimal_places=2),
    )
    pos = FuturesPosition(
        contract_id="CLM26",
        side="long",
        quantity=Decimal("1"),
        contract_multiplier=Decimal("1000"),
        holder_id="holder",
        counterparty_id="clearing",
    )
    adj = SettlementAdjustment(
        adjustment_id="adj-1",
        adjustment_type="correction",
        amount=Decimal("25.00"),
        currency="USD",
    )
    res = daily_variation_settlement(
        convention,
        position=pos,
        previous_price=Decimal("70.00"),
        current_price=Decimal("70.00"),
        settlement_date=date(2026, 5, 20),
        adjustments=[adj],
    )
    assert res.cash_obligations[0].amount == Decimal("25.00")

    # Conflicting currency between quotation conversion and convention
    eur_conv = PriceQuotationConversion.identity("EUR")
    with pytest.raises(ValueError, match="Conflicting settlement currencies"):
        daily_variation_settlement(
            convention,
            position=pos,
            previous_price=Decimal("70"),
            current_price=Decimal("71"),
            settlement_date=date(2026, 5, 20),
            quotation_conversion=eur_conv,
        )

    # Unsupported convention method (OPTIONAL)
    opt_conv = SettlementConvention(
        convention_id="OPT",
        version="1",
        method=SettlementMethod.OPTIONAL,
        currency_rule=SettlementCurrencyRule(settlement_currency="USD"),
    )
    with pytest.raises(ValueError, match="cannot be used"):
        daily_variation_settlement(
            opt_conv,
            position=pos,
            previous_price=Decimal("70"),
            current_price=Decimal("71"),
            settlement_date=date(2026, 5, 20),
        )

    # original_settled_amount without previous_price
    with pytest.raises(ValueError, match="requires previous_price"):
        variation_correction_settlement(
            convention,
            position=pos,
            original_price=Decimal("70"),
            corrected_price=Decimal("71"),
            settlement_date=date(2026, 5, 20),
            reason="Restatement",
            original_settled_amount=Decimal("100"),
        )

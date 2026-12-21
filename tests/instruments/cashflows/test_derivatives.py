"""Comprehensive unit tests for cashflows/derivatives/ (Section 7)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

from commodex.instruments.cashflows import (
    CashFlowDirection,
    CashFlowType,
    ConditionalAmount,
    CurrencyCode,
    CurrencyConversion,
    EconomicPurpose,
    EstimatedAmount,
    KnownAmount,
    PartyReference,
    ZeroAmount,
)
from commodex.instruments.cashflows.contractual import ContingentEventStatus, DeferredPricingStage
from commodex.instruments.cashflows.derivatives import (
    CloseoutComponentKind,
    CloseoutComponentSpec,
    CloseoutSpec,
    ExerciseOutcomeKind,
    ForwardCashFlowSpec,
    ForwardPeriodSpec,
    ForwardSettlementMode,
    FuturesCashFlowSpec,
    FuturesPeriodSnapshot,
    FuturesSettlementKind,
    OptionCashFlowSpec,
    OptionPremiumStyle,
    SwapCashFlowSpec,
    SwapCategory,
    SwapLegSpec,
    SwapPeriodSpec,
    TradeFill,
    build_closeout_cashflows,
    build_fixed_floating_swap_cashflow,
    build_forward_cashflows,
    build_futures_style_option_premium_mtm,
    build_option_expiry_or_exercise,
    build_option_premium_cashflows,
    build_option_rebate_cashflow,
    build_option_strategy_cashflows,
    generate_futures_settlement_cashflows,
    generate_swap_cashflows,
)
from commodex.instruments.payoffs.vanilla.call import CallPayoff
from commodex.instruments.payoffs.vanilla.put import PutPayoff

BUYER = PartyReference(party_id="PARTY-BUYER", role="buyer")
SELLER = PartyReference(party_id="PARTY-SELLER", role="seller")
CLEARING = PartyReference(party_id="CH-CLEARING", role="clearing_house")


class TestForwards:
    def test_cash_settled_deliverable_partial_ndf_and_provisional_forwards(self) -> None:
        # 1. Cash-settled forward: Q=1000, K=75, S=82 => Seller pays Buyer +7,000 USD
        cash_spec = ForwardCashFlowSpec(
            cashflow_id_prefix="FWD-CASH",
            instrument_id="INST-FWD-WTI",
            pricing_currency="USD",
            buyer=BUYER,
            seller=SELLER,
            settlement_mode=ForwardSettlementMode.CASH_SETTLED,
            periods=(
                ForwardPeriodSpec(
                    period_id="M1",
                    quantity=Decimal("1000"),
                    contract_price=Decimal("75"),
                    determination_date=date(2026, 3, 31),
                    payment_date=date(2026, 4, 2),
                    observations={"SETTLEMENT_PRICE": Decimal("82")},
                ),
            ),
        )
        (cf_cash,) = build_forward_cashflows(cash_spec, perspective_party=BUYER)
        assert cf_cash.cashflow_type is CashFlowType.FORWARD_SETTLEMENT
        assert cf_cash.signed_amount == Decimal("7000")
        assert cf_cash.determination_date == date(2026, 3, 31)
        assert cf_cash.payment_date == date(2026, 4, 2)

        # 2. Deliverable forward with partial delivery (600 of 1000 delivered) -> separate physical_obligation_id
        phys_spec = ForwardCashFlowSpec(
            cashflow_id_prefix="FWD-PHYS",
            instrument_id="INST-FWD-CU",
            pricing_currency="USD",
            buyer=BUYER,
            seller=SELLER,
            settlement_mode=ForwardSettlementMode.PHYSICAL_DELIVERY,
            periods=(
                ForwardPeriodSpec(
                    period_id="TRANCHE1",
                    quantity=Decimal("1000"),
                    delivered_quantity=Decimal("600"),
                    contract_price=Decimal("9000"),
                    payment_date=date(2026, 5, 10),
                    physical_obligation_id="PHYS-OBL-CU-01",
                ),
            ),
        )
        (cf_phys,) = build_forward_cashflows(phys_spec, perspective_party=BUYER)
        assert cf_phys.cashflow_type is CashFlowType.DELIVERY_PAYMENT
        assert cf_phys.economic_purpose is EconomicPurpose.PURCHASE_CONSIDERATION
        assert cf_phys.signed_amount == Decimal("-5400000")
        assert cf_phys.metadata.attributes["is_partial_delivery"] is True
        assert cf_phys.metadata.attributes["physical_obligation_id"] == "PHYS-OBL-CU-01"

        # 3. Non-deliverable multi-currency forward (priced in EUR, settled in USD via explicit FX)
        ndf_spec = ForwardCashFlowSpec(
            cashflow_id_prefix="FWD-NDF",
            instrument_id="INST-NDF-TTF",
            pricing_currency="EUR",
            buyer=BUYER,
            seller=SELLER,
            settlement_mode=ForwardSettlementMode.NON_DELIVERABLE,
            periods=(
                ForwardPeriodSpec(
                    period_id="P1",
                    quantity=Decimal("1000"),
                    contract_price=Decimal("30"),
                    payment_date=date(2026, 6, 5),
                    settlement_currency="USD",
                    fx_conversion=CurrencyConversion(
                        source_currency=CurrencyCode("EUR"),
                        target_currency=CurrencyCode("USD"),
                        rate=Decimal("1.10"),
                    ),
                    observations={"SETTLEMENT_PRICE": Decimal("35")},
                ),
            ),
        )
        (cf_ndf,) = build_forward_cashflows(ndf_spec, perspective_party=BUYER)
        # 1000 * (35 - 30) = 5,000 EUR * 1.10 = 5,500 USD
        assert cf_ndf.currency == CurrencyCode("USD")
        assert cf_ndf.signed_amount == Decimal("5500.00")

        # 4. Forward with provisional pricing
        prov_spec = ForwardCashFlowSpec(
            cashflow_id_prefix="FWD-PROV",
            instrument_id="INST-FWD-CARGO",
            pricing_currency="USD",
            buyer=BUYER,
            seller=SELLER,
            settlement_mode=ForwardSettlementMode.PROVISIONAL_PRICING,
            periods=(
                ForwardPeriodSpec(
                    period_id="C1",
                    quantity=Decimal("5000"),
                    contract_price=Decimal("80"),
                    payment_date=date(2026, 7, 1),
                    provisional_stage=DeferredPricingStage.PROVISIONAL,
                    provisional_percentage=Decimal("0.90"),
                ),
            ),
        )
        prov_flows = build_forward_cashflows(prov_spec, perspective_party=BUYER)
        assert len(prov_flows) == 2
        assert isinstance(prov_flows[0].amount, EstimatedAmount)
        assert prov_flows[0].amount.value == Decimal("360000.00")


class TestFutures:
    def test_daily_mtm_expiry_no_double_counting_and_physical_delivery(self) -> None:
        # Prompt illustration: Long 1,000 bbl (N=1, M=1000) bought at 70, settled Day1=71, Day2=70.5, Day3=72.5, Expiry=72
        # Daily settlements: +1000, -500, +2000, -500 => Cumulative = +2000 USD; additional expiry payoff = 0!
        spec = FuturesCashFlowSpec(
            cashflow_id_prefix="FUT-CL",
            instrument_id="INST-FUT-CL-2026M06",
            currency="USD",
            holder=BUYER,
            clearing_house=CLEARING,
            contract_multiplier=Decimal("1000"),
            periods=(
                FuturesPeriodSnapshot(
                    period_id="DAY1",
                    settlement_date=date(2026, 6, 1),
                    payment_date=date(2026, 6, 2),
                    settlement_price=Decimal("71.00"),
                    trades=(TradeFill(trade_id="T1", quantity_delta=Decimal("1"), trade_price=Decimal("70.00")),),
                    kind=FuturesSettlementKind.OPENING,
                ),
                FuturesPeriodSnapshot(
                    period_id="DAY2",
                    settlement_date=date(2026, 6, 2),
                    payment_date=date(2026, 6, 3),
                    settlement_price=Decimal("70.50"),
                    kind=FuturesSettlementKind.DAILY_MTM,
                ),
                FuturesPeriodSnapshot(
                    period_id="DAY3",
                    settlement_date=date(2026, 6, 3),
                    payment_date=date(2026, 6, 4),
                    settlement_price=Decimal("72.50"),
                    kind=FuturesSettlementKind.DAILY_MTM,
                ),
                FuturesPeriodSnapshot(
                    period_id="EXPIRY",
                    settlement_date=date(2026, 6, 4),
                    payment_date=date(2026, 6, 5),
                    settlement_price=Decimal("72.00"),
                    kind=FuturesSettlementKind.FINAL_EXPIRY,
                    physical_delivery_contracts=Decimal("1"),
                    physical_delivery_payment_date=date(2026, 6, 10),
                    physical_obligation_id="PHYS-DELIV-CL-06",
                ),
            ),
        )
        res = generate_futures_settlement_cashflows(spec, perspective_party=BUYER)
        assert [cf.signed_amount for cf in res.cashflows] == [
            Decimal("1000.00"),
            Decimal("-500.00"),
            Decimal("2000.00"),
            Decimal("-500.00"),
        ]
        assert res.cumulative_variation_settled == Decimal("2000.00")
        assert res.additional_cumulative_expiry_payoff == Decimal("0")
        # Physical delivery payment at EDSP (72.00 * 1000 = 72,000 USD) is separate from MTM
        assert len(res.delivery_cashflows) == 1
        assert res.delivery_cashflows[0].cashflow_type is CashFlowType.DELIVERY_PAYMENT
        assert res.delivery_cashflows[0].signed_amount == Decimal("-72000.00")

    def test_position_reduction_reversal_intraday_and_correction(self) -> None:
        # Start long 5 at S_prev=80; sell 8 at P=82 -> closes 5 (+10/unit) & opens short 3; S_t=81 (+1/unit on short 3)
        # Expected variation = 5*100*(81-80) + (-8)*100*(81-82) = 500 + 800 = +1,300 USD; closing pos = -3
        spec = FuturesCashFlowSpec(
            cashflow_id_prefix="FUT-REV",
            instrument_id="INST-FUT-BRN",
            currency="USD",
            holder=BUYER,
            clearing_house=CLEARING,
            contract_multiplier=Decimal("100"),
            initial_position=Decimal("5"),
            initial_settlement_price=Decimal("80"),
            periods=(
                FuturesPeriodSnapshot(
                    period_id="INTRA",
                    settlement_date=date(2026, 7, 1),
                    payment_date=date(2026, 7, 1),
                    settlement_price=Decimal("81"),
                    trades=(TradeFill(trade_id="REV1", quantity_delta=Decimal("-8"), trade_price=Decimal("82")),),
                    kind=FuturesSettlementKind.INTRADAY,
                ),
                # Settlement price corrected from 81 to 81.50 on closing short -3 => -3 * 100 * 0.50 = -150 USD
                FuturesPeriodSnapshot(
                    period_id="CORR",
                    settlement_date=date(2026, 7, 1),
                    payment_date=date(2026, 7, 2),
                    settlement_price=Decimal("81.50"),
                    prior_settled_price_for_correction=Decimal("81"),
                    kind=FuturesSettlementKind.CORRECTION,
                ),
            ),
        )
        res = generate_futures_settlement_cashflows(spec, perspective_party=BUYER)
        assert res.closing_position == Decimal("-3")
        assert res.cashflows[0].signed_amount == Decimal("1300")
        assert res.cashflows[1].cashflow_type is CashFlowType.ADJUSTMENT
        assert res.cashflows[1].signed_amount == Decimal("-150.00")
        assert res.cumulative_variation_settled == Decimal("1150.00")


class TestSwaps:
    def test_fixed_for_floating_gross_legs_before_netting(self) -> None:
        # Receive floating (S_bar = 85), pay fixed (K = 80), Q = 10,000 => C = +50,000 USD
        res = build_fixed_floating_swap_cashflow(
            cashflow_id_prefix="SWP-WTI",
            instrument_id="INST-SWP-WTI-1",
            currency="USD",
            fixed_payer=BUYER,
            floating_payer=SELLER,
            fixed_price=Decimal("80"),
            floating_reference_key="WTI_AVG",
            quantity=Decimal("10000"),
            period_id="M1",
            payment_date=date(2026, 5, 5),
            observations={"WTI_AVG": Decimal("85")},
            perspective_party=BUYER,
        )
        # 2 gross leg obligations generated first (Fixed: -800,000; Floating: +850,000)
        assert len(res.leg_cashflows) == 2
        assert res.leg_cashflows[0].signed_amount == Decimal("-800000")
        assert res.leg_cashflows[1].signed_amount == Decimal("850000")
        # Netted settlement: +50,000 USD
        assert len(res.net_cashflows) == 1
        assert res.net_cashflows[0].signed_amount == Decimal("50000")
        assert len(res.net_cashflows[0].components) == 2

    def test_cross_currency_and_volume_dependent_swaps(self) -> None:
        # Cross-currency swap: EUR leg and USD leg MUST remain separate even when net_matching_legs=True
        xc_spec = SwapCashFlowSpec(
            cashflow_id_prefix="SWP-XC",
            instrument_id="INST-SWP-XC-1",
            category=SwapCategory.CROSS_CURRENCY,
            legs=(
                SwapLegSpec(
                    leg_id="EUR_LEG",
                    payer=BUYER,
                    receiver=SELLER,
                    currency="EUR",
                    floating_reference_key="TTF_AVG",
                    quantity_key="METERED_MWH",
                ),
                SwapLegSpec(
                    leg_id="USD_LEG",
                    payer=SELLER,
                    receiver=BUYER,
                    currency="USD",
                    floating_reference_key="HH_AVG",
                    quantity_key="METERED_MMBTU",
                ),
            ),
            periods=(
                SwapPeriodSpec(
                    period_id="M1",
                    payment_date=date(2026, 6, 20),
                    observations={
                        "TTF_AVG": Decimal("32"),
                        "METERED_MWH": Decimal("1000"),
                        "HH_AVG": Decimal("3.50"),
                        "METERED_MMBTU": Decimal("10000"),
                    },
                ),
            ),
        )
        res = generate_swap_cashflows(xc_spec, net_matching_legs=True, perspective_party=BUYER)
        assert len(res.leg_cashflows) == 2
        assert len(res.net_cashflows) == 2  # Never mixes EUR and USD
        by_ccy = {str(cf.currency): cf for cf in res.net_cashflows}
        assert by_ccy["EUR"].signed_amount == Decimal("-32000")
        assert by_ccy["USD"].signed_amount == Decimal("35000.00")


class TestOptions:
    def test_option_premiums_cash_expiry_partial_exercise_rebates_and_collar(self) -> None:
        call_payoff = CallPayoff(
            payoff_id="PO-CALL-80",
            reference_price_key="BRENT",
            strike_price=Decimal("80"),
            quantity=Decimal("1000"),
            currency="USD",
        )
        put_payoff = PutPayoff(
            payoff_id="PO-PUT-70",
            reference_price_key="BRENT",
            strike_price=Decimal("70"),
            quantity=Decimal("1000"),
            currency="USD",
        )
        call_spec = OptionCashFlowSpec(
            cashflow_id_prefix="OPT-CALL",
            instrument_id="INST-OPT-CALL",
            currency="USD",
            holder=BUYER,
            writer=SELLER,
            premium_style=OptionPremiumStyle.UPFRONT,
            total_premium=Decimal("2500"),
            premium_payment_date=date(2026, 1, 5),
            expiry_date=date(2026, 6, 30),
            settlement_payment_date=date(2026, 7, 2),
            payoff=call_payoff,
            rebate_amount=Decimal("500"),
            rebate_event_name="KNOCK_OUT_100",
        )
        # Premium
        (prem_cf,) = build_option_premium_cashflows(call_spec, perspective_party=BUYER)
        assert prem_cf.signed_amount == Decimal("-2500")

        # Partial early exercise (40% of 1000 at S=90 -> 400 * 10 = 4,000 USD)
        part_out = build_option_expiry_or_exercise(
            call_spec,
            exercise_date=date(2026, 5, 15),
            is_early_exercise=True,
            exercised_fraction=Decimal("0.40"),
            observations={"BRENT": Decimal("90")},
            perspective_party=BUYER,
        )
        assert len(part_out.cashflows) == 1
        assert part_out.cashflows[0].signed_amount == Decimal("4000.00")

        # Barrier rebate: PENDING -> ConditionalAmount; OCCURRED -> REBATE +500
        reb_pending = build_option_rebate_cashflow(call_spec, event_status=ContingentEventStatus.PENDING)
        assert isinstance(reb_pending.amount, ConditionalAmount)
        reb_paid = build_option_rebate_cashflow(call_spec, event_status=ContingentEventStatus.OCCURRED)
        assert reb_paid.cashflow_type is CashFlowType.REBATE
        assert reb_paid.signed_amount == Decimal("500")

        # Collar strategy (long put at 70, short call at 80) evaluated at S=65
        put_spec = OptionCashFlowSpec(
            cashflow_id_prefix="OPT-PUT",
            instrument_id="INST-OPT-PUT",
            currency="USD",
            holder=BUYER,
            writer=SELLER,
            total_premium=Decimal("2000"),
            premium_payment_date=date(2026, 1, 5),
            expiry_date=date(2026, 6, 30),
            settlement_payment_date=date(2026, 7, 2),
            payoff=put_payoff,
        )
        short_call_spec = OptionCashFlowSpec(
            cashflow_id_prefix="OPT-SCALL",
            instrument_id="INST-OPT-SCALL",
            currency="USD",
            holder=SELLER,
            writer=BUYER,
            total_premium=Decimal("2000"),
            premium_payment_date=date(2026, 1, 5),
            expiry_date=date(2026, 6, 30),
            settlement_payment_date=date(2026, 7, 2),
            payoff=call_payoff,
        )
        strat = build_option_strategy_cashflows(
            (put_spec, short_call_spec),
            observations={"BRENT": Decimal("65")},
            perspective_party=BUYER,
        )
        # Zero-cost collar premiums: -2000 + 2000 = 0; Put settles +5000, short call settles 0
        assert sum((c.signed_amount or Decimal("0") for c in strat.premium_cashflows), Decimal("0")) == Decimal("0")
        assert strat.settlement_cashflows[0].signed_amount == Decimal("5000")
        assert isinstance(strat.settlement_cashflows[1].amount, ZeroAmount)

    def test_exercise_into_futures_creates_position_event_not_cash_payoff_and_futures_style_premium(self) -> None:
        fut_opt = OptionCashFlowSpec(
            cashflow_id_prefix="OPT-ON-FUT",
            instrument_id="INST-OPT-CL-M6",
            currency="USD",
            holder=BUYER,
            writer=CLEARING,
            premium_style=OptionPremiumStyle.FUTURES_STYLE,
            outcome_kind=ExerciseOutcomeKind.INTO_FUTURES_POSITION,
            underlying_instrument_id="INST-FUT-CL-M6",
            strike_price=Decimal("75.00"),
            contract_quantity=Decimal("10"),
            expiry_date=date(2026, 5, 15),
        )
        # Futures-style option has NO upfront premium cashflow
        assert build_option_premium_cashflows(fut_opt) == ()
        # Instead settles daily MTM on option price
        vm = build_futures_style_option_premium_mtm(
            fut_opt,
            period_id="D1",
            settlement_date=date(2026, 5, 1),
            payment_date=date(2026, 5, 2),
            opening_contracts=Decimal("10"),
            previous_option_price=Decimal("3.00"),
            current_option_price=Decimal("3.40"),
            contract_multiplier=Decimal("1000"),
        )
        assert vm.cashflow.signed_amount == Decimal("4000.00")

        # Exercise into futures creates PositionOutcomeEvent and ZERO cashflows
        outcome = build_option_expiry_or_exercise(fut_opt, exercise_date=date(2026, 5, 15))
        assert outcome.cashflows == ()
        assert len(outcome.position_events) == 1
        ev = outcome.position_events[0]
        assert ev.outcome_kind is ExerciseOutcomeKind.INTO_FUTURES_POSITION
        assert str(ev.underlying_instrument_id) == "INST-FUT-CL-M6"
        assert ev.exercised_quantity == Decimal("10")
        assert ev.strike_price == Decimal("75.00")


class TestCloseout:
    def test_external_replacement_valuation_unpaid_amounts_compensation_and_sign_flip(self) -> None:
        spec = CloseoutSpec(
            cashflow_id_prefix="CL-2026",
            instrument_id="INST-SWP-99",
            nominal_payer=BUYER,
            nominal_receiver=SELLER,
            closeout_date=date(2026, 8, 1),
            payment_date=date(2026, 8, 3),
            is_partial_termination=True,
            terminated_fraction=Decimal("0.50"),
            lifecycle_event_id="EV-CLOSEOUT-1",
            components=(
                CloseoutComponentSpec(
                    component_id="repl_val",
                    kind=CloseoutComponentKind.REPLACEMENT_TRANSACTION_VALUATION,
                    currency="USD",
                    signed_amount=Decimal("-120000"),
                    valuation_provider_id="VAL-PROVIDER-A",
                    valuation_timestamp=datetime(2026, 8, 1, 16, 0, tzinfo=timezone.utc),
                    terminated_fraction=Decimal("0.50"),
                ),
                CloseoutComponentSpec(
                    component_id="unpaid_m7",
                    kind=CloseoutComponentKind.UNPAID_CONTRACTUAL_AMOUNT,
                    currency="USD",
                    signed_amount=Decimal("25000"),
                ),
                CloseoutComponentSpec(
                    component_id="comp_fee",
                    kind=CloseoutComponentKind.CONTRACTUAL_COMPENSATION,
                    currency="USD",
                    signed_amount=Decimal("5000"),
                ),
            ),
        )
        # Net = -120,000 + 25,000 + 5,000 = -90,000 => flips direction so SELLER pays BUYER 90,000 USD
        (net_cf,) = build_closeout_cashflows(spec, net_by_currency=True, perspective_party=BUYER)
        assert isinstance(net_cf.amount, KnownAmount)
        assert net_cf.cashflow_type is CashFlowType.CLOSEOUT
        assert net_cf.payer == SELLER
        assert net_cf.receiver == BUYER
        assert net_cf.signed_amount == Decimal("90000")
        assert len(net_cf.components) == 3
        assert net_cf.metadata.attributes["is_partial_termination"] is True

        # Gross un-netted breakdown preserves all 3 components separately
        gross = build_closeout_cashflows(spec, net_by_currency=False, perspective_party=BUYER)
        assert len(gross) == 3
        assert sum((c.signed_amount or Decimal("0") for c in gross), Decimal("0")) == Decimal("90000")

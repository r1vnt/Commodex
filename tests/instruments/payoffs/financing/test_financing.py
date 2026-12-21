"""Unit tests for Section 26 — Financing Payoffs (payoffs/financing/)."""

from __future__ import annotations

import importlib
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.core.conventions.collateral.enums import NegativeRatePolicy
from commodex.instruments.observables.rates import (
    RateQuotingUnit,
    create_overnight_rate,
    create_term_rate,
)
from commodex.instruments.payoffs.context import PayoffContext
from commodex.instruments.payoffs.enums import EvaluationMode, EvaluationStatus, PayoffOutcomeType
from commodex.instruments.payoffs.financing import (
    BorrowingBaseAssetLine,
    BorrowingBasePayoff,
    CollateralAdjustmentMode,
    CollateralAdjustmentPayoff,
    CommodityPrepaymentPayoff,
    CompoundedInterestPayoff,
    CompoundingSubPeriod,
    FixedInterestPayoff,
    FloatingInterestPayoff,
    InventoryFinancePayoff,
    LeaseSettlementBasis,
    MetalLeasePayoff,
    MinimumPaymentPayoff,
    PrincipalFlowKind,
    PrincipalPayoff,
    RepoRepurchasePayoff,
    RevenueShareTier,
    RevenueSharingPayoff,
    RoyaltyBasis,
    RoyaltyPayoff,
    StreamingAgreementPayoff,
    TradeCreditPayoff,
    validate_financing_payoff,
)

UTC = timezone.utc


def _ctx(values: dict[str, object]) -> PayoffContext:
    return PayoffContext(
        evaluation_mode=EvaluationMode.SCENARIO,
        effective_at=datetime(2026, 11, 1, 12, 0, tzinfo=UTC),
        knowledge_time=datetime(2026, 11, 1, 12, 0, tzinfo=UTC),
        hypothetical_observations=values,
    )


@pytest.mark.parametrize(
    "module_name",
    [
        "commodex.instruments.payoffs.financing",
        "commodex.instruments.payoffs.financing.base",
        "commodex.instruments.payoffs.financing.principal",
        "commodex.instruments.payoffs.financing.fixed_interest",
        "commodex.instruments.payoffs.financing.floating_interest",
        "commodex.instruments.payoffs.financing.compounded_interest",
        "commodex.instruments.payoffs.financing.lease_payment",
        "commodex.instruments.payoffs.financing.repo_repurchase",
        "commodex.instruments.payoffs.financing.trade_credit",
        "commodex.instruments.payoffs.financing.commodity_prepayment",
        "commodex.instruments.payoffs.financing.inventory_finance",
        "commodex.instruments.payoffs.financing.royalty",
        "commodex.instruments.payoffs.financing.revenue_sharing",
        "commodex.instruments.payoffs.financing.streaming_agreement",
        "commodex.instruments.payoffs.financing.borrowing_base",
        "commodex.instruments.payoffs.financing.collateral_adjustment",
        "commodex.instruments.payoffs.financing.minimum_payment",
        "commodex.instruments.payoffs.financing.validation",
    ],
)
def test_all_18_financing_modules_importable(module_name: str) -> None:
    assert importlib.import_module(module_name) is not None


def test_principal_fixed_floating_and_compounded_interest_with_core_day_count() -> None:
    # Principal drawdown (-P) and prepayment (+P * (1 + fee))
    draw = PrincipalPayoff(
        payoff_id="fin.draw", currency="USD", flow_kind=PrincipalFlowKind.DRAWDOWN, principal_amount=Decimal("1000000")
    )
    assert draw.evaluate(_ctx({})).value == Decimal("-1000000")
    prep = PrincipalPayoff(
        payoff_id="fin.prep",
        currency="USD",
        flow_kind=PrincipalFlowKind.PREPAYMENT,
        principal_amount=Decimal("1000000"),
        prepayment_fee_rate=Decimal("0.01"),
    )
    assert prep.evaluate(_ctx({})).value == Decimal("1010000.00")

    # Fixed interest: P=1,000,000, r=6%, 90 days ACT/360 => alpha=0.25 => I = 15,000 USD
    fix = FixedInterestPayoff(
        payoff_id="fin.fix",
        currency="USD",
        day_count_convention="ACT/360",
        principal=Decimal("1000000"),
        fixed_rate=Decimal("0.06"),
        start_date=date(2026, 1, 1),
        end_date=date(2026, 4, 1),  # 90 days
    )
    assert fix.evaluate(_ctx({})).value == Decimal("15000.00")
    assert validate_financing_payoff(fix).is_valid

    # Floating interest consuming RateObservation (4.0% TERM SOFR + 2.0% spread = 6.0%, capped at 5.5%)
    term_obs = create_term_rate(
        "SOFR_3M",
        reference_date=date(2026, 1, 1),
        value=Decimal("4.0"),
        quoting_unit=RateQuotingUnit.PERCENT,
        currency="USD",
        tenor="3M",
        day_count_convention="ACT/360",
    )
    flt = FloatingInterestPayoff(
        payoff_id="fin.flt",
        currency="USD",
        day_count_convention="ACT/360",
        principal=Decimal("1000000"),
        reference_rate_key="SOFR_3M",
        spread=Decimal("0.02"),
        rate_cap=Decimal("0.055"),
        start_date=date(2026, 1, 1),
        end_date=date(2026, 4, 1),  # alpha = 90/360 = 0.25
    )
    # 1,000,000 * 0.055 * 0.25 = 13,750
    assert flt.evaluate(_ctx({"SOFR_3M": term_obs})).value == Decimal("13750.000")
    assert flt.evaluate(_ctx({})).status is EvaluationStatus.UNRESOLVED

    # Compounded interest: I = P * ((1 + r1*a1)*(1 + r2*a2) - 1)
    # P = 100,000; period 1: r1=0.04, a1=0.5 (1.02); period 2: r2=0.06, a2=0.5 (1.03)
    # Factor = 1.02 * 1.03 = 1.0506 => I = 100,000 * 0.0506 = 5,060 USD
    comp = CompoundedInterestPayoff(
        payoff_id="fin.comp",
        currency="USD",
        principal=Decimal("100000"),
        sub_periods=(
            CompoundingSubPeriod(period_id="P1", accrual_fraction=Decimal("0.5"), rate_key="R1"),
            CompoundingSubPeriod(period_id="P2", accrual_fraction=Decimal("0.5"), rate_key="R2"),
        ),
    )
    assert comp.evaluate(_ctx({"R1": Decimal("0.04"), "R2": Decimal("0.06")})).value == Decimal("5060.0000")
    # Partial fixings -> PARTIAL
    assert comp.evaluate(_ctx({"R1": Decimal("0.04")})).status is EvaluationStatus.PARTIAL

    # Daily compounded overnight RateObservations (2 days ACT/360 at 3.60% each => 1.0001^2 - 1 = 0.00020001)
    on1 = create_overnight_rate("ON1", reference_date=date(2026, 1, 1), value=Decimal("0.036"), currency="USD", day_count_convention="ACT/360")
    on2 = create_overnight_rate("ON2", reference_date=date(2026, 1, 2), value=Decimal("0.036"), currency="USD", day_count_convention="ACT/360")
    comp_on = CompoundedInterestPayoff(
        payoff_id="fin.comp.sofr",
        currency="USD",
        day_count_convention="ACT/360",
        principal=Decimal("1000000"),
        daily_observations_key="SOFR_DAILY",
        period_end_date=date(2026, 1, 3),
    )
    assert comp_on.evaluate(_ctx({"SOFR_DAILY": (on1, on2)})).value == Decimal("200.01")


def test_metal_lease_repo_trade_credit_prepayment_and_inventory_finance() -> None:
    # Gold lease: 1,000 toz at 2% lease rate for 180/360 = 0.5 yr; gold spot = 2500 USD/toz
    # In-kind fee = 10 toz; cash fee = 10 * 2500 = 25,000 USD
    lease_comp = MetalLeasePayoff(
        payoff_id="fin.lease.gold",
        currency="USD",
        day_count_convention="ACT/360",
        commodity_unit="troy_ounce",
        settlement_basis=LeaseSettlementBasis.COMPOSITE,
        leased_quantity=Decimal("1000"),
        lease_rate=Decimal("0.02"),
        reference_price_key="XAU",
        accrual_fraction=Decimal("0.5"),
    )
    r_lc = lease_comp.evaluate(_ctx({"XAU": Decimal("2500")}))
    assert r_lc.outcome_type is PayoffOutcomeType.COMPOSITE
    assert r_lc.quantity == Decimal("1000")
    assert r_lc.value == Decimal("25000.000")

    lease_ik = MetalLeasePayoff(
        payoff_id="fin.lease.gold.ik",
        currency="USD",
        commodity_unit="troy_ounce",
        settlement_basis=LeaseSettlementBasis.IN_KIND,
        leased_quantity=Decimal("1000"),
        lease_rate=Decimal("0.02"),
        accrual_fraction=Decimal("0.5"),
    )
    r_lik = lease_ik.evaluate(_ctx({}))
    assert r_lik.outcome_type is PayoffOutcomeType.QUANTITY
    assert r_lik.quantity == Decimal("1010.000")  # Principal 1000 + 10 toz lease fee

    # Commodity repo: 1000 t copper * 9000 USD/t * (1 - 10% haircut) = 8,100,000 funded
    # 90/360 = 0.25 yr at 8% repo rate => interest = 162,000 + 8,000 storage = 8,270,000 USD repurchase
    repo = RepoRepurchasePayoff(
        payoff_id="fin.repo.cu",
        currency="USD",
        day_count_convention="ACT/360",
        commodity_quantity=Decimal("1000"),
        commodity_unit="t",
        spot_price_per_unit=Decimal("9000"),
        haircut_fraction=Decimal("0.10"),
        repo_rate=Decimal("0.08"),
        accrual_fraction=Decimal("0.25"),
        storage_and_insurance_fee=Decimal("8000"),
    )
    assert repo.evaluate(_ctx({})).value == Decimal("8270000.0000")

    # Trade credit: 100,000 invoice, 6% for 90/360 (1,500) + 12% overdue for 30/360 (1,000) => 102,500
    tc = TradeCreditPayoff(
        payoff_id="fin.tc",
        currency="USD",
        day_count_convention="ACT/360",
        invoice_amount=Decimal("100000"),
        credit_interest_rate=Decimal("0.06"),
        invoice_date=date(2026, 1, 1),
        due_date=date(2026, 4, 1),  # 90 days
        overdue_interest_rate=Decimal("0.12"),
        actual_payment_date=date(2026, 5, 1),  # 30 days overdue
    )
    assert tc.evaluate(_ctx({})).value == Decimal("102500.00")

    # Commodity prepayment: tranche 100,000 USD; delivered 900 t at 100 USD * (1 - 5% discount) = 85,500 => 14,500 shortfall
    prep_fac = CommodityPrepaymentPayoff(
        payoff_id="fin.prepay",
        currency="USD",
        commodity_unit="t",
        delivered_quantity_key="Q_DEL",
        scheduled_repayment_amount=Decimal("100000"),
        reference_price_key="P_REF",
        prepayment_discount_fraction=Decimal("0.05"),
    )
    assert prep_fac.evaluate(_ctx({"Q_DEL": Decimal("900"), "P_REF": Decimal("100")})).value == Decimal("14500.00")

    # Inventory finance: 2,000,000 drawn, 5% + 2% spread for 0.25 yr = 35,000 + 250,000 amort + 5,000 custody = 290,000
    inv = InventoryFinancePayoff(
        payoff_id="fin.inv",
        currency="USD",
        drawn_principal=Decimal("2000000"),
        principal_repayment=Decimal("250000"),
        interest_rate=Decimal("0.05"),
        spread=Decimal("0.02"),
        accrual_fraction=Decimal("0.25"),
        custody_and_monitoring_fee=Decimal("5000"),
    )
    assert inv.evaluate(_ctx({})).value == Decimal("290000.0000")


def test_royalty_revenue_sharing_streaming_borrowing_base_collateral_and_minimum_payment() -> None:
    # NSR Royalty: 10,000 oz * 2500 = 25,000,000 - 1,000,000 smelter deductions = 24,000,000 * 2% = 480,000 USD
    roy = RoyaltyPayoff(
        payoff_id="fin.royalty.nsr",
        currency="USD",
        royalty_basis=RoyaltyBasis.NET_SMELTER_RETURN,
        production_quantity_key="OZ_PROD",
        production_unit="troy_ounce",
        royalty_rate=Decimal("0.02"),
        commodity_price_key="XAU",
        deductions_key="DED",
    )
    assert roy.evaluate(_ctx({"OZ_PROD": Decimal("10000"), "XAU": Decimal("2500"), "DED": Decimal("1000000")})).value == Decimal("480000.00")

    # Minimum payment floor wrapping NSR royalty: floor 600,000 > 480,000 => 600,000 USD
    min_roy = MinimumPaymentPayoff(
        payoff_id="fin.royalty.floor",
        currency="USD",
        minimum_payment_amount=Decimal("600000"),
        underlying_payoff=roy,
    )
    assert min_roy.evaluate(_ctx({"OZ_PROD": Decimal("10000"), "XAU": Decimal("2500"), "DED": Decimal("1000000")})).value == Decimal("600000")

    # Progressive Revenue Sharing: hurdle 1,000,000; rev 5,000,000 => eligible 4,000,000
    # Tier 1 [0, 2M]: 5% = 100,000; Tier 2 [2M, 4M]: 10% = 200,000 => 300,000 USD
    rev_sh = RevenueSharingPayoff(
        payoff_id="fin.revshare",
        currency="USD",
        recognised_revenue_key="REV",
        hurdle_revenue=Decimal("1000000"),
        tiers=(
            RevenueShareTier(from_revenue=Decimal("0"), share_fraction=Decimal("0.05")),
            RevenueShareTier(from_revenue=Decimal("2000000"), share_fraction=Decimal("0.10")),
        ),
    )
    assert rev_sh.evaluate(_ctx({"REV": Decimal("5000000")})).value == Decimal("300000.00")

    # Streaming Agreement with mid-period step-down:
    # 10% stream up to 1000 oz cumulative, then steps down to 5%; prior = 950 oz, Q_prod = 1000 oz
    # First 500 oz prod yields 50 oz stream (reaches 1000 oz); remaining 500 oz prod yields 25 oz => 75 oz streamed
    # Spot = 2500, ongoing = min(400, 0.20*2500=500) = 400 => margin = 75 * (2500 - 400) = 157,500 USD
    stream = StreamingAgreementPayoff(
        payoff_id="fin.stream.au",
        currency="USD",
        production_quantity_key="Q_AU",
        spot_price_key="XAU",
        stream_fraction=Decimal("0.10"),
        ongoing_fixed_price=Decimal("400"),
        ongoing_spot_fraction=Decimal("0.20"),
        prior_cumulative_delivered_key="PRIOR_OZ",
        step_down_threshold=Decimal("1000"),
        step_down_stream_fraction=Decimal("0.05"),
    )
    st_res = stream.evaluate(_ctx({"Q_AU": Decimal("1000"), "XAU": Decimal("2500"), "PRIOR_OZ": Decimal("950")}))
    assert st_res.quantity == Decimal("75.00")
    assert st_res.value == Decimal("157500.00")

    # Borrowing base: hedged inv 10M * 85% = 8.5M; receivables 5M * 80% = 4M (capped at 3.5M) => 12M - 0.5M reserves = 11.5M
    # Drawn = 12M => mandatory prepayment = 500,000 USD
    bb = BorrowingBasePayoff(
        payoff_id="fin.bb",
        currency="USD",
        asset_lines=(
            BorrowingBaseAssetLine(line_id="inv", value_key="V_INV", advance_rate=Decimal("0.85")),
            BorrowingBaseAssetLine(line_id="rec", value_key="V_REC", advance_rate=Decimal("0.80"), line_cap=Decimal("3500000")),
        ),
        drawn_balance_key="DRAWN",
        reserves_deduction=Decimal("500000"),
    )
    bb_res = bb.evaluate(_ctx({"V_INV": Decimal("10000000"), "V_REC": Decimal("5000000"), "DRAWN": Decimal("12000000")}))
    assert bb_res.quantity == Decimal("11500000.00")
    assert bb_res.value == Decimal("500000.00")

    # Collateral remuneration respecting Core NegativeRatePolicy.FLOOR_AT_ZERO vs PASS_THROUGH
    rem_floor = CollateralAdjustmentPayoff(
        payoff_id="fin.col.rem.floor",
        currency="EUR",
        adjustment_mode=CollateralAdjustmentMode.REMUNERATION,
        posted_collateral_key="COL",
        remuneration_rate_key="ESTR",
        negative_rate_policy=NegativeRatePolicy.FLOOR_AT_ZERO,
        accrual_fraction=Decimal("0.25"),
    )
    assert rem_floor.evaluate(_ctx({"COL": Decimal("1000000"), "ESTR": Decimal("-0.005")})).value == Decimal("0")

    # Margin call: exposure 5M, threshold 1M => required 4M; posted 3.5M with 10% haircut => effective 3.15M
    # Raw transfer = 850,000 >= MTA 250,000 => 850,000 USD; if MTA = 1,000,000 => 0 USD
    mc = CollateralAdjustmentPayoff(
        payoff_id="fin.col.mc",
        currency="USD",
        adjustment_mode=CollateralAdjustmentMode.MARGIN_CALL,
        exposure_amount_key="EXP",
        current_collateral_value_key="COL",
        exposure_threshold=Decimal("1000000"),
        minimum_transfer_amount=Decimal("250000"),
        haircut_fraction=Decimal("0.10"),
    )
    assert mc.evaluate(_ctx({"EXP": Decimal("5000000"), "COL": Decimal("3500000")})).value == Decimal("850000.00")
    assert validate_financing_payoff(mc).is_valid

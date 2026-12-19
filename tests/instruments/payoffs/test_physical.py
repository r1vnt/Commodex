"""Unit tests for Section 18 — Physical Commodity Payoffs (payoffs/physical/)."""

from __future__ import annotations

import importlib
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from commodex.core.conventions.quality import (
    PiecewiseBand,
    QualityAdjustmentMode,
    QualityAdjustmentRule,
    QualityPenaltyRule,
    QualityRejectionRule,
)
from commodex.core.conventions.settlement.differential import (
    DifferentialCategory,
    PriceDifferential,
)
from commodex.instruments.payoffs.enums import EvaluationStatus, PayoffOutcomeType
from commodex.instruments.payoffs.expressions.arithmetic import Add, Multiply
from commodex.instruments.payoffs.expressions.constants import Constant
from commodex.instruments.payoffs.expressions.variables import ObservableValue
from commodex.instruments.payoffs.physical import (
    AcceptedQuantityPayoff,
    BenchmarkPlusDifferentialPayoff,
    CarryForwardPhysicalPayoff,
    DeliveredQuantityPayoff,
    DeliverOrPayPayoff,
    EnergyAdjustedPhysicalPayoff,
    EntitlementTransferPayoff,
    ExcessDeliveryPayoff,
    FinalPhysicalPayoff,
    FixedPricePhysicalPayoff,
    FloatingPricePhysicalPayoff,
    FormulaPricePhysicalPayoff,
    LocationAdjustedPhysicalPayoff,
    MakeUpPhysicalPayoff,
    MoistureAdjustedPhysicalPayoff,
    PayableContentPhysicalPayoff,
    PhysicalAdjustmentSpec,
    PhysicalElementKind,
    PhysicalPenaltyKind,
    PhysicalPenaltyPayoff,
    PhysicalPurchasePayoff,
    PhysicalSalePayoff,
    PhysicalSide,
    PhysicalSubstitutionPayoff,
    ProvisionalPhysicalPayoff,
    ProvisionalSettlementEntry,
    QualityAdjustedInvoicePayoff,
    QualityAttributeRuleBinding,
    ServiceDeliveryPayoff,
    ShortfallPayoff,
    SubstituteOptionSpec,
    TakeOrPayPayoff,
    TrueUpPhysicalPayoff,
    validate_physical_payoff,
)
from commodex.instruments.payoffs.types import PayoffState

UTC = timezone.utc


@pytest.mark.parametrize(
    "module_name",
    [
        "commodex.instruments.payoffs.physical",
        "commodex.instruments.payoffs.physical.base",
        "commodex.instruments.payoffs.physical.purchase",
        "commodex.instruments.payoffs.physical.sale",
        "commodex.instruments.payoffs.physical.fixed_price",
        "commodex.instruments.payoffs.physical.floating_price",
        "commodex.instruments.payoffs.physical.formula_price",
        "commodex.instruments.payoffs.physical.benchmark_plus_differential",
        "commodex.instruments.payoffs.physical.delivered_quantity",
        "commodex.instruments.payoffs.physical.accepted_quantity",
        "commodex.instruments.payoffs.physical.quality_adjusted",
        "commodex.instruments.payoffs.physical.location_adjusted",
        "commodex.instruments.payoffs.physical.moisture_adjusted",
        "commodex.instruments.payoffs.physical.energy_adjusted",
        "commodex.instruments.payoffs.physical.payable_content",
        "commodex.instruments.payoffs.physical.provisional",
        "commodex.instruments.payoffs.physical.final",
        "commodex.instruments.payoffs.physical.true_up",
        "commodex.instruments.payoffs.physical.excess_delivery",
        "commodex.instruments.payoffs.physical.shortfall",
        "commodex.instruments.payoffs.physical.take_or_pay",
        "commodex.instruments.payoffs.physical.deliver_or_pay",
        "commodex.instruments.payoffs.physical.make_up",
        "commodex.instruments.payoffs.physical.carry_forward",
        "commodex.instruments.payoffs.physical.substitution",
        "commodex.instruments.payoffs.physical.penalties",
        "commodex.instruments.payoffs.physical.entitlement_transfer",
        "commodex.instruments.payoffs.physical.service_delivery",
        "commodex.instruments.payoffs.physical.validation",
    ],
)
def test_all_29_physical_modules_importable(module_name: str) -> None:
    assert importlib.import_module(module_name) is not None


# ---------------------------------------------------------------------------
# 18.2 Physical purchase, sale, and pricing mechanisms
# ---------------------------------------------------------------------------


def test_physical_purchase_sale_and_pricing_variants() -> None:
    # Section 18.2: buyer receives +10,000 bbl and pays -800,000 USD (NOT Q*(S-K), and value stays None!)
    buy = PhysicalPurchasePayoff(
        payoff_id="phys.buy.crude",
        commodity_reference="CRUDE_BRENT",
        quantity=Decimal("10000"),
        quantity_unit="bbl",
        currency="USD",
        contract_price=Decimal("80"),
    )
    assert validate_physical_payoff(buy, raise_on_error=True).is_valid
    res_buy = buy.evaluate({"SPOT_BRENT": Decimal("95")})  # Spot price must NOT turn invoice into Q*(S-K)!
    assert res_buy.status is EvaluationStatus.COMPLETE
    assert res_buy.outcome_type is PayoffOutcomeType.COMPOSITE
    assert res_buy.value is None  # Never collapses commodity + cash into 1 financial scalar
    assert res_buy.component_results[0].outcome_type is PayoffOutcomeType.QUANTITY
    assert res_buy.component_results[0].quantity == Decimal("10000")
    assert res_buy.component_results[1].outcome_type is PayoffOutcomeType.CASH
    assert res_buy.component_results[1].value == Decimal("-800000")

    # Seller perspective: delivers -10,000 bbl, receives +800,000 USD
    sell = PhysicalSalePayoff(
        payoff_id="phys.sell.crude",
        commodity_reference="CRUDE_BRENT",
        quantity=Decimal("10000"),
        quantity_unit="bbl",
        currency="USD",
        contract_price=Decimal("80"),
    )
    out_sell = sell.evaluate_physical({})
    assert out_sell is not None
    assert out_sell.party_physical_quantity == Decimal("-10000")
    assert out_sell.party_cash_flow == Decimal("800000")

    # Fixed, Floating, Formula (shared expressions), and Benchmark+Differential (Core Conventions)
    fp = FixedPricePhysicalPayoff(
        payoff_id="phys.fixed", commodity_reference="GAS", quantity=Decimal("1000"), quantity_unit="MWh", currency="EUR", fixed_price=Decimal("35")
    )
    assert fp.evaluate_physical({}).invoice_value == Decimal("35000")

    flp = FloatingPricePhysicalPayoff(
        payoff_id="phys.float", commodity_reference="GAS", quantity=Decimal("1000"), quantity_unit="MWh", currency="EUR", benchmark_key="TTF"
    )
    assert flp.evaluate_physical({"TTF": Decimal("38")}).invoice_value == Decimal("38000")

    # LNG oil-indexed formula: 0.125 * BRENT + 0.50
    form = FormulaPricePhysicalPayoff(
        payoff_id="phys.lng.formula",
        commodity_reference="LNG",
        quantity=Decimal("100000"),
        quantity_unit="MMBtu",
        currency="USD",
        price_expression=Add(Multiply(Constant(Decimal("0.125")), ObservableValue("BRENT")), Constant(Decimal("0.50"))),
    )
    # 0.125 * 80 + 0.50 = 10.50 => 1,050,000 USD
    assert form.evaluate_physical({"BRENT": Decimal("80")}).invoice_value == Decimal("1050000.000")

    bpd = BenchmarkPlusDifferentialPayoff(
        payoff_id="phys.bpd",
        commodity_reference="CRUDE_ESPO",
        quantity=Decimal("1000"),
        quantity_unit="bbl",
        price_unit="USD/bbl",
        currency="USD",
        benchmark_key="DUBAI",
        differentials=(
            PriceDifferential.additive(DifferentialCategory.LOCATION, Decimal("1.50"), unit="USD/bbl"),
            PriceDifferential.additive(DifferentialCategory.QUALITY, Decimal("-0.75"), unit="USD/bbl"),
        ),
    )
    # 78 + 1.50 - 0.75 = 78.75 => 78,750
    assert bpd.evaluate_physical({"DUBAI": Decimal("78")}).invoice_value == Decimal("78750.00")


# ---------------------------------------------------------------------------
# 18.3 Quality-adjusted invoice, moisture, energy, location, payable content
# ---------------------------------------------------------------------------


def test_quality_location_moisture_energy_and_payable_content() -> None:
    # Core Conventions quality penalty (sulphur > 0.50% => -2 USD/t per 0.10%) + piecewise premium + location diff + freight C
    sulphur_rule = QualityAdjustmentRule(
        mode=QualityAdjustmentMode.ADDITIVE_PENALTY,
        penalty_rule=QualityPenaltyRule(
            threshold=Decimal("0.50"), rate_per_step=Decimal("2"), step_size=Decimal("0.10"), penalise_above=True
        ),
    )
    fe_rule = QualityAdjustmentRule(
        mode=QualityAdjustmentMode.PIECEWISE,
        bands=(
            PiecewiseBand(
                lower_bound=Decimal("62"), upper_bound=Decimal("66"), flat_adjustment=Decimal("0"), rate_per_unit=Decimal("3"), reference_value=Decimal("62")
            ),
        ),
        adjustment_unit="USD/t",
    )
    q_inv = QualityAdjustedInvoicePayoff(
        payoff_id="phys.iron.qual",
        commodity_reference="IRON_ORE",
        quantity_key="ACCEPTED_T",
        quantity_unit="t",
        price_unit="USD/t",
        currency="USD",
        benchmark_key="IO_62",
        differentials=(PriceDifferential.additive(DifferentialCategory.LOCATION, Decimal("4"), unit="USD/t"),),
        quality_bindings=(
            QualityAttributeRuleBinding(
                attribute_name="sulphur",
                observable_key="SULPHUR_PCT",
                adjustment_rule=sulphur_rule,
                rejection_rule=QualityRejectionRule(maximum_limit=Decimal("1.00")),
            ),
            QualityAttributeRuleBinding(
                attribute_name="iron_fe",
                observable_key="FE_PCT",
                adjustment_rule=fe_rule,
                target_value=Decimal("62"),
            ),
        ),
        adjustments=(
            PhysicalAdjustmentSpec(adjustment_id="freight", kind=PhysicalElementKind.FREIGHT_CHARGE, lump_sum=Decimal("5000")),
        ),
    )
    # IO_62=110 + loc(+4) + sulphur(0.60% -> -2) + Fe(63% -> +3) = 115 USD/t; Q=1000 t; C=5000 => V = 120,000
    out = q_inv.evaluate_physical(
        {"ACCEPTED_T": Decimal("1000"), "IO_62": Decimal("110"), "SULPHUR_PCT": Decimal("0.60"), "FE_PCT": Decimal("63")}
    )
    assert out is not None
    assert out.unit_price == Decimal("115")
    assert out.invoice_value == Decimal("120000")
    assert out.party_cash_flow == Decimal("-120000")

    # Off-spec rejection gate (sulphur = 1.20 > 1.00) -> cargo rejected, zero accepted quantity & invoice
    out_rej = q_inv.evaluate_physical(
        {"ACCEPTED_T": Decimal("1000"), "IO_62": Decimal("110"), "SULPHUR_PCT": Decimal("1.20"), "FE_PCT": Decimal("63")}
    )
    assert out_rej is not None
    assert out_rej.invoice_value == Decimal("0")
    assert out_rej.quantity == Decimal("0")
    assert len(out_rej.residual_obligations) == 1

    # Delivered vs Accepted quantity (tracking rejected volume)
    dq = DeliveredQuantityPayoff(
        payoff_id="phys.del", commodity_reference="WHEAT", delivered_quantity_key="DEL", quantity_unit="t", currency="USD", contract_price=Decimal("250")
    )
    assert dq.evaluate_physical({"DEL": Decimal("500")}).invoice_value == Decimal("125000")

    aq = AcceptedQuantityPayoff(
        payoff_id="phys.acc", commodity_reference="WHEAT", accepted_quantity_key="ACC", delivered_quantity_key="DEL", quantity_unit="t", currency="USD", contract_price=Decimal("250")
    )
    out_aq = aq.evaluate_physical({"DEL": Decimal("500"), "ACC": Decimal("480")})
    assert out_aq.invoice_value == Decimal("120000")
    assert any(e.kind is PhysicalElementKind.QUANTITY_ADJUSTMENT and e.quantity == Decimal("20") for e in out_aq.elements)

    # Location adjusted
    loc = LocationAdjustedPhysicalPayoff(
        payoff_id="phys.loc", commodity_reference="CRUDE", quantity=Decimal("100"), quantity_unit="bbl", price_unit="USD/bbl", currency="USD", benchmark_key="BRENT", delivery_location="ROTTERDAM", location_differential=Decimal("1.20"), freight_differential=Decimal("0.80")
    )
    assert loc.evaluate_physical({"BRENT": Decimal("80")}).invoice_value == Decimal("8200.00")

    # Moisture adjusted: 1000 wmt with 10% moisture => 900 dmt * 120 = 108,000
    moist = MoistureAdjustedPhysicalPayoff(
        payoff_id="phys.moist", commodity_reference="COAL", wet_quantity_key="WMT", moisture_fraction_key="MOIST", quantity_unit="dmt", currency="USD", contract_price=Decimal("120")
    )
    assert moist.evaluate_physical({"WMT": Decimal("1000"), "MOIST": Decimal("0.10")}).invoice_value == Decimal("108000.00")

    # Energy adjusted (pro-rata calorific value): 1000 t * 100 * (6300 / 6000) = 105,000
    en = EnergyAdjustedPhysicalPayoff(
        payoff_id="phys.energy", commodity_reference="COAL", mass_or_volume_key="MASS", calorific_value_key="CV", basis_calorific_value=Decimal("6000"), quantity_unit="t", currency="USD", contract_price=Decimal("100")
    )
    assert en.evaluate_physical({"MASS": Decimal("1000"), "CV": Decimal("6300")}).invoice_value == Decimal("105000.00")

    # Payable content (copper concentrate): 1000 wmt, 10% moisture => 900 dmt; grade 30%; payability 96.5% (28.95%) vs min deduction 1% (29%) => 28.95%
    # Payable Cu = 900 * 0.2895 = 260.55 t @ 9000 USD/t = 2,344,950; TC = 900*80 = 72,000; RC = 260.55*100 = 26,055 => Net = 2,246,895
    pc = PayableContentPhysicalPayoff(
        payoff_id="phys.cu.conc",
        commodity_reference="COPPER_CONC",
        wet_mass_key="WMT",
        moisture_fraction_key="MOIST",
        metal_grade_key="CU_GRADE",
        metal_price_key="LME_CU",
        quantity_unit="t_Cu",
        currency="USD",
        payability_fraction=Decimal("0.965"),
        minimum_grade_deduction=Decimal("0.01"),
        treatment_charge_per_dry_unit=Decimal("80"),
        refining_charge_per_payable_unit=Decimal("100"),
    )
    out_pc = pc.evaluate_physical(
        {"WMT": Decimal("1000"), "MOIST": Decimal("0.10"), "CU_GRADE": Decimal("0.30"), "LME_CU": Decimal("9000")}
    )
    assert out_pc is not None
    assert out_pc.quantity == Decimal("260.5500")
    assert out_pc.invoice_value == Decimal("2246895.0000")


# ---------------------------------------------------------------------------
# 18.4 Provisional, Final, and True-Up Settlement
# ---------------------------------------------------------------------------


def test_provisional_final_and_true_up_distinguish_recognised_from_paid() -> None:
    base_buy = PhysicalPurchasePayoff(
        payoff_id="phys.cargo",
        commodity_reference="CRUDE",
        quantity_key="QTY",
        quantity_unit="bbl",
        currency="USD",
        price_key="PRICE",
    )
    # Provisional invoice at 90% of estimated 10,000 * 80 = 800,000 => 720,000 + 80,000 residual
    prov = ProvisionalPhysicalPayoff(
        payoff_id="phys.prov",
        commodity_reference="CRUDE",
        quantity_unit="bbl",
        currency="USD",
        underlying_physical=base_buy,
        provisional_fraction=Decimal("0.90"),
    )
    out_prov = prov.evaluate_physical({"QTY": Decimal("10000"), "PRICE": Decimal("80")})
    assert out_prov is not None
    assert out_prov.invoice_value == Decimal("720000.00")
    assert len(out_prov.residual_obligations) == 1

    # Final invoice after quantity correction (10,100 bbl) and final benchmark fixing (82 USD/bbl) => 828,200
    fin = FinalPhysicalPayoff(
        payoff_id="phys.fin",
        commodity_reference="CRUDE",
        quantity_unit="bbl",
        currency="USD",
        underlying_physical=base_buy,
    )
    assert fin.evaluate_physical({"QTY": Decimal("10100"), "PRICE": Decimal("82")}).invoice_value == Decimal("828200")

    # True-up with TWO provisional invoices where recognised (720k + 50k = 770k) != actually paid (700k + 40k = 740k), plus 10k authorised offset!
    prior = (
        ProvisionalSettlementEntry(settlement_id="PROV-1", recognised_amount=Decimal("720000"), amount_paid=Decimal("700000")),
        ProvisionalSettlementEntry(settlement_id="PROV-2", recognised_amount=Decimal("50000"), amount_paid=Decimal("40000")),
    )
    tu = TrueUpPhysicalPayoff(
        payoff_id="phys.trueup",
        final_payoff=fin,
        currency="USD",
        side=PhysicalSide.BUYER,
        authorised_offsets=Decimal("10000"),
    )
    tu_out = tu.evaluate_true_up({"QTY": Decimal("10100"), "PRICE": Decimal("82"), "provisional_entries": prior})
    assert tu_out is not None
    assert tu_out.obligation_correction == Decimal("58200")  # 828,200 - 770,000 recognised
    assert tu_out.residual_cash_payment == Decimal("78200")  # 828,200 - 740,000 paid - 10,000 offset
    assert tu_out.party_obligation_correction == Decimal("-58200")
    assert tu_out.party_residual_cash_payment == Decimal("-78200")

    res_tu = tu.evaluate({"QTY": Decimal("10100"), "PRICE": Decimal("82"), "provisional_entries": prior})
    assert res_tu.outcome_type is PayoffOutcomeType.COMPOSITE
    assert res_tu.value is None  # Never conflates obligation correction and residual cash payment


# ---------------------------------------------------------------------------
# Volume flex, ToP, DoP, Make-up, Carry-forward, Substitution, Penalties, Entitlement & Service
# ---------------------------------------------------------------------------


def test_flex_top_dop_makeup_carryforward_substitution_penalties_entitlement_and_service() -> None:
    # Excess delivery: max 1000 @ 50, excess 200 @ 45 => 59,000
    ex = ExcessDeliveryPayoff(
        payoff_id="phys.ex", commodity_reference="GAS", delivered_quantity_key="DEL", quantity_unit="MWh", currency="EUR", max_contract_quantity=Decimal("1000"), contract_price=Decimal("50"), excess_price=Decimal("45")
    )
    assert ex.evaluate_physical({"DEL": Decimal("1200")}).invoice_value == Decimal("59000")

    # Shortfall & Deliver-or-Pay: min 1000, delivered 800 (shortfall 200), contract=50, replacement=65 => base=40,000, damages=3,000 => net=37,000
    dop = DeliverOrPayPayoff(
        payoff_id="phys.dop", commodity_reference="GAS", delivered_quantity_key="DEL", quantity_unit="MWh", currency="EUR", minimum_quantity=Decimal("1000"), contract_price=Decimal("50"), replacement_price_key="SPOT"
    )
    out_dop = dop.evaluate_physical({"DEL": Decimal("800"), "SPOT": Decimal("65")})
    assert out_dop.invoice_value == Decimal("37000")
    assert out_dop.residual_obligations[0].quantity == Decimal("200")
    assert isinstance(dop, ShortfallPayoff)

    # Take-or-Pay: contract 1000, 85% ToP = 850, taken 700 => deficiency 150 * 40 = 6000; total = 700*40 + 6000 = 34,000 + make-up right 150
    top = TakeOrPayPayoff(
        payoff_id="phys.top", commodity_reference="LNG", taken_quantity_key="TAKEN", quantity_unit="MMBtu", currency="USD", contract_quantity=Decimal("1000"), take_or_pay_fraction=Decimal("0.85"), contract_price=Decimal("40")
    )
    out_top = top.evaluate_physical({"TAKEN": Decimal("700")})
    assert out_top.invoice_value == Decimal("34000.00")
    assert out_top.residual_obligations[0].kind is PhysicalElementKind.MAKE_UP_RIGHT
    assert out_top.residual_obligations[0].quantity == Decimal("150.00")

    # Make-up lifting using PayoffState: ToP 850, lifted 950 (100 eligible), prior balance 150 => 100 lifted @ 0 diff, 850 @ 40 = 34,000, remaining 50
    now = datetime(2026, 8, 1, 12, 0, tzinfo=UTC)
    st = PayoffState(state_id="ST-MU", as_of=now, values={"make_up_balance": Decimal("150"), "carry_forward_balance": Decimal("100")})
    mu = MakeUpPhysicalPayoff(
        payoff_id="phys.mu", commodity_reference="LNG", lifted_quantity_key="LIFTED", quantity_unit="MMBtu", currency="USD", top_threshold_quantity=Decimal("850"), contract_price=Decimal("40")
    )
    out_mu = mu.evaluate_physical({"LIFTED": Decimal("950"), "contractual_state": st})
    assert out_mu.invoice_value == Decimal("34000")
    assert out_mu.residual_obligations[0].quantity == Decimal("50")

    # Carry-forward offsetting deficiency: ToP 850, lifted 780 (deficiency 70), prior CF 100 => 70 used, 0 deficiency billed, 30 CF left
    cf = CarryForwardPhysicalPayoff(
        payoff_id="phys.cf", commodity_reference="LNG", lifted_quantity_key="LIFTED", quantity_unit="MMBtu", currency="USD", top_threshold_quantity=Decimal("850"), contract_price=Decimal("40")
    )
    out_cf = cf.evaluate_physical({"LIFTED": Decimal("780"), "contractual_state": st})
    assert out_cf.invoice_value == Decimal("31200")  # 780 * 40 (deficiency fully offset!)
    assert out_cf.residual_obligations[0].quantity == Decimal("30")

    # Substitution with approved substitute differential (+2 USD/bbl) and rejection of unapproved substitute
    sub = PhysicalSubstitutionPayoff(
        payoff_id="phys.sub",
        commodity_reference="CRUDE_BASE",
        quantity=Decimal("1000"),
        quantity_unit="bbl",
        price_unit="USD/bbl",
        currency="USD",
        base_price=Decimal("80"),
        approved_substitutes=(
            SubstituteOptionSpec(substitute_id="GRADE_ALT", commodity_reference="CRUDE_ALT", price_differential=Decimal("2")),
        ),
    )
    assert sub.evaluate_physical({"elected_substitute": "GRADE_ALT"}).invoice_value == Decimal("82000")
    with pytest.raises(ValueError, match="not approved"):
        sub.evaluate_physical({"elected_substitute": "UNAPPROVED"})

    # Demurrage penalty capped at 50,000 USD: 90 hours laytime vs 72 allowed => 18h * 3000 = 54,000 -> capped 50,000 (payer => -50,000)
    pen = PhysicalPenaltyPayoff(
        payoff_id="phys.demurrage",
        penalty_kind=PhysicalPenaltyKind.DEMURRAGE,
        breach_metric_key="LAYTIME_HRS",
        allowance_threshold=Decimal("72"),
        rate_per_breach_unit=Decimal("3000"),
        currency="USD",
        penalty_cap=Decimal("50000"),
    )
    assert pen.evaluate({"LAYTIME_HRS": Decimal("90")}).value == Decimal("-50000")

    # Entitlement transfer (EUA carbon allowances) -> ENTITLEMENT + CASH components, value=None
    ent = EntitlementTransferPayoff(
        payoff_id="phys.eua", commodity_reference="EUA", registry_reference="EU_ETS_UNION_REGISTRY", quantity=Decimal("5000"), quantity_unit="tCO2e", currency="EUR", contract_price=Decimal("70")
    )
    res_ent = ent.evaluate({})
    assert res_ent.value is None
    assert res_ent.component_results[0].outcome_type is PayoffOutcomeType.ENTITLEMENT
    assert res_ent.component_results[1].value == Decimal("-350000")

    # Service delivery (storage injection service) -> SERVICE + CASH components, value=None
    svc = ServiceDeliveryPayoff(
        payoff_id="phys.svc", commodity_reference="GAS", service_type="storage_injection", quantity=Decimal("10000"), quantity_unit="MWh", currency="EUR", tariff_per_unit=Decimal("0.25"), fixed_capacity_fee=Decimal("1500")
    )
    res_svc = svc.evaluate({})
    assert res_svc.value is None
    assert res_svc.component_results[0].outcome_type is PayoffOutcomeType.SERVICE
    assert res_svc.component_results[1].value == Decimal("-4000.00")

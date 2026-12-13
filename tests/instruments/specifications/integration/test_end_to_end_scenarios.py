"""All 18 end-to-end synthetic integration scenarios (Section 24.4)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from commodex.core.conventions.types import EffectivePeriod
from commodex.instruments.specifications.adapters import CustomSpecificationAdapter, ProviderCategory
from commodex.instruments.specifications.composition import compose_specification
from commodex.instruments.specifications.contractual import (
    ContractualDeliveryTerms,
    ContractualPaymentTerms,
    ContractualSpecification,
    Incoterm2020,
    PaymentTermType,
    PhysicalDeliveryMechanism,
)
from commodex.instruments.specifications.currency import (
    CurrencySpecification,
    FxReferenceSpecification,
    QuotationCurrencySpecification,
    SettlementCurrencySpecification,
)
from commodex.instruments.specifications.enums import InstrumentType, MarketType, SettlementType
from commodex.instruments.specifications.integration import (
    calculate_gas_delivery_quantity,
    calculate_power_delivery_exposure,
    calculate_specification_tick_value,
    convert_agricultural_bushels,
    convert_precious_metal_quantity,
)
from commodex.instruments.specifications.overrides import (
    EffectiveSpecificationOverride,
    OverrideTargetCategory,
    apply_specification_override,
)
from commodex.instruments.specifications.pricing import (
    AveragePriceSpecification,
    AveragingMethod,
    PricingMethod,
    PricingPeriodAnchor,
    PricingPeriodSpecification,
    PricingSpecification,
    ProvisionalPriceSpecification,
)
from commodex.instruments.specifications.registry import SpecificationRegistry
from commodex.instruments.specifications.regulatory import (
    EnvironmentalSchemeSpecification,
    RegulatorySpecification,
)
from commodex.instruments.specifications.types import SpecificationReference
from commodex.instruments.specifications.validation import validate_specification


def test_scenarios_1_to_6_energy_metals_and_ag_futures() -> None:
    # 1. Crude oil future: fixed lot, tick size, physical delivery
    crude = compose_specification(
        commodity_profile="crude_oil",
        instrument_profile="future",
        specification_id="SYN.CRUDE.FUT",
        version="1.0.0",
        product_id="SYN_CL",
        commodity_id="CRUDE_OIL",
        name="Synthetic Light Sweet Crude Future",
        market_type=MarketType.EXCHANGE,
        settlement_type=SettlementType.PHYSICAL,
        venue_id="SYN_EX",
        quotation={"currency": "USD", "price_unit": "USD/bbl", "tick_size": Decimal("0.01")},
        quantity={"lot_size": Decimal("1000"), "quantity_unit": "bbl"},
        delivery={"location": "SYN_HUB", "delivery_mechanism": "pipeline_delivery"},
        quality={"grade": "LIGHT_SWEET", "api_gravity": Decimal("39.6"), "sulphur": Decimal("0.24")},
        lifecycle={"listing_cycle": "monthly", "expiry": "3bd_before_25th"},
        settlement={"method": "physical", "currency": "USD"},
    )
    assert validate_specification(crude).is_valid is True
    assert calculate_specification_tick_value(Decimal("0.01"), Decimal("1000"), currency="USD").tick_value == Decimal("10.00")

    # 2. Natural gas future: rate-based lot, gas days, virtual hub
    gas = compose_specification(
        commodity_profile="natural_gas",
        instrument_profile="future",
        specification_id="SYN.GAS.FUT",
        version="1.0.0",
        product_id="SYN_TTF",
        commodity_id="NATURAL_GAS",
        name="Synthetic Virtual Hub Gas Future",
        market_type=MarketType.EXCHANGE,
        settlement_type=SettlementType.PHYSICAL,
        venue_id="SYN_GAS_EX",
        quotation={"currency": "EUR", "price_unit": "EUR/MWh", "tick_size": Decimal("0.005")},
        quantity={"lot_size": Decimal("1"), "quantity_unit": "MWh", "rate": "1 MW/day"},
        delivery={"hub": "TTF_VTP", "gas_day": "06:00_CET", "flow_profile": "flat", "delivery_mechanism": "book_transfer"},
        quality={"calorific_basis": "GCV"},
        lifecycle={"listing_cycle": "monthly", "expiry": "2bd_before_month"},
        settlement={"method": "physical", "currency": "EUR"},
    )
    assert validate_specification(gas).is_valid is True
    days, total_mwh = calculate_gas_delivery_quantity(date(2027, 4, 1), date(2027, 5, 1), daily_rate=Decimal("24"))
    assert days == Decimal("30") and total_mwh == Decimal("720")

    # 3. Electricity future: delivery profile, DST, variable contract quantity
    pwr = compose_specification(
        commodity_profile="power",
        instrument_profile="future",
        specification_id="SYN.PWR.FUT",
        version="1.0.0",
        product_id="SYN_PWR_DE",
        commodity_id="POWER",
        name="Synthetic Baseload Power Future",
        market_type=MarketType.EXCHANGE,
        settlement_type=SettlementType.PHYSICAL,
        venue_id="SYN_PWR_EX",
        quotation={"currency": "EUR", "price_unit": "EUR/MWh", "tick_size": Decimal("0.01")},
        quantity={"lot_size": Decimal("1"), "quantity_unit": "MWh", "mw_rate": Decimal("1")},
        delivery={"bidding_zone": "DE_LU", "delivery_profile": "baseload", "interval_duration": "1h", "delivery_mechanism": "grid_delivery"},
        lifecycle={"listing_cycle": "monthly", "expiry": "1bd_before_month"},
        settlement={"method": "physical", "currency": "EUR"},
    )
    assert validate_specification(pwr).is_valid is True
    # March 2027 in Europe/Berlin has spring-forward DST -> 31*24 - 1 = 743 hours
    exp_mar = calculate_power_delivery_exposure(date(2027, 3, 1), date(2027, 4, 1), mw_rate=Decimal("1"), timezone="Europe/Berlin")
    assert exp_mar.actual_hours == Decimal("743")
    # October 2027 in Europe/Berlin has fall-back DST -> 31*24 + 1 = 745 hours
    exp_oct = calculate_power_delivery_exposure(date(2027, 10, 1), date(2027, 11, 1), mw_rate=Decimal("1"), timezone="Europe/Berlin")
    assert exp_oct.actual_hours == Decimal("745")

    # 4. Precious metal future: troy ounces, purity, vault delivery
    gold = compose_specification(
        commodity_profile="precious_metals",
        instrument_profile="future",
        specification_id="SYN.AU.FUT",
        version="1.0.0",
        product_id="SYN_AU",
        commodity_id="GOLD",
        name="Synthetic Gold Bullion Future",
        market_type=MarketType.EXCHANGE,
        settlement_type=SettlementType.PHYSICAL,
        venue_id="SYN_METALS",
        quotation={"currency": "USD", "price_unit": "USD/troy_ounce", "tick_size": Decimal("0.10")},
        quantity={"lot_size": Decimal("100"), "quantity_unit": "troy_ounce"},
        delivery={"warrants": "vault_transfer", "delivery_mechanism": "vault_transfer", "location": "LONDON_VAULT"},
        quality={"purity": "995.0", "shape": "good_delivery_bar", "approved_brands": ("REFINER_A",)},
        lifecycle={"listing_cycle": "bi_monthly", "expiry": "3rd_last_bd"},
        settlement={"method": "physical", "currency": "USD"},
    )
    assert validate_specification(gold).is_valid is True
    assert convert_precious_metal_quantity(Decimal("100"), "troy_ounce", "kg") > Decimal("3.11")

    # 5. Industrial metal future: tonnes, warrants, prompt dates
    cu = compose_specification(
        commodity_profile="base_metals",
        instrument_profile="future",
        specification_id="SYN.CU.FUT",
        version="1.0.0",
        product_id="SYN_CU",
        commodity_id="COPPER",
        name="Synthetic Grade A Copper Future",
        market_type=MarketType.EXCHANGE,
        settlement_type=SettlementType.PHYSICAL,
        venue_id="SYN_LME",
        quotation={"currency": "USD", "price_unit": "USD/tonne", "tick_size": Decimal("0.50")},
        quantity={"lot_size": Decimal("25"), "quantity_unit": "tonne"},
        delivery={"warrants": "warehouse_warrant", "delivery_mechanism": "warehouse_warrant", "location": "ROTTERDAM"},
        quality={"purity": "99.9935%", "shape": "cathode", "approved_brands": ("SMELTER_X",)},
        lifecycle={"listing_cycle": "3rd_wednesday_prompt", "expiry": "prompt_minus_2bd"},
        settlement={"method": "physical", "currency": "USD"},
    )
    assert validate_specification(cu).is_valid is True

    # 6. Agricultural future: bushel conversion, grades, delivery location
    corn = compose_specification(
        commodity_profile="grains",
        instrument_profile="future",
        specification_id="SYN.CORN.FUT",
        version="1.0.0",
        product_id="SYN_ZC",
        commodity_id="CORN",
        name="Synthetic Yellow Corn Future",
        market_type=MarketType.EXCHANGE,
        settlement_type=SettlementType.PHYSICAL,
        venue_id="SYN_AG_EX",
        quotation={"currency": "USD", "price_unit": "USD/bushel", "tick_size": Decimal("0.0025")},
        quantity={"lot_size": Decimal("5000"), "quantity_unit": "bushel", "bushel_or_mass_basis": "56_lb_bushel"},
        delivery={"delivery_eligibility": "shipping_certificate", "delivery_mechanism": "shipping_certificate", "location": "ILLINOIS_RIVER"},
        quality={"grade": "US_NO_2_YELLOW", "origin": "US"},
        lifecycle={"listing_cycle": "HKNUZ", "expiry": "bd_before_15th"},
        settlement={"method": "physical", "currency": "USD"},
    )
    assert validate_specification(corn).is_valid is True
    assert convert_agricultural_bushels(Decimal("5000"), "bushel", "tonne", product="corn") > Decimal("126")


def test_scenarios_7_to_12_softs_swaps_options_carbon_freight_weather() -> None:
    # 7. Coffee contract: origin, grade, quality premiums
    coffee = compose_specification(
        commodity_profile="softs",
        instrument_profile="physical",
        specification_id="SYN.COFFEE.PHYS",
        version="1.0.0",
        product_id="SYN_KC",
        commodity_id="COFFEE",
        name="Synthetic Arabica Physical Contract",
        market_type=MarketType.PHYSICAL,
        settlement_type=SettlementType.PHYSICAL,
        quotation={"currency": "USD", "price_unit": "USD/lb", "tick_size": Decimal("0.0005")},
        quantity={"lot_size": Decimal("37500"), "quantity_unit": "lb"},
        delivery={"approved_delivery_points": ("ANTWERP", "NEW_YORK"), "delivery_mechanism": "warehouse_receipt"},
        quality={"origin": "COLOMBIA", "quality_classification": "WASHED_ARABICA_EXCELSO", "premium_cents_lb": Decimal("2.0")},
        contractual=ContractualSpecification(payment_terms=ContractualPaymentTerms(term_type=PaymentTermType.CASH_AGAINST_DOCUMENTS)),
        lifecycle={"expiry": "delivery_month"},
        settlement={"method": "physical", "currency": "USD"},
    )
    assert validate_specification(coffee).is_valid is True

    # 8. Cash-settled commodity swap: benchmark and averaging conventions
    swap = compose_specification(
        commodity_profile="crude_oil",
        instrument_profile="swap",
        specification_id="SYN.BRENT.SWAP",
        version="1.0.0",
        product_id="SYN_BRENT_SWP",
        commodity_id="CRUDE_OIL",
        name="Synthetic Monthly Average Brent Swap",
        market_type=MarketType.OTC,
        settlement_type=SettlementType.CASH,
        quotation={"currency": "USD", "price_unit": "USD/bbl", "tick_size": Decimal("0.01")},
        quantity={"lot_size": Decimal("1000"), "quantity_unit": "bbl"},
        pricing=PricingSpecification(
            pricing_method=PricingMethod.AVERAGE_PRICE,
            currency="USD",
            quotation_unit="bbl",
            average=AveragePriceSpecification(
                benchmark_id="SYN.DATED_BRENT",
                observation_schedule=PricingPeriodSpecification(anchor=PricingPeriodAnchor.CONTRACT_MONTH),
                averaging_method=AveragingMethod.ARITHMETIC_MEAN,
            ),
        ),
        lifecycle={"expiry": "month_end"},
        settlement={"method": "cash", "currency": "USD", "payment_frequency": "monthly"},
    )
    assert validate_specification(swap).is_valid is True

    # 9. Futures option specification: underlying, strike, exercise outcome
    reg = SpecificationRegistry()
    under_fut = compose_specification(
        commodity_profile="crude_oil",
        instrument_profile="future",
        specification_id="SYN.UNDER.FUT",
        version="1.0.0",
        product_id="SYN_UNDER",
        commodity_id="CRUDE_OIL",
        name="Synthetic Underlying Future",
        market_type=MarketType.EXCHANGE,
        settlement_type=SettlementType.CASH,
        venue_id="SYN_EX",
        quotation={"currency": "USD", "price_unit": "USD/bbl", "tick_size": Decimal("0.01")},
        quantity={"lot_size": Decimal("1000"), "quantity_unit": "bbl"},
        lifecycle={"listing_cycle": "monthly", "expiry": "monthly"},
        pricing={"benchmark_id": "SYN.CRUDE.IDX"},
        settlement={"method": "cash", "currency": "USD"},
    )
    reg.register(under_fut)
    opt = compose_specification(
        commodity_profile="crude_oil",
        instrument_profile="option",
        specification_id="SYN.CRUDE.OPT",
        version="1.0.0",
        product_id="SYN_CRUDE_OPT",
        commodity_id="CRUDE_OIL",
        name="Synthetic Crude Futures Option",
        market_type=MarketType.EXCHANGE,
        settlement_type=SettlementType.CASH,
        quotation={"currency": "USD", "price_unit": "USD/bbl", "strike_quotation": "USD/bbl", "tick_size": Decimal("0.01")},
        quantity={"lot_size": Decimal("1000"), "quantity_unit": "bbl"},
        underlying={"specification_reference": SpecificationReference("SYN.UNDER.FUT", "1.0.0"), "benchmark_id": "SYN.CRUDE.IDX"},
        lifecycle={"expiry": "3bd_before_fut", "exercise_style": "american"},
        settlement={"method": "cash", "currency": "USD", "exercise_outcome": "futures_position"},
        registry=reg,
    )
    assert validate_specification(opt).is_valid is True

    # 10. Carbon allowance contract: registry, eligibility and vintage
    carbon = compose_specification(
        commodity_profile="carbon_allowances",
        instrument_profile="entitlement",
        specification_id="SYN.EUA.ENT",
        version="1.0.0",
        product_id="SYN_EUA",
        commodity_id="CARBON_ALLOWANCE",
        name="Synthetic EU Allowance Contract",
        market_type=MarketType.EXCHANGE,
        settlement_type=SettlementType.PHYSICAL,
        quotation={"currency": "EUR", "price_unit": "EUR/tonne", "tick_size": Decimal("0.01")},
        quantity={"lot_size": Decimal("1000"), "quantity_unit": "tonne"},
        delivery={"registry": "UNION_REGISTRY", "transfer_mechanism": "registry_transfer", "mechanism": "registry_transfer"},
        regulatory=RegulatorySpecification(
            environmental_schemes=(
                EnvironmentalSchemeSpecification(
                    scheme_id="EU_ETS",
                    registry_id="UNION_REGISTRY",
                    eligible_vintages=(2027,),
                    eligible_compliance_periods=("PHASE_4",),
                ),
            )
        ),
        lifecycle={"expiry": "december"},
        settlement={"method": "physical", "currency": "EUR"},
    )
    assert validate_specification(carbon).is_valid is True

    # 11. Freight derivative: route index, contract multiplier
    ffa = compose_specification(
        commodity_profile="dry_bulk",
        instrument_profile="freight",
        specification_id="SYN.FFA.C5TC",
        version="1.0.0",
        product_id="SYN_C5TC",
        commodity_id="DRY_BULK_FREIGHT",
        name="Synthetic Capesize Time-Charter FFA",
        market_type=MarketType.OTC,
        settlement_type=SettlementType.CASH,
        underlying={"vessel_class": "Capesize", "route": "C5TC"},
        quotation={"currency": "USD", "price_unit": "USD/day", "charter_basis": "time_charter", "tick_size": Decimal("25")},
        quantity={"lot_size": Decimal("1"), "quantity_unit": "day", "contract_multiplier": Decimal("1")},
        pricing={"benchmark_id": "SYN.BALTIC.C5TC"},
        lifecycle={"expiry": "month_end"},
        settlement={"method": "cash", "currency": "USD"},
    )
    assert validate_specification(ffa).is_valid is True

    # 12. Weather derivative: observation index, observation period
    wx = compose_specification(
        commodity_profile="weather",
        instrument_profile="weather",
        specification_id="SYN.WX.HDD",
        version="1.0.0",
        product_id="SYN_HDD",
        commodity_id="WEATHER_TEMP",
        name="Synthetic London HDD Swap",
        market_type=MarketType.OTC,
        settlement_type=SettlementType.CASH,
        underlying={"station": "EGLL", "observation_index": "HDD"},
        quotation={"currency": "GBP", "unit": "index_point", "tick_size": Decimal("1")},
        quantity={"index_multiplier": Decimal("20"), "unit": "index_point"},
        lifecycle={"observation_period": "2027-01"},
        pricing={"period": "2027-01"},
        settlement={"method": "cash", "currency": "GBP"},
    )
    assert validate_specification(wx).is_valid is True


def test_scenarios_13_to_18_lng_concentrates_spread_fx_history_and_custom_provider() -> None:
    # 13. Physical LNG contract: cargo quantity, energy basis, terminal
    lng = compose_specification(
        commodity_profile="lng",
        instrument_profile="physical",
        specification_id="SYN.LNG.CARGO",
        version="1.0.0",
        product_id="SYN_LNG",
        commodity_id="LNG",
        name="Synthetic DES LNG Cargo",
        market_type=MarketType.PHYSICAL,
        settlement_type=SettlementType.PHYSICAL,
        quotation={"currency": "USD", "price_unit": "USD/MMBtu", "tick_size": Decimal("0.005")},
        quantity={"cargo_quantity": Decimal("3400000"), "quantity_unit": "MMBtu"},
        delivery={"terminal": "GATE_ROTTERDAM", "mechanism": "vessel_discharge"},
        quality={"grade": "STANDARD_LNG", "energy_basis": "HHV", "composition": "CH4>=85%"},
        contractual=ContractualSpecification(
            delivery_terms=ContractualDeliveryTerms(
                named_location="GATE_ROTTERDAM",
                incoterm=Incoterm2020.DAP,
                delivery_mechanism=PhysicalDeliveryMechanism.VESSEL_DISCHARGE,
            ),
            payment_terms=ContractualPaymentTerms(term_type=PaymentTermType.LETTER_OF_CREDIT),
        ),
        lifecycle={"expiry": "delivery_window"},
        settlement={"method": "physical", "currency": "USD"},
    )
    assert validate_specification(lng).is_valid is True

    # 14. Concentrate contract: assay, payable content, provisional pricing
    conc = compose_specification(
        commodity_profile="concentrates",
        instrument_profile="physical",
        specification_id="SYN.CU.CONC",
        version="1.0.0",
        product_id="SYN_CU_CONC",
        commodity_id="COPPER_CONCENTRATE",
        name="Synthetic Copper Concentrate Offtake",
        market_type=MarketType.PHYSICAL,
        settlement_type=SettlementType.PHYSICAL,
        quotation={"currency": "USD", "price_unit": "USD/tonne", "tick_size": Decimal("0.01")},
        quantity={"lot_size": Decimal("10000"), "quantity_unit": "tonne"},
        delivery={"location": "CHILE_PORT", "mechanism": "vessel_loading"},
        quality={
            "grade": "CU_28PCT",
            "payable_metal": "Cu_96.5pct_min_ded_1unit",
            "assay": "umpire_splitting_limits",
            "moisture": "max_9pct_DMT",
            "impurity_adjustments": "As_Bi_Sb_penalties",
        },
        pricing=PricingSpecification(
            pricing_method=PricingMethod.PROVISIONAL_PRICE,
            currency="USD",
            quotation_unit="tonne",
            provisional=ProvisionalPriceSpecification(
                preliminary_reference_id="SYN.LME.CU.PROV",
                final_reference_id="SYN.LME.CU.QP_M3",
                provisional_percentage=Decimal("0.90"),
                requires_final_assay=True,
            ),
        ),
        contractual=ContractualSpecification(payment_terms=ContractualPaymentTerms(term_type=PaymentTermType.PROVISIONAL_PAYMENT)),
        lifecycle={"expiry": "shipment_month"},
        settlement={"method": "physical", "currency": "USD"},
    )
    assert validate_specification(conc).is_valid is True

    # 15. Multi-leg spread: compatible legs, ratios, quotation units
    spread = compose_specification(
        commodity_profile="refined_products",
        instrument_profile="spread",
        specification_id="SYN.CRACK.321",
        version="1.0.0",
        product_id="SYN_CRACK",
        commodity_id="REFINED_PRODUCTS",
        name="Synthetic 3-2-1 Crack Spread",
        market_type=MarketType.EXCHANGE,
        settlement_type=SettlementType.CASH,
        underlying={"leg_references": ("RBOB", "ULSD", "WTI"), "signs": (1, 1, -1), "ratios": (2, 1, 3)},
        quotation={"currency": "USD", "price_unit": "USD/bbl", "quotation_basis": "crack_spread", "tick_size": Decimal("0.01")},
        quantity={"lot_size": Decimal("1000"), "quantity_unit": "bbl"},
        pricing={"benchmark_id": "SYN.CRACK.INDEX"},
        lifecycle={"expiry": "monthly"},
        settlement={"method": "cash", "currency": "USD"},
    )
    assert validate_specification(spread).is_valid is True

    # 16. Multi-currency physical contract: currency roles and settlement conversion
    fx_ref = FxReferenceSpecification(base_currency="EUR", quote_currency="USD", fx_benchmark_id="ECB_EURUSD")
    multi_ccy = compose_specification(
        commodity_profile="crude_oil",
        instrument_profile="physical",
        specification_id="SYN.OIL.MULTICCY",
        version="1.0.0",
        product_id="SYN_OIL_EUR",
        commodity_id="CRUDE_OIL",
        name="Synthetic USD-Quoted EUR-Settled Crude Cargo",
        market_type=MarketType.PHYSICAL,
        settlement_type=SettlementType.PHYSICAL,
        quotation={"currency": "USD", "price_unit": "USD/bbl", "tick_size": Decimal("0.01")},
        quantity={"lot_size": Decimal("100000"), "quantity_unit": "bbl"},
        delivery={"location": "ROTTERDAM", "delivery_mechanism": "vessel_discharge"},
        quality={"grade": "BRENT", "api_gravity": Decimal("38.3"), "sulphur": Decimal("0.37")},
        currency=CurrencySpecification(
            quotation=QuotationCurrencySpecification(currency="USD"),
            settlement=SettlementCurrencySpecification(currency="EUR", fx_reference=fx_ref),
        ),
        contractual=ContractualSpecification(payment_terms=ContractualPaymentTerms(term_type=PaymentTermType.NET_N)),
        lifecycle={"expiry": "delivery_month"},
        settlement={"method": "physical", "currency": "EUR", "fx_benchmark_id": "ECB_EURUSD"},
    )
    assert validate_specification(multi_ccy).is_valid is True

    # 17. Historical specification change: effective-dated lot-size amendment
    change = EffectiveSpecificationOverride(
        override_id="SYN-AMEND-2027H2",
        target_specification_id="SYN.CRACK.321",
        category=OverrideTargetCategory.CONTRACT_SIZE,
        field_path=("quantity", "lot_size"),
        value=Decimal("500"),
        effective_from=date(2027, 7, 1),
    )
    assert apply_specification_override(spread, change, effective_date=date(2027, 4, 1)).effective_specification.quantity["lot_size"] == Decimal("1000")
    assert apply_specification_override(spread, change, effective_date=date(2027, 8, 1)).effective_specification.quantity["lot_size"] == Decimal("500")

    # 18. External proprietary product through complete custom provider socket
    custom_adapter = CustomSpecificationAdapter(
        "desk_proprietary_db",
        category=ProviderCategory.INTERNAL_TRADING_SYSTEM,
        list_fn=lambda: [lng, conc, spread, multi_ccy],
    )
    prop_reg = SpecificationRegistry()
    prop_reg.register_provider(custom_adapter)
    assert prop_reg.get_product("SYN_LNG").specification_id == "SYN.LNG.CARGO"
    assert prop_reg.get_product("SYN_CU_CONC").specification_id == "SYN.CU.CONC"

"""End-to-end integration tests for Sections 17.1 (Calendar), 17.2 (Units), and 17.3 (Layering)."""

from __future__ import annotations

import ast
from datetime import UTC, date, datetime, time
from decimal import Decimal
from pathlib import Path

import pytest

from commodex.core.calendar.delivery_periods import delivery_schedule, parse_period
from commodex.core.calendar.enums import BusinessDayConvention, CalendarType
from commodex.core.calendar.registry import CalendarRegistry
from commodex.core.calendar.sessions import SessionCalendar, SessionSchedule
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarProvenance,
    HolidayRule,
    SessionTemplate,
    WeekMask,
)
from commodex.core.conventions import (
    ConventionFamily,
    ConventionRegistry,
    ConventionSpec,
    EffectivePeriod,
)
from commodex.core.conventions.benchmarks import (
    BenchmarkAveragingConvention,
    BenchmarkAveragingMethod,
)
from commodex.core.conventions.collateral import CashCollateralRemunerationRule
from commodex.core.conventions.contract import (
    ExpiryRuleType,
    ExpiryTreatmentConvention,
    NoticeDayCountUnit,
    NoticeRule,
    NoticeType,
)
from commodex.core.conventions.day_count import (
    calculate_delivery_fraction,
    count_delivery_days,
    count_delivery_hours,
    scheduled_trading_exposure,
)
from commodex.core.conventions.delivery import (
    DeliveryConvention,
    DeliveryLocation,
    DeliveryMechanismConvention,
    LocationType,
)
from commodex.core.conventions.integration import (
    bus_252_year_fraction,
    calculate_contract_notional,
    collateral_remuneration_quantity,
    convert_quality_measurement,
    convert_settlement_quantity,
    freight_settlement_amount,
    power_settlement_energy,
    resolve_delivery_window,
    resolve_historical_convention_and_calendar,
    resolve_nomination_deadline,
    resolve_option_expiry_date,
)
from commodex.core.conventions.payment import (
    PaymentConvention,
    PaymentLagUnit,
    PaymentTermType,
    default_payment_terms,
)
from commodex.core.conventions.quotation import QuotationPreset, default_quotation_convention
from commodex.core.conventions.enums import RoundingMode
from commodex.core.conventions.settlement import (
    FxSettlementConvention,
    PhysicalDeliveryMechanism,
    RoundingStage,
    SettlementCurrencyRule,
    StageRoundingRule,
    convert_settlement_currency,
)
from commodex.core.units import GasAssay, GasReferenceConditions, Q_, parse_unit


def _banking_calendar(version: str = "1") -> CalendarDefinition:
    return CalendarDefinition(
        calendar_id="BUSINESS.INT_BANK",
        name="Integration Test Banking Calendar",
        calendar_type=CalendarType.BANKING,
        timezone="UTC",
        weekmask=WeekMask.MON_FRI,
        holiday_rules=(HolidayRule(name="Test June Holiday", month=6, day=8),),
        session_templates=(
            SessionTemplate(
                name="regular",
                open_local=time(9, 0),
                close_local=time(17, 0),
                applicable_weekdays=WeekMask.MON_FRI,
            ),
        ),
        overrides=(),
        valid_from=date(2020, 1, 1),
        valid_to=date(2030, 12, 31),
        version=version,
        provenance=CalendarProvenance(source="integration-test"),
    )


# ---------------------------------------------------------------------------
# 17.1 Calendar integration (all 10 rows)
# ---------------------------------------------------------------------------


def test_calendar_integration_bus252_trading_gas_power_and_benchmarks():
    cal = _banking_calendar()

    # 1. BUS/252 -> Business-day counting
    # Fri 2026-06-05 .. Fri 2026-06-12: Fri 5, Tue 9, Wed 10, Thu 11 = 4 business days (Mon 8 holiday)
    yf_252 = bus_252_year_fraction(date(2026, 6, 5), date(2026, 6, 12), calendar=cal)
    assert yf_252 == Decimal(4) / Decimal(252)

    # 2. Trading-year exposure -> Trading sessions
    sess_cal = SessionCalendar(
        calendar_id="INT-EXCH",
        timezone="UTC",
        schedules=(
            SessionSchedule(
                templates=(
                    SessionTemplate(
                        name="regular",
                        open_local=time(9, 0),
                        close_local=time(17, 0),
                        applicable_weekdays=WeekMask.MON_FRI,
                    ),
                )
            ),
        ),
        business_calendar=cal,
        valid_from=date(2020, 1, 1),
        valid_to=date(2030, 12, 31),
    )
    trading = scheduled_trading_exposure(date(2026, 6, 5), date(2026, 6, 12), calendar=sess_cal)
    assert trading.trading_sessions == 4
    assert trading.trading_hours == Decimal("32")

    # 3. Gas-day exposure -> Gas delivery periods (06:00 Europe/Amsterdam gas day)
    gas_period = parse_period("2026-06", convention="EUROPEAN_GAS")
    gas_sched = delivery_schedule(gas_period)
    assert count_delivery_days(gas_sched) == 30

    # 4. Power-hour exposure -> Delivery intervals (June 2026 = 30 * 24 = 720 hours)
    power_period = parse_period("2026-06", convention="EUROPEAN_POWER")
    power_sched = delivery_schedule(power_period)
    assert count_delivery_hours(power_sched) == Decimal("720")
    assert calculate_delivery_fraction(power_sched, power_sched) == Decimal("1")

    # 5. Benchmark averaging -> Assessment schedule
    avg_conv = BenchmarkAveragingConvention(method=BenchmarkAveragingMethod.ARITHMETIC_MEAN)
    assert avg_conv.aggregate([Decimal("70.00"), Decimal("72.00"), Decimal("74.00")]) == Decimal("72.00")


def test_calendar_integration_payment_expiry_delivery_historical_and_nomination():
    cal = _banking_calendar()

    # 6. Payment lags -> Settlement calendars
    pay = PaymentConvention(
        convention_id="PAY-NET3-BUS",
        version="1",
        payment_terms=default_payment_terms(
            PaymentTermType.NET_N, lag_days=3, lag_unit=PaymentLagUnit.BUSINESS_DAYS, calendar_id="BUSINESS.INT_BANK"
        ),
    )
    ev = pay.resolve_payment_event(date(2026, 6, 5), cal)
    assert ev.due_date == date(2026, 6, 11)

    # 7. Option expiry conventions -> Expiry rules
    expiry = ExpiryTreatmentConvention(
        rule_type=ExpiryRuleType.BUSINESS_DAY_OFFSET,
        calendar_id="BUSINESS.INT_BANK",
        business_day_convention=BusinessDayConvention.PRECEDING,
        anchor_reference="delivery_month_start",
        offset_days=-3,
        offset_unit=NoticeDayCountUnit.BUSINESS_DAYS,
    )
    # 3 business days before Thu 2026-06-11 -> Wed 10 (1), Tue 9 (2), Fri 5 (3, skipping Mon 8 holiday!)
    assert resolve_option_expiry_date(expiry, date(2026, 6, 11), calendar=cal) == date(2026, 6, 5)

    # 8. Physical delivery windows -> Physical market calendars
    delivery = DeliveryConvention(
        convention_id="DELIV-POWER-DE",
        version="1",
        mechanism=DeliveryMechanismConvention(mechanism=PhysicalDeliveryMechanism.GRID_DELIVERY),
        location=DeliveryLocation(
            location_id="DE_LU", location_type=LocationType.GRID_ZONE, timezone="Europe/Berlin"
        ),
    )
    schedule = resolve_delivery_window(delivery, "2026-06", convention="EUROPEAN_POWER")
    assert schedule.delivery_hours == Decimal("720")
    assert schedule.delivery_days == 30

    # 9. Historical convention changes -> Versioned calendar references
    conv_reg = ConventionRegistry()
    conv_reg.register(
        ConventionSpec(
            convention_id="HIST.SETTLE",
            family=ConventionFamily.SETTLEMENT,
            version="1",
            parameters={"method": "cash", "settlement_lag_days": 3},
            effective_period=EffectivePeriod(start=date(2020, 1, 1), end=date(2025, 12, 31)),
        )
    )
    conv_reg.register(
        ConventionSpec(
            convention_id="HIST.SETTLE",
            family=ConventionFamily.SETTLEMENT,
            version="2",
            parameters={"method": "cash", "settlement_lag_days": 1},
            effective_period=EffectivePeriod(start=date(2026, 1, 1), end=None),
        )
    )
    cal_reg = CalendarRegistry()
    cal_reg.register_calendar(cal)
    spec_2024, resolved_cal = resolve_historical_convention_and_calendar(
        conv_reg, cal_reg, "HIST.SETTLE", "BUSINESS.INT_BANK", effective_date=date(2024, 6, 1)
    )
    spec_2026, _ = resolve_historical_convention_and_calendar(
        conv_reg, cal_reg, "HIST.SETTLE", "BUSINESS.INT_BANK", effective_date=date(2026, 6, 1)
    )
    assert spec_2024.version == "1"
    assert spec_2026.version == "2"
    assert resolved_cal.calendar_id == "BUSINESS.INT_BANK"

    # 10. Nomination deadlines -> Operational schedules
    nom_rule = NoticeRule(
        notice_type=NoticeType.DELIVERY_NOTICE,
        notice_period=2,
        unit=NoticeDayCountUnit.BUSINESS_DAYS,
        anchor_reference="delivery_start",
        calendar_id="BUSINESS.INT_BANK",
        cutoff_time=time(14, 0),
        timezone="UTC",
    )
    deadline = resolve_nomination_deadline(nom_rule, date(2026, 6, 10), calendar=cal)
    # 2 business days before Wed 2026-06-10 -> Tue 9 (1), Fri 5 (2, skipping Mon 8 holiday!)
    assert deadline == datetime(2026, 6, 5, 14, 0, tzinfo=UTC)


# ---------------------------------------------------------------------------
# 17.2 Units integration (all 10 rows)
# ---------------------------------------------------------------------------


def test_units_integration_all_ten_capabilities():
    # 1. Contract notional -> Price and quantity dimensions
    notional = calculate_contract_notional(
        Decimal("75.50"), Decimal("1000"), price_unit="USD/bbl", quantity_unit="bbl"
    )
    assert Decimal(str(notional.magnitude)) == Decimal("75500.0")
    assert str(notional.units) == "USD"

    with pytest.raises(ValueError, match="did not reduce to a currency"):
        calculate_contract_notional(
            Decimal("75.50"), Decimal("1000"), price_unit="USD/bbl", quantity_unit="MWh"
        )

    # 2. Tick value -> Price increment and contract multiplier (US cents/bushel -> USD!)
    corn_q = default_quotation_convention(
        QuotationPreset.US_CENTS_PER_BUSHEL, contract_size=Decimal("5000")
    )
    # 0.25 cents/bu * 5000 bu = $12.50
    assert corn_q.tick_value() == Decimal("12.50")

    # 3. Physical settlement -> Quantity conversion (tonne -> lb / kg)
    kg_qty = convert_settlement_quantity(Decimal("2.5"), "kg", source_unit="tonne")
    assert Decimal(str(kg_qty.magnitude)) == Decimal("2500.0")

    # 4. Invoice calculation + 9. FX settlement -> Currency conversion
    fx_conv = FxSettlementConvention(
        currency_rule=SettlementCurrencyRule(settlement_currency="EUR", fx_benchmark_id="ECB_1415"),
        amount_rounding=StageRoundingRule(RoundingStage.FINAL_INVOICE, RoundingMode.HALF_UP, decimal_places=2),
    )
    fx_res = fx_conv.convert_amount(
        Decimal("100000"), "USD", fx_rates={("USD", "EUR"): Decimal("0.9200")}
    )
    assert fx_res.target_amount == Decimal("92000.00")
    assert fx_res.target_currency == "EUR"
    assert str(fx_res.to_units_quantity().units) == "EUR"

    # Direct helper check
    same_ccy = convert_settlement_currency(Decimal("500"), "USD", "USD")
    assert same_ccy.target_amount == Decimal("500")

    # 5. Quality adjustment -> Quality measurement units (ppm <-> %)
    pct = convert_quality_measurement(Decimal("500"), "ppm", "percent")
    assert abs(pct - Decimal("0.05")) < Decimal("1e-12")

    # 6. Power settlement -> MW to MWh directly from Calendar DeliverySchedule
    power_sched = delivery_schedule(parse_period("2026-06", convention="EUROPEAN_POWER"))
    energy = power_settlement_energy(Decimal("50"), power_sched)
    assert Decimal(str(energy.magnitude)) == Decimal("36000")
    assert energy.units == parse_unit("MWh")

    # 7. Gas settlement -> Volume, mass and energy relationships
    gas_assay = GasAssay("european_gas", gcv_mj_per_sm3=39.0)
    gas_energy = convert_settlement_quantity(
        Decimal("1000"),
        "MWh",
        source_unit="Sm3",
        assay=gas_assay,
    )
    assert Decimal(str(gas_energy.magnitude)) > Decimal("10")
    assert gas_energy.units == parse_unit("MWh")

    # 8. Freight settlement -> Mass, distance and time bases
    tc_freight = freight_settlement_amount(
        Decimal("25000"), Decimal("14"), rate_unit="USD/day", basis_unit="day"
    )
    assert Decimal(str(tc_freight.magnitude)) == Decimal("350000")
    voyage_freight = freight_settlement_amount(
        Decimal("18.50"), Decimal("50000"), rate_unit="USD/tonne", basis_unit="tonne"
    )
    assert Decimal(str(voyage_freight.magnitude)) == Decimal("925000.0")

    # 10. Collateral remuneration -> Interest and currency amounts
    rem_rule = CashCollateralRemunerationRule(
        currency="USD", reference_rate_id="SOFR", day_count_convention="ACT/360"
    )
    rem_qty = collateral_remuneration_quantity(
        rem_rule, Decimal("1200000"), Decimal("0.06"), date(2026, 6, 1), date(2026, 7, 1)
    )
    assert abs(Decimal(str(rem_qty.magnitude)) - Decimal("6000")) < Decimal("1e-12")
    assert str(rem_qty.units) == "USD"


# ---------------------------------------------------------------------------
# 17.3 Prevent circular dependencies (strict static AST layering check)
# ---------------------------------------------------------------------------


def test_strict_package_layering_prevents_circular_dependencies():
    core_root = Path(__file__).resolve().parents[3] / "src" / "commodex" / "core"
    forbidden_by_layer = {
        "units": {"calendar", "conventions", "instruments", "pricing", "portfolio", "risk"},
        "calendar": {"conventions", "instruments", "pricing", "portfolio", "risk"},
        "conventions": {"instruments"},
    }

    violations: list[tuple[str, str]] = []
    for layer, forbidden in forbidden_by_layer.items():
        layer_dir = core_root / layer
        assert layer_dir.is_dir(), f"Missing core layer directory {layer_dir}"
        for py_file in layer_dir.rglob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        parts = alias.name.split(".")
                        if parts[:2] == ["commodex", "core"] and len(parts) >= 3 and parts[2] in forbidden:
                            violations.append((str(py_file), alias.name))
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    parts = mod.split(".") if mod else []
                    if node.level == 0:
                        if parts[:2] == ["commodex", "core"] and len(parts) >= 3 and parts[2] in forbidden:
                            violations.append((str(py_file), mod))
                    else:
                        # Relative import climbing out of the layer directory
                        rel_parts = py_file.relative_to(core_root).parts
                        depth_inside_layer = len(rel_parts) - 2  # excludes layer name & filename
                        if node.level > depth_inside_layer:
                            target_pkg = parts[0] if parts else ""
                            if target_pkg in forbidden:
                                violations.append((str(py_file), f"{'.' * node.level}{mod}"))

    assert violations == [], f"Circular/upward layering violations found: {violations}"

"""Integration tests for core/calendar x core/units contract conversions and optional adapters."""

from __future__ import annotations

import subprocess
import sys
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from commodex.core import calendar
from commodex.core.calendar.adapters import (
    cross_check_calendars,
    import_calendar_definition,
    import_exchange_calendar,
    import_holidays_calendar,
    import_pmc_calendar,
)
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.exceptions import (
    BackendUnavailableError,
    InvalidCalendarPayloadError,
)
from commodex.core.calendar.types import DateRange
from commodex.core.units import Q_
from commodex.core.units.advanced import (
    ContractFlowBasis,
    annual_storage_rate_to_cost,
    capacity_rate_to_amount,
    daily_flow_to_volume,
    lot_price_to_amount,
    monthly_quantity_to_total,
    peak_power_intervals_to_value,
    power_to_energy,
    thermal_power_to_energy,
)
from commodex.core.units.exceptions import (
    MissingReferenceConditionsError,
    UnsupportedConversionError,
)


class TestCircularImportAndBoundaryIsolation:
    def test_no_circular_imports_between_calendar_and_units(self):
        code_cal = (
            "import sys, commodex.core.calendar as cal; "
            "assert 'pint' not in sys.modules; "
            "assert 'commodex.core.units' not in sys.modules"
        )
        code_units = (
            "import sys, commodex.core.units as cu; "
            "assert 'commodex.core.calendar' not in sys.modules"
        )
        for stmt in (code_cal, code_units):
            proc = subprocess.run(
                [sys.executable, "-c", stmt],
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode == 0, proc.stderr


class TestCalendarSupplyDurationsAndUnitsConversions:
    def test_uk_power_q1_2027_both_api_styles_and_dst_hours(self):
        period = calendar.parse_period("Q1-2027", convention="UK_POWER")
        # 2027-01 (31*24=744) + 2027-02 (28*24=672) + 2027-03 (31*24 - 1 DST = 743) = 2159 hours
        hours = period.delivery_hours(profile="BASELOAD")
        assert hours == Decimal(2159)

        schedule = calendar.delivery_schedule(period, product="BASELOAD")
        assert schedule.delivery_hours == Decimal(2159)
        assert schedule.delivery_days == 90
        assert schedule.charging_months == Decimal(3)
        assert len(schedule.intervals) == 1

        energy_direct = (Q_(10, "MW") * Q_(float(schedule.delivery_hours), "hour")).to(
            "MWh"
        )
        assert energy_direct.magnitude == pytest.approx(21590.0)
        energy_helper = power_to_energy(Q_(10, "MW"), schedule)
        assert energy_helper.to("MWh").magnitude == pytest.approx(21590.0)

        # Variable MW profile across inspectable intervals (use PEAKLOAD windows -> 64 weekdays in Q1 2027)
        peak_sched = calendar.delivery_schedule(period, product="PEAKLOAD")
        assert (
            len(peak_sched.intervals) == 64
        )  # Jan(21)+Feb(20)+Mar(23) Mon-Fri days in Q1 2027
        profile_mws = [10.0 + (i % 3) for i in range(len(peak_sched.intervals))]
        peak_val = peak_power_intervals_to_value(
            peak_sched, profile_mws, Decimal("65.50")
        )
        assert peak_val.interval_count == 64
        assert peak_val.total_hours == peak_sched.delivery_hours
        assert peak_val.total_value > Decimal(0)

    def test_gas_day_25h_dst_fixed_daily_allocation_vs_constant_flow_rate(self):
        # 2027-10-31 02:00 BST -> 01:00 GMT clock fallback makes the 2027-10-30 UK gas day 25 hours (05:00 BST -> 05:00 GMT)
        gas_day_period = calendar.parse_period(date(2027, 10, 30), convention="UK_GAS")
        gas_sched = calendar.delivery_schedule(gas_day_period, product="GAS_DAY")
        assert gas_sched.delivery_days == 1
        assert gas_sched.delivery_hours == Decimal(25)

        fixed_qty = daily_flow_to_volume(
            Q_(1000, "therm"),
            gas_sched,
            flow_basis=ContractFlowBasis.FIXED_DAILY_ALLOCATION,
        )
        assert fixed_qty.to("therm").magnitude == pytest.approx(1000.0)

        flow_qty = daily_flow_to_volume(
            Q_(1000, "therm/day"),
            gas_sched,
            flow_basis=ContractFlowBasis.CONSTANT_FLOW_RATE,
        )
        assert flow_qty.to("therm").magnitude == pytest.approx(
            1000.0 * 25.0 / 24.0, rel=1e-9
        )

        # Same explicit separation works for barrels/day and MMBtu/day
        april_sched = calendar.delivery_schedule(
            calendar.parse_period("2027-04", convention="US_GAS")
        )
        assert april_sched.delivery_days == 30
        bbl_total = daily_flow_to_volume(
            Q_(50000, "bbl/day"),
            april_sched,
            flow_basis=ContractFlowBasis.FIXED_DAILY_ALLOCATION,
            target_unit="bbl",
        )
        assert bbl_total.magnitude == pytest.approx(1_500_000.0)
        mmbtu_total = daily_flow_to_volume(
            Q_(10000, "MMBtu/day"),
            april_sched,
            flow_basis=ContractFlowBasis.CONSTANT_FLOW_RATE,
            target_unit="MMBtu",
        )
        assert mmbtu_total.magnitude == pytest.approx(300_000.0)

    def test_remaining_contract_table_conversions(self):
        sched_q1 = calendar.delivery_schedule(
            calendar.parse_period("Q1-2027", convention="UK_POWER")
        )

        # MWth -> thermal MWh vs electrical output requiring efficiency
        th = thermal_power_to_energy(Q_(20, "MW"), sched_q1)
        assert th.is_thermal is True
        assert th.quantity.to("MWh").magnitude == pytest.approx(20.0 * 2159.0)
        with pytest.raises(UnsupportedConversionError):
            thermal_power_to_energy(Q_(20, "MW"), sched_q1, target_output="electrical")
        elec = th.to_electrical(efficiency="0.5")
        assert elec.to("MWh").magnitude == pytest.approx(10.0 * 2159.0)

        # Tonnes/month -> tonnes with partial-month rule check
        total_t = monthly_quantity_to_total(Q_(2500, "t"), sched_q1)
        assert total_t.to("t").magnitude == pytest.approx(7500.0)
        partial_sched = calendar.delivery_schedule(
            calendar.parse_period(DateRange(date(2027, 4, 1), date(2027, 4, 16)))
        )
        with pytest.raises(UnsupportedConversionError):
            monthly_quantity_to_total(
                Q_(3000, "t"), partial_sched, partial_month_rule="reject"
            )
        prorated_t = monthly_quantity_to_total(
            Q_(3000, "t"), partial_sched, partial_month_rule="prorate"
        )
        assert prorated_t.to("t").magnitude == pytest.approx(1500.0)

        # Currency/MW/month -> total amount
        cap_amt = capacity_rate_to_amount(
            Decimal(4000), Q_(50, "MW"), schedule=sched_q1
        )
        assert cap_amt == Decimal(600000)

        # Currency/lot -> fee amount & physical notional
        lot_res = lot_price_to_amount(
            Decimal("75.50"), 10, contract_size_per_lot=Q_(25, "t")
        )
        assert lot_res.total_amount == Decimal("755.00")
        assert lot_res.contract_notional.to("t").magnitude == pytest.approx(250.0)

        # Annual storage rate -> period cost (flat & per_unit_capacity)
        cost_flat = annual_storage_rate_to_cost(
            Decimal(36500), schedule=sched_q1, day_count_basis="ACTUAL/365"
        )
        assert cost_flat == Decimal(9000)
        with pytest.raises(MissingReferenceConditionsError):
            annual_storage_rate_to_cost(
                Decimal(12), charging_days=90, billing_basis="per_unit_capacity"
            )
        cost_cap = annual_storage_rate_to_cost(
            Decimal("3.65"),
            charging_days=100,
            day_count_basis=365,
            contracted_capacity=Q_(10000, "MWh"),
            billing_basis="per_unit_capacity",
        )
        assert cost_cap == Decimal("10000.00")


class TestOptionalCalendarAdapters:
    def test_missing_optional_packages_raise_backend_unavailable(self, monkeypatch):
        import commodex.core.calendar.adapters.calendar_import as ci_mod
        import commodex.core.calendar.adapters.exchange_calendars as ec_mod
        import commodex.core.calendar.adapters.pandas_market_calendars as pmc_mod

        def _missing(name):
            raise ModuleNotFoundError(name)

        monkeypatch.setattr(pmc_mod, "import_module", _missing)
        monkeypatch.setattr(ec_mod, "import_module", _missing)
        monkeypatch.setattr(ci_mod, "import_module", _missing)

        with pytest.raises(BackendUnavailableError):
            import_pmc_calendar("NYSE", date(2027, 1, 1), date(2027, 2, 1))
        with pytest.raises(BackendUnavailableError):
            import_exchange_calendar("XNYS", date(2027, 1, 1), date(2027, 2, 1))
        with pytest.raises(BackendUnavailableError):
            import_holidays_calendar("GB", [2027])
        with pytest.raises(BackendUnavailableError):
            import_calendar_definition(
                {"calendar_id": "X"}, validate_with_pydantic=True
            )

    def test_injected_adapters_pydantic_validation_and_cross_check(self):
        import importlib.util

        # Duck-typed schedule works even when pandas is absent (e.g. supported-platforms CI)
        class _DuckTable:
            def iterrows(self):
                return iter(
                    [
                        (
                            date(2027, 1, 4),
                            {
                                "market_open": datetime(2027, 1, 4, 9, 0, tzinfo=UTC),
                                "market_close": datetime(2027, 1, 4, 17, 0, tzinfo=UTC),
                                "break_start": None,
                                "break_end": None,
                            },
                        ),
                        (
                            date(2027, 1, 5),
                            {
                                "market_open": datetime(2027, 1, 5, 9, 30, tzinfo=UTC),
                                "market_close": datetime(2027, 1, 5, 17, 0, tzinfo=UTC),
                                "break_start": datetime(2027, 1, 5, 12, 0, tzinfo=UTC),
                                "break_end": datetime(2027, 1, 5, 13, 0, tzinfo=UTC),
                            },
                        ),
                    ]
                )

        # Mock pandas_market_calendars
        class _FakePMC:
            class _Cal:
                def schedule(self, start_date, end_date):
                    if importlib.util.find_spec("pandas") is not None:
                        import pandas as pd

                        return pd.DataFrame(
                            {
                                "market_open": [
                                    pd.Timestamp("2027-01-04 09:00Z"),
                                    pd.Timestamp("2027-01-05 09:30Z"),
                                ],
                                "market_close": [
                                    pd.Timestamp("2027-01-04 17:00Z"),
                                    pd.Timestamp("2027-01-05 17:00Z"),
                                ],
                                "break_start": [
                                    pd.NaT,
                                    pd.Timestamp("2027-01-05 12:00Z"),
                                ],
                                "break_end": [
                                    pd.NaT,
                                    pd.Timestamp("2027-01-05 13:00Z"),
                                ],
                            },
                            index=pd.to_datetime(["2027-01-04", "2027-01-05"]),
                        )
                    return _DuckTable()

            def get_calendar(self, name):
                return self._Cal()

        pmc_res = import_pmc_calendar(
            "FAKE", date(2027, 1, 4), date(2027, 1, 7), backend=_FakePMC()
        )
        assert pmc_res.open_dates == (date(2027, 1, 4), date(2027, 1, 5))
        assert pmc_res.closed_weekdays == (date(2027, 1, 6),)
        assert len(pmc_res.session_intervals) == 2
        assert len(pmc_res.break_intervals) == 1

        # Cross check against Commodex calendar (Jan 6 open in Commodex, closed in FAKE)
        report = cross_check_calendars(
            BusinessDayCalendar(), pmc_res.calendar, date(2027, 1, 4), date(2027, 1, 7)
        )
        assert report.matches is False
        assert report.only_in_primary == (date(2027, 1, 6),)

        # Mock holidays package
        class _FakeHolidays:
            def country_holidays(self, country, subdiv=None, years=None):
                return {date(2027, 1, 1): "New Year's Day"}

        h_cal = import_holidays_calendar("GB", [2027], backend=_FakeHolidays())
        assert not h_cal.is_business_day(date(2027, 1, 1))

        # Direct payload validation (works even when pydantic is absent)
        defn_plain = import_calendar_definition(
            {
                "calendar_id": "BUSINESS.IMPORTED",
                "name": "Imported Calendar",
                "effective_from": "2027-01-01",
                "holidays": [{"name": "New Year", "month": 1, "day": 1}],
            },
            validate_with_pydantic=False,
        )
        assert defn_plain.calendar_id == "BUSINESS.IMPORTED"
        with pytest.raises(InvalidCalendarPayloadError):
            import_calendar_definition(
                {"name": "Missing ID"}, validate_with_pydantic=False
            )

        # Pydantic payload validation when pydantic is installed
        if importlib.util.find_spec("pydantic") is not None:
            defn = import_calendar_definition(
                {
                    "calendar_id": "BUSINESS.IMPORTED",
                    "name": "Imported Calendar",
                    "effective_from": "2027-01-01",
                    "holidays": [{"name": "New Year", "month": 1, "day": 1}],
                },
                validate_with_pydantic=True,
            )
            assert defn.calendar_id == "BUSINESS.IMPORTED"
            with pytest.raises(InvalidCalendarPayloadError):
                import_calendar_definition(
                    {"name": "Missing ID"}, validate_with_pydantic=True
                )

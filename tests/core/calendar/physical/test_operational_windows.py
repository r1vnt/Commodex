from dataclasses import replace
from datetime import date, timedelta

import pytest

from commodex.core.calendar.periods.exceptions import (
    HistoricalPeriodCoverageError,
    IncompatiblePeriodError,
)
from commodex.core.calendar.physical.agricultural_seasons import (
    agricultural_season,
    resolve_agricultural_season,
)
from commodex.core.calendar.physical.compliance_periods import (
    ComplianceCalendar,
    resolve_compliance_calendar,
)
from commodex.core.calendar.physical.power_delivery import gb_settlement_convention
from commodex.core.calendar.physical.production_periods import (
    production_period,
    resolve_production_period,
)
from commodex.core.calendar.physical.storage_periods import (
    resolve_storage_period,
    storage_period,
)
from commodex.core.calendar.physical.windows import PhysicalWindow
from commodex.core.calendar.tenors import CustomTenor
from commodex.core.calendar.types import IntervalSet, TimeInterval, YearMonth


def test_production_excludes_maintenance_without_collapsing_the_gap(
    physical_metadata, physical_context
):
    convention = gb_settlement_convention(**physical_metadata)
    base = production_period(
        "PRODUCTION",
        facility_id="PLANT",
        tenor=YearMonth(2027, 1),
        convention=convention,
        **physical_metadata,
    )
    full = resolve_production_period(
        base, facility_id="PLANT", context=physical_context
    )
    outage = TimeInterval(
        full.start + timedelta(days=10), full.start + timedelta(days=12)
    )
    partial = resolve_production_period(
        replace(base, exclusions=IntervalSet((outage,))),
        facility_id="PLANT",
        context=physical_context,
    )
    assert (
        len(partial.eligible_intervals) == 2 and partial.purpose.value == "production"
    )
    assert sum(
        (i.duration for i in partial.eligible_intervals), timedelta()
    ) == timedelta(hours=696)


def test_storage_operation_and_facility_are_explicit(
    physical_metadata, physical_context
):
    convention = gb_settlement_convention(**physical_metadata)
    window = storage_period(
        "INJECTION",
        operation="injection",
        facility_id="STORE_A",
        tenor=CustomTenor(date(2027, 4, 1), date(2027, 10, 1)),
        convention=convention,
        **physical_metadata,
    )
    assert (
        resolve_storage_period(
            window, facility_id="STORE_A", context=physical_context
        ).end.value.month
        == 9
    )  # UTC is one hour before local October midnight.
    with pytest.raises(IncompatiblePeriodError):
        resolve_storage_period(window, facility_id="STORE_B", context=physical_context)
    with pytest.raises(ValueError):
        storage_period(
            "BAD",
            operation="inventory",
            facility_id="STORE_A",
            tenor=window.tenor,
            convention=convention,
        )


def test_crop_and_marketing_windows_require_commodity_and_region(
    physical_metadata, physical_context
):
    convention = gb_settlement_convention(**physical_metadata)
    window = agricultural_season(
        "CROP",
        kind="crop",
        commodity_id="CORN",
        region_id="REGION_A",
        tenor=CustomTenor(date(2027, 8, 1), date(2028, 8, 1)),
        convention=convention,
        **physical_metadata,
    )
    context = replace(physical_context, commodity_id="CORN")
    assert (
        resolve_agricultural_season(
            window, commodity_id="CORN", region_id="REGION_A", context=context
        ).start.value.year
        == 2027
    )
    with pytest.raises(IncompatiblePeriodError):
        resolve_agricultural_season(
            window, commodity_id="CORN", region_id="REGION_B", context=context
        )


def test_compliance_vintage_and_surrender_remain_separate(
    physical_metadata, physical_context
):
    from commodex.core.calendar.physical.nominations import NominationRule

    convention = replace(
        gb_settlement_convention(**physical_metadata), system_id="SCHEME_A"
    )
    compliance = PhysicalWindow(
        "COMPLIANCE",
        "compliance",
        "SCHEME_A",
        YearMonth(2027, 1),
        convention,
        **physical_metadata,
    )
    vintage = PhysicalWindow(
        "VINTAGE",
        "vintage",
        "SCHEME_A",
        YearMonth(2026, 1),
        convention,
        **physical_metadata,
    )
    rule = NominationRule(
        "SURRENDER",
        "SCHEME_A",
        "surrender",
        anchor="end",
        offset=timedelta(days=90),
        **physical_metadata,
    )
    result = resolve_compliance_calendar(
        ComplianceCalendar("SCHEME_A", compliance, vintage, rule),
        scheme_id="SCHEME_A",
        context=physical_context,
    )
    assert (
        result.compliance.purpose.value == "compliance"
        and result.vintage.purpose.value == "vintage"
    )
    assert (
        result.compliance.start.value.year == 2027
        and result.vintage.start.value.year == 2026
    )
    assert result.surrender.deadline == result.compliance.end + timedelta(days=90)
    with pytest.raises(IncompatiblePeriodError):
        resolve_compliance_calendar(
            ComplianceCalendar("SCHEME_A", compliance),
            scheme_id="SCHEME_B",
            context=physical_context,
        )


def test_windows_reject_later_amendments_and_preserve_projection_status(
    physical_metadata, physical_context
):
    convention = gb_settlement_convention(**physical_metadata)
    window = production_period(
        "FUTURE",
        facility_id="PLANT",
        tenor=YearMonth(2027, 1),
        convention=convention,
        **physical_metadata,
    )
    with pytest.raises(HistoricalPeriodCoverageError):
        resolve_production_period(
            replace(window, published_at=physical_context.as_of + timedelta(days=1)),
            facility_id="PLANT",
            context=physical_context,
        )
    result = resolve_production_period(
        replace(window, is_projected=True),
        facility_id="PLANT",
        context=replace(physical_context, allow_projected=True),
    )
    assert result.is_projected

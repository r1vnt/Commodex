"""Tests for Section 20 commodity inventory observables (`commodex.instruments.observables.inventory`)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import importlib

import pytest

from commodex.core.units.types import Quantity
from commodex.instruments.observables.inventory import (
    InventoryCategory,
    InventoryLossKind,
    InventoryObservationRegistry,
    compute_inventory_change,
    create_available_inventory,
    create_closing_inventory,
    create_cushion_inventory,
    create_in_transit_inventory,
    create_inventory_loss,
    create_off_warrant_inventory,
    create_on_warrant_inventory,
    create_opening_inventory,
    create_reserved_inventory,
    create_stock_report,
    create_storage_level_observation,
    create_strategic_inventory,
    create_working_inventory,
    reconcile_inventory,
    validate_inventory_observation,
    validate_inventory_reconciliation,
    validate_storage_level,
)

INVENTORY_MODULES = (
    "__init__",
    "base",
    "types",
    "opening_inventory",
    "closing_inventory",
    "working_inventory",
    "cushion_inventory",
    "available_inventory",
    "reserved_inventory",
    "strategic_inventory",
    "on_warrant",
    "off_warrant",
    "in_transit",
    "inventory_changes",
    "stock_reports",
    "storage_levels",
    "losses",
    "inventory_reconciliation",
    "validation",
)


def test_all_nineteen_inventory_modules_importable() -> None:
    for mod in INVENTORY_MODULES:
        target = (
            "commodex.instruments.observables.inventory"
            if mod == "__init__"
            else f"commodex.instruments.observables.inventory.{mod}"
        )
        assert importlib.import_module(target) is not None


def test_all_section_20_1_inventory_categories_storage_levels_and_stock_reports() -> None:
    d0 = date(2027, 6, 1)
    d1 = date(2027, 6, 8)
    pub = datetime(2027, 6, 9, 14, 30, tzinfo=timezone.utc)

    opening = create_opening_inventory("INV.OPEN", facility_id="TANK_A", commodity="crude_oil", value=Decimal("100000"), unit="bbl", as_of_date=d0)
    closing = create_closing_inventory("INV.CLOSE", facility_id="TANK_A", commodity="crude_oil", value=Decimal("112000"), unit="bbl", as_of_date=d1)
    working = create_working_inventory("INV.WORK", facility_id="CAVERN_1", commodity="natural_gas", value=Decimal("800000"), unit="MWh", as_of_date=d1)
    cushion = create_cushion_inventory("INV.CUSH", facility_id="CAVERN_1", value=Decimal("200000"), unit="MWh", as_of_date=d1)
    avail = create_available_inventory("INV.AVAIL", facility_id="TANK_A", commodity="crude_oil", value=Decimal("90000"), unit="bbl", as_of_date=d1)
    reserved = create_reserved_inventory("INV.RES", facility_id="TANK_A", commodity="crude_oil", value=Decimal("22000"), unit="bbl", as_of_date=d1, contract_reference="CTR-99")
    strategic = create_strategic_inventory("INV.SPR", facility_id="RESERVE_1", commodity="crude_oil", value=Decimal("350000000"), unit="bbl", as_of_date=d1, reserve_authority="ENERGY_AGENCY")
    on_w = create_on_warrant_inventory("INV.ONW", warehouse_id="WH_ROTTERDAM", commodity="copper", value=Decimal("4500"), unit="t", as_of_date=d1, warrant_status="live")
    off_w = create_off_warrant_inventory("INV.OFFW", warehouse_id="WH_ROTTERDAM", commodity="copper", value=Decimal("1200"), unit="t", as_of_date=d1)
    transit = create_in_transit_inventory("INV.TRN", shipment_reference="VESSEL_ALPHA", commodity="lng", value=Decimal("145000"), unit="m^3", as_of_date=d1)

    assert opening.category is InventoryCategory.OPENING
    assert closing.category is InventoryCategory.CLOSING
    assert working.category is InventoryCategory.WORKING
    assert cushion.category is InventoryCategory.CUSHION
    assert avail.category is InventoryCategory.AVAILABLE
    assert reserved.category is InventoryCategory.RESERVED and reserved.metadata["contract_reference"] == "CTR-99"
    assert strategic.category is InventoryCategory.STRATEGIC
    assert on_w.category is InventoryCategory.ON_WARRANT and on_w.warehouse_id == "WH_ROTTERDAM"
    assert off_w.category is InventoryCategory.OFF_WARRANT
    assert transit.category is InventoryCategory.IN_TRANSIT and transit.shipment_reference == "VESSEL_ALPHA"

    assert validate_inventory_observation(opening, require_registered_unit=True).is_valid is True

    # Inventory change across comparable observations vs refusal on mismatched categories
    chg = compute_inventory_change(opening, closing, change_id="CHG.1")
    assert chg.change == Decimal("12000") and chg.unit == "bbl"

    with pytest.raises(ValueError, match="Incompatible inventory categories"):
        compute_inventory_change(on_w, off_w, change_id="CHG.BAD")

    # Storage level separates working vs cushion inventory
    sl = create_storage_level_observation(
        "SL.CAV1",
        facility_id="CAVERN_1",
        commodity="natural_gas",
        as_of_date=d1,
        working_inventory=Decimal("800000"),
        working_capacity=Decimal("1000000"),
        cushion_inventory=Decimal("200000"),
        unit="MWh",
    )
    assert sl.fill_fraction == Decimal("0.8")
    assert sl.total_inventory == Decimal("1000000")
    assert validate_storage_level(sl).is_valid is True

    sl_over = create_storage_level_observation(
        "SL.OVER",
        facility_id="CAVERN_1",
        commodity="natural_gas",
        as_of_date=d1,
        working_inventory=Decimal("1050000"),
        working_capacity=Decimal("1000000"),
        unit="MWh",
    )
    assert "WORKING_INVENTORY_EXCEEDS_CAPACITY" in validate_storage_level(sl_over).error_codes

    # Stock report & registry
    report = create_stock_report(
        "REP.WK.2027_23",
        reporting_agency="STOCK_AGENCY",
        as_of_date=d1,
        published_at=pub,
        observations=(on_w, off_w),
        region="EUROPE",
    )
    assert len(report.observations) == 2

    reg = InventoryObservationRegistry()
    reg.add(on_w)
    reg.add(off_w)
    assert len(reg.list_observations(category=InventoryCategory.ON_WARRANT)) == 1


def test_section_20_2_inventory_reconciliation_reports_variance_never_forces_observed_closing() -> None:
    d0 = date(2027, 6, 1)
    d1 = date(2027, 6, 30)

    opening = create_opening_inventory("INV.O", facility_id="TERM_1", commodity="crude_oil", value=Decimal("100000"), unit="bbl", as_of_date=d0)
    # Exact calculated closing: 100000 + 50000 - 30000 - 200 + 50 = 119850 bbl
    # Observed tank gauge closing: 119800 bbl => unexplained_variance = -50 bbl!
    observed_closing = create_closing_inventory("INV.C", facility_id="TERM_1", commodity="crude_oil", value=Decimal("119800"), unit="bbl", as_of_date=d1)
    loss = create_inventory_loss("LOSS.1", facility_id="TERM_1", commodity="crude_oil", value=Decimal("200"), unit="bbl", as_of_date=d1, loss_kind=InventoryLossKind.EVAPORATION)

    # Inflows include Core Units conversion (2100000 gal = 50000 bbl!)
    rec = reconcile_inventory(
        opening=opening,
        observed_closing=observed_closing,
        inflows=Quantity(Decimal("2100000"), "gal"),
        outflows=Decimal("30000"),
        losses=loss,
        adjustments=Decimal("50"),
        tolerance=Decimal("10"),
    )
    assert abs(rec.calculated_closing - Decimal("119850")) < Decimal("1e-9")
    assert rec.observed_closing == Decimal("119800")
    assert abs(rec.unexplained_variance - Decimal("-50")) < Decimal("1e-9")
    assert rec.is_reconciled is False

    val = validate_inventory_reconciliation(rec)
    assert val.is_valid is False
    assert "INVENTORY_RECONCILIATION_VARIANCE" in val.error_codes

    # Within higher tolerance reconciles cleanly while still preserving exact unexplained_variance
    rec_tol = reconcile_inventory(
        opening=opening,
        observed_closing=observed_closing,
        inflows=Decimal("50000"),
        outflows=Decimal("30000"),
        losses=loss,
        adjustments=Decimal("50"),
        tolerance=Decimal("100"),
    )
    assert rec_tol.is_reconciled is True
    assert rec_tol.unexplained_variance == Decimal("-50")
    assert validate_inventory_reconciliation(rec_tol).is_valid is True

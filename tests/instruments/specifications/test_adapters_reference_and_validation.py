"""Unit tests for specifications adapters (Section 20), reference_data (Section 21), and validation (Section 22)."""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path

import pytest

from commodex.core.conventions.types import EffectivePeriod
from commodex.instruments.specifications.adapters import (
    CompositeSpecificationAdapter,
    CsvSpecificationAdapter,
    CustomSpecificationAdapter,
    JsonSpecificationAdapter,
    MappingSpecificationAdapter,
    MemorySpecificationAdapter,
    ProviderCategory,
    SnapshotSpecificationAdapter,
    SpecificationProvider,
    export_specifications_json,
)
from commodex.instruments.specifications.base import ProductSpecification
from commodex.instruments.specifications.enums import InstrumentType, MarketType
from commodex.instruments.specifications.registry import SpecificationRegistry
from commodex.instruments.specifications.types import SpecificationReference
from commodex.instruments.specifications.validation import (
    SpecificationDependencyError,
    SpecificationValidationContext,
    ValidationCategory,
    validate_specification,
    validate_specifications_bulk,
)

REF_DATA_DIR = (
    Path(__file__).resolve().parents[3]
    / "src"
    / "commodex"
    / "instruments"
    / "specifications"
    / "reference_data"
)


def _valid_base_spec(
    spec_id: str = "SPEC.TEST.1",
    *,
    commodity_id: str = "CRUDE_OIL",
    instrument_type: InstrumentType = InstrumentType.FUTURE,
    quotation: dict[str, object] | None = None,
    quantity: dict[str, object] | None = None,
    settlement: dict[str, object] | None = None,
    delivery: dict[str, object] | None = None,
    quality: dict[str, object] | None = None,
    lifecycle: dict[str, object] | None = None,
    trading: dict[str, object] | None = None,
    underlying: object = None,
    references: tuple[SpecificationReference, ...] = (),
    effective_period: EffectivePeriod = EffectivePeriod(),
    parameters: dict[str, object] | None = None,
) -> ProductSpecification:
    return ProductSpecification(
        specification_id=spec_id,
        version="1.0.0",
        product_id=f"PROD_{spec_id}",
        commodity_id=commodity_id,
        instrument_type=instrument_type,
        name=f"Synthetic {spec_id}",
        market_type=MarketType.EXCHANGE,
        quotation=quotation if quotation is not None else {"currency": "USD", "price_unit": "USD/bbl", "tick_size": "0.01"},
        quantity=quantity if quantity is not None else {"lot_size": "1000", "quantity_unit": "bbl"},
        settlement=settlement if settlement is not None else {"method": "cash", "currency": "USD", "benchmark_id": "BMK.1"},
        delivery=delivery,
        quality=quality,
        lifecycle=lifecycle if lifecycle is not None else {"trading_calendar_id": "CAL.EX"},
        trading=trading,
        underlying=underlying,
        references=references,
        effective_period=effective_period,
        parameters=parameters or {},
    )


def test_reference_data_schemas_manifest_and_synthetic_example() -> None:
    manifest = json.loads((REF_DATA_DIR / "manifests" / "manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["schemas"]) == 19
    for rel in (*manifest["schemas"], *manifest["templates"], *manifest["examples"], *manifest["synthetic"]):
        path = REF_DATA_DIR / rel
        assert path.is_file(), f"Missing reference_data file {rel}"
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert isinstance(parsed, dict)

    # Load Section 21.1 synthetic crude oil future via JsonSpecificationAdapter
    adapter = JsonSpecificationAdapter(
        REF_DATA_DIR / "examples" / "example_crude_future.json",
        category=ProviderCategory.EXCHANGE,
    )
    assert isinstance(adapter, SpecificationProvider)
    spec = adapter.get_product("EXAMPLE.CRUDE.FUTURE")
    assert spec.specification_id == "EXAMPLE.CRUDE.FUTURE.V1"
    assert spec.commodity_id == "CRUDE_OIL"
    assert spec.parameters["source_type"] == "synthetic"
    assert spec.parameters["verification_status"] == "synthetic"

    # Validate against synthetic companion bundle
    bundle = json.loads((REF_DATA_DIR / "synthetic" / "synthetic_crude_bundle.json").read_text(encoding="utf-8"))
    val_ctx = SpecificationValidationContext(
        known_calendars=frozenset(bundle["calendars"]),
        known_conventions=frozenset(bundle["conventions"]),
        known_delivery_points=frozenset(d["delivery_point_id"] for d in bundle["delivery_points"]),
        known_grades=frozenset(g["grade_id"] for g in bundle["grades"]),
        grade_commodities={g["grade_id"]: g["commodity_id"] for g in bundle["grades"]},
    )
    result = validate_specification(spec, context=val_ctx)
    assert result.is_valid is True, result.to_dict()


def test_all_adapters_and_registry_integration(tmp_path: Path) -> None:
    s1 = _valid_base_spec("SPEC.MEM.1")
    s2 = _valid_base_spec("SPEC.MAP.1", commodity_id="NATURAL_GAS", quotation={"currency": "EUR", "price_unit": "EUR/MWh", "tick_size": "0.01"}, quantity={"lot_size": "1000", "quantity_unit": "MWh"}, settlement={"method": "cash", "currency": "EUR", "benchmark_id": "TTF"})

    mem = MemorySpecificationAdapter([s1], provider_id="mem_desk", category=ProviderCategory.PHYSICAL_TRADING_DESK)
    mp = MappingSpecificationAdapter({"SPEC.MAP.1": s2}, provider_id="map_cfg")
    csv_text = (
        "specification_id,product_id,version,name,commodity_id,instrument_type,market_type,quotation,quantity,settlement,lifecycle\n"
        'SPEC.CSV.1,PROD_CSV,1.0.0,CSV Future,COPPER,future,exchange,"{""currency"":""USD"",""price_unit"":""USD/tonne"",""tick_size"":""0.5""}","{""lot_size"":""25"",""quantity_unit"":""tonne""}","{""method"":""cash"",""currency"":""USD"",""benchmark_id"":""CU_CASH""}","{""trading_calendar_id"":""CAL.EX""}"\n'
    )
    csv_ad = CsvSpecificationAdapter.from_csv_string(csv_text, provider_id="vendor_csv")
    custom = CustomSpecificationAdapter(
        "proprietary_api",
        category=ProviderCategory.INTERNAL_TRADING_SYSTEM,
        list_fn=lambda: [_valid_base_spec("SPEC.CUSTOM.1")],
        cache_catalogue=True,
    )

    comp = CompositeSpecificationAdapter([mem, mp, csv_ad, custom], provider_id="all_sources")
    assert len(comp.list_specifications()) == 4
    assert comp.get_product("PROD_CSV").commodity_id == "COPPER"
    assert comp.get_instrument("SPEC.CUSTOM.1").specification_id == "SPEC.CUSTOM.1"
    assert comp.list_products(commodity_id="NATURAL_GAS") == ("PROD_SPEC.MAP.1",)

    # Export JSON + reload + register provider + snapshot adapter
    out_file = export_specifications_json(comp.list_specifications(), tmp_path / "exported.json")
    reloaded = JsonSpecificationAdapter(out_file)
    assert len(reloaded.list_specifications()) == 4

    reg = SpecificationRegistry()
    reg.register_provider(comp)
    assert reg.contains("SPEC.CSV.1")
    snap_ad = SnapshotSpecificationAdapter(reg.create_snapshot(snapshot_id="S1"))
    assert len(snap_ad.list_specifications()) == 4
    assert snap_ad.fingerprint


def test_all_13_invalid_specifications_and_bulk_reporting() -> None:
    # 1. Zero tick size
    r1 = validate_specification(_valid_base_spec("INV.1", quotation={"currency": "USD", "price_unit": "USD/bbl", "tick_size": "0"}))
    assert any(i.code == "SPEC_TICK_NONPOS" for i in r1.errors)

    # 2. Negative contract size
    r2 = validate_specification(_valid_base_spec("INV.2", quantity={"contract_size": "-100", "quantity_unit": "bbl"}))
    assert any(i.code == "SPEC_QTY_NONPOS" for i in r2.errors)

    # 3. USD/bbl quotation with unrelated mass unit (tonne) rejected unless conversion explicitly supplied
    r3 = validate_specification(_valid_base_spec("INV.3", quantity={"lot_size": "100", "quantity_unit": "tonne"}))
    assert any(i.code == "SPEC_DIM_MISMATCH" for i in r3.errors)
    r3_ok = validate_specification(
        _valid_base_spec("INV.3.OK", quantity={"lot_size": "100", "quantity_unit": "tonne"}, parameters={"conversion_factor": "7.33"})
    )
    assert not any(i.code == "SPEC_DIM_MISMATCH" for i in r3_ok.errors)

    # 4. Physical settlement without required delivery mechanism
    r4 = validate_specification(_valid_base_spec("INV.4", settlement={"method": "physical", "currency": "USD"}, delivery=None))
    assert any(i.code == "SPEC_DEL_MISSING_MECH" for i in r4.errors)

    # 5. Cash index settlement without index reference
    r5 = validate_specification(_valid_base_spec("INV.5", settlement={"method": "cash_index", "currency": "USD"}))
    assert any(i.code == "SPEC_SET_MISSING_INDEX" for i in r5.errors)

    # 6. Grade belonging to incompatible commodity
    r6 = validate_specification(
        _valid_base_spec("INV.6", commodity_id="CRUDE_OIL", quality={"grade_id": "COPPER_A"}),
        context=SpecificationValidationContext(grade_commodities={"COPPER_A": "COPPER"}),
    )
    assert any(i.code == "SPEC_GRD_COMMODITY" for i in r6.errors)

    # 7. Overlapping tick-size bands
    r7 = validate_specification(
        _valid_base_spec(
            "INV.7",
            quotation={
                "currency": "USD",
                "price_unit": "USD/bbl",
                "tick_table": {
                    "bands": (
                        {"min_price": "0", "max_price": "50", "tick_size": "0.01"},
                        {"min_price": "40", "max_price": "100", "tick_size": "0.05"},
                    )
                },
            },
        )
    )
    assert any(i.code == "SPEC_TICK_BAND_OVERLAP" for i in r7.errors)

    # 8. Expired product offered as currently tradeable
    r8 = validate_specification(
        _valid_base_spec("INV.8", effective_period=EffectivePeriod(start=date(2025, 1, 1), end=date(2026, 1, 1))),
        context=SpecificationValidationContext(as_of_date=date(2027, 1, 1), require_tradeable=True),
    )
    assert any(i.code == "SPEC_TMP_EXPIRED" for i in r8.errors)

    # 9. Missing underlying futures reference
    empty_reg = SpecificationRegistry()
    s9 = _valid_base_spec("INV.9", instrument_type=InstrumentType.OPTION, underlying=SpecificationReference("MISSING.FUT", "1.0.0"))
    with pytest.raises(SpecificationDependencyError):
        validate_specification(s9, context=SpecificationValidationContext(registry=empty_reg), raise_on_error=True)

    # 10. Contradictory minimum and maximum order quantities
    r10 = validate_specification(_valid_base_spec("INV.10", trading={"min_order_quantity": "100", "max_order_quantity": "50"}))
    assert any(i.code == "SPEC_TRD_MIN_GT_MAX" for i in r10.errors)

    # 11. Incompatible settlement currency without conversion rule
    r11 = validate_specification(_valid_base_spec("INV.11", settlement={"method": "cash", "currency": "EUR", "benchmark_id": "BMK.1"}))
    assert any(i.code == "SPEC_CCY_NO_FX" for i in r11.errors)

    # 12. Missing externally required calendar -> explicit dependency error
    with pytest.raises(SpecificationDependencyError):
        validate_specification(
            _valid_base_spec("INV.12", lifecycle={"trading_calendar_id": "MISSING.CAL"}),
            context=SpecificationValidationContext(known_calendars=frozenset({"CAL.EX"})),
            raise_on_error=True,
        )

    # 13. Circular specification reference (A -> B -> A) + structured bulk reporting
    cyc_a = _valid_base_spec("CYC.A", references=(SpecificationReference("CYC.B", "1.0.0"),))
    cyc_b = _valid_base_spec("CYC.B", references=(SpecificationReference("CYC.A", "1.0.0"),))
    bad_tick = _valid_base_spec("BULK.BAD.1", quotation={"currency": "USD", "price_unit": "USD/bbl", "tick_size": "0"})
    bad_qty = _valid_base_spec("BULK.BAD.2", quantity={"lot_size": "-5", "quantity_unit": "bbl"})
    good = _valid_base_spec("BULK.GOOD")

    bulk = validate_specifications_bulk((good, bad_tick, bad_qty, cyc_a, cyc_b))
    assert bulk.is_valid is False
    assert bulk.total_count == 5
    assert bulk.invalid_count == 2  # both bad_tick and bad_qty reported together!
    assert any(i.code == "SPEC_UND_CYCLE" for i in bulk.catalog_issues)
    assert len(bulk.all_errors) >= 3
    assert len(ValidationCategory) == 19

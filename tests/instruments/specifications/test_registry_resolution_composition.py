"""Comprehensive tests for specifications registry, resolution, composition, overrides, versioning, and serialisation (Section 19)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from decimal import Decimal
import threading

import pytest

import commodex
from commodex.core.conventions.types import ConventionReference, EffectivePeriod
from commodex.instruments.specifications.base import ProductSpecification
from commodex.instruments.specifications.composition import (
    compose_specification,
    validate_composed_specification,
)
from commodex.instruments.specifications.currency import CurrencySpecification
from commodex.instruments.specifications.enums import (
    CommoditySector,
    InstrumentType,
    MarketType,
    SettlementType,
)
from commodex.instruments.specifications.overrides import (
    EffectiveSpecificationOverride,
    OverrideOperation,
    OverridePolicyViolationError,
    OverrideTargetCategory,
    apply_specification_override,
    apply_specification_overrides,
    temporary_specification_override,
)
from commodex.instruments.specifications.pricing import (
    FloatingPriceSpecification,
    PricingMethod,
    PricingPeriodAnchor,
    PricingPeriodSpecification,
    PricingSpecification,
)
from commodex.instruments.specifications.registry import SpecificationRegistry
from commodex.instruments.specifications.resolution import (
    MandatoryConstraint,
    MandatoryConstraintViolationError,
    SpecificationCandidate,
    SpecificationConflictError,
    SpecificationResolutionLevel,
    resolve_specification,
)
from commodex.instruments.specifications.serialisation import (
    deserialise_specification,
    export_specifications,
    fingerprint,
    from_bytes,
    from_json,
    import_specifications,
    register_migration,
    serialise_specification,
    to_bytes,
    to_json,
)
from commodex.instruments.specifications.types import (
    SpecificationContext,
    SpecificationReference,
)
from commodex.instruments.specifications.versioning import (
    SpecificationVersionStore,
    UnknownPublicationPolicy,
)


def _gas_future(
    spec_id: str = "SPEC.GAS.FUT",
    version: str = "1.0.0",
    *,
    product_id: str = "GAS_FUT",
    lot_size: int = 1000,
    start: date | None = None,
    end: date | None = None,
    published_at: datetime | None = None,
    venue_id: str = "ICE_ENDEX",
    extra_params: dict[str, object] | None = None,
) -> ProductSpecification:
    return compose_specification(
        commodity_profile="natural_gas",
        instrument_profile="future",
        specification_id=spec_id,
        version=version,
        product_id=product_id,
        commodity_id="NATURAL_GAS",
        name="Custom Natural Gas Future",
        market_type=MarketType.EXCHANGE,
        settlement_type=SettlementType.CASH,
        venue_id=venue_id,
        quotation={"currency": "EUR", "unit": "MWh", "tick_size": Decimal("0.005")},
        quantity={"lot_size": lot_size, "unit": "MWh"},
        lifecycle={"listing_cycle": "monthly", "expiry": "second_last_business_day"},
        pricing=PricingSpecification(
            pricing_method=PricingMethod.FLOATING_PRICE,
            currency="EUR",
            quotation_unit="MWh",
            floating=FloatingPriceSpecification(
                benchmark_id="CUSTOM.TTF.INDEX",
                fixing_period=PricingPeriodSpecification(
                    anchor=PricingPeriodAnchor.CONTRACT_MONTH,
                    calendar_id="GAS_NL",
                ),
            ),
        ),
        currency=CurrencySpecification.same_currency("EUR", payment_calendar_id="TARGET2"),
        settlement={"settlement_type": "cash"},
        conventions={"day_count": ConventionReference("FLOW_DAYS", "1.0.0")},
        parameters=extra_params or {},
        effective_period=EffectivePeriod(start=start, end=end),
        published_at=published_at,
    )


def test_registry_full_api_providers_aliases_snapshots_and_thread_safety() -> None:
    reg = SpecificationRegistry()
    v1 = _gas_future("SPEC.TTF.FUT", "1.0.0", start=date(2027, 1, 1), end=date(2027, 7, 1))
    v2 = _gas_future("SPEC.TTF.FUT", "2.0.0", lot_size=500, start=date(2027, 7, 1))
    crude = ProductSpecification(
        specification_id="SPEC.BRENT.PHYS",
        version="1.0.0",
        product_id="BRENT_CARGO",
        commodity_id="CRUDE_OIL",
        instrument_type=InstrumentType.FORWARD,
        name="Custom Brent Cargo",
        market_type=MarketType.PHYSICAL,
        commodity_sector=CommoditySector.ENERGY,
        venue_id="OTC_NORTH_SEA",
        quotation={"currency": "USD", "unit": "bbl"},
        quantity={"lot_size": 600000, "unit": "bbl"},
        lifecycle={"expiry": "monthly"},
        settlement={"settlement_type": "physical"},
        delivery={"location_id": "SULLOM_VOE"},
        quality={"grade_id": "BRENT_BLEND"},
    )

    # Atomic register_many: duplicate rejects entire batch without partial writes
    with pytest.raises(ValueError, match="Duplicate"):
        reg.register_many((v1, v1))
    assert not reg.contains("SPEC.TTF.FUT")

    reg.register_many((v1, v2, crude))
    assert reg.contains("SPEC.TTF.FUT")
    assert reg.get_effective_version("SPEC.TTF.FUT", date(2027, 3, 1)).version == "1.0.0"
    assert reg.get_effective_version("SPEC.TTF.FUT", date(2027, 9, 1)).version == "2.0.0"
    assert reg.get_product("BRENT_CARGO").specification_id == "SPEC.BRENT.PHYS"
    assert reg.get_instrument("SPEC.BRENT.PHYS").product_id == "BRENT_CARGO"
    assert reg.get_specification("SPEC.TTF.FUT", version="2.0.0").quantity["lot_size"] == 500
    assert reg.get(SpecificationReference("SPEC.TTF.FUT", "1.0.0")).version == "1.0.0"

    assert len(reg.list_products(sector=CommoditySector.ENERGY)) == 3
    assert len(reg.list_instruments(instrument_type=InstrumentType.FUTURE)) == 2
    assert set(str(c) for c in reg.list_commodities()) == {"CRUDE_OIL", "NATURAL_GAS"}
    assert set(str(v) for v in reg.list_venues()) == {"ICE_ENDEX", "OTC_NORTH_SEA"}
    assert reg.list_grades(commodity_id="CRUDE_OIL") == ("BRENT_BLEND",)
    assert reg.list_locations(commodity_id="CRUDE_OIL") == ("SULLOM_VOE",)

    # Aliases + atomic cycle detection
    reg.register_alias("LEGACY.TTF", "SPEC.TTF.FUT")
    assert reg.resolve_alias("LEGACY.TTF") == "SPEC.TTF.FUT"
    assert reg.get_effective_version("LEGACY.TTF", date(2027, 3, 1)).version == "1.0.0"
    with pytest.raises(ValueError, match="Circular"):
        reg.register_alias("SPEC.TTF.FUT", "LEGACY.TTF")

    # External provider socket
    ext_spec = _gas_future("EXT.PROVIDER.GAS", "1.0.0", product_id="EXT_GAS")

    class _Provider:
        provider_id = "vendor_x"

        def list_specifications(self):
            return (ext_spec,)

    pid = reg.register_provider(_Provider())
    assert pid == "vendor_x"
    assert reg.contains("EXT.PROVIDER.GAS")
    assert reg.get_product("EXT_GAS").specification_id == "EXT.PROVIDER.GAS"
    reg.unregister_provider("vendor_x")
    assert not reg.contains("EXT.PROVIDER.GAS")

    # Snapshot + mutate + restore
    snap = reg.create_snapshot(snapshot_id="SNAP-A")
    reg.unregister(SpecificationReference("SPEC.TTF.FUT", "2.0.0"))
    assert not reg.contains(SpecificationReference("SPEC.TTF.FUT", "2.0.0"))
    reg.restore_snapshot(snap)
    assert reg.contains(SpecificationReference("SPEC.TTF.FUT", "2.0.0"))
    assert reg.create_snapshot(snapshot_id="SNAP-B").fingerprint == snap.fingerprint

    # Thread-safe concurrent registrations
    def _add(i: int) -> None:
        reg.register(_gas_future(f"THREAD.SPEC.{i}", "1.0.0", product_id=f"P_{i}"))

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(_add, range(12)))
    assert all(reg.contains(f"THREAD.SPEC.{i}") for i in range(12))


def test_resolution_precedence_conflict_rejection_and_mandatory_constraints() -> None:
    prod = _gas_future("SPEC.PROD", "1.0.0")
    inst = _gas_future("SPEC.INST", "1.0.0", lot_size=250, extra_params={"instrument_id": "TTF_M27"})
    default_spec = _gas_future("SPEC.DEFAULT", "1.0.0", extra_params={"is_generic_default": True})

    # Instrument level beats Product level
    res = resolve_specification(
        (
            SpecificationCandidate(prod, SpecificationResolutionLevel.PRODUCT, source_id="prod_cat"),
            SpecificationCandidate(inst, SpecificationResolutionLevel.INSTRUMENT, source_id="inst_cat"),
            SpecificationCandidate(default_spec, SpecificationResolutionLevel.GENERIC_DEFAULT),
        ),
        SpecificationContext(commodity_id="NATURAL_GAS", instrument_id="TTF_M27"),
    )
    assert res.matched_level is SpecificationResolutionLevel.INSTRUMENT
    assert res.specification.specification_id == "SPEC.INST"

    # Generic default rejected unless explicitly permitted
    with pytest.raises(LookupError):
        resolve_specification(
            (SpecificationCandidate(default_spec, SpecificationResolutionLevel.GENERIC_DEFAULT),),
            SpecificationContext(commodity_id="NATURAL_GAS"),
            allow_generic_defaults=False,
        )
    res_def = resolve_specification(
        (SpecificationCandidate(default_spec, SpecificationResolutionLevel.GENERIC_DEFAULT),),
        SpecificationContext(commodity_id="NATURAL_GAS"),
        allow_generic_defaults=True,
    )
    assert res_def.matched_level is SpecificationResolutionLevel.GENERIC_DEFAULT
    assert len(res_def.warnings) == 1

    # Equal-precedence conflict explicitly rejected (never hidden!)
    alt_prod = _gas_future("SPEC.PROD.ALT", "1.0.0", lot_size=2000)
    with pytest.raises(SpecificationConflictError) as exc_info:
        resolve_specification(
            (
                SpecificationCandidate(prod, SpecificationResolutionLevel.PRODUCT, source_id="a"),
                SpecificationCandidate(alt_prod, SpecificationResolutionLevel.PRODUCT, source_id="b"),
            ),
            SpecificationContext(commodity_id="NATURAL_GAS"),
        )
    assert len(exc_info.value.candidates) == 2

    # Mandatory venue constraint cannot be bypassed by contract override
    ovr = EffectiveSpecificationOverride(
        override_id="OVR-LOT",
        target_specification_id="SPEC.PROD",
        category=OverrideTargetCategory.CONTRACT_SIZE,
        field_path=("quantity", "lot_size"),
        value=500,
    )
    with pytest.raises(MandatoryConstraintViolationError):
        resolve_specification(
            (SpecificationCandidate(prod, SpecificationResolutionLevel.PRODUCT),),
            SpecificationContext(commodity_id="NATURAL_GAS"),
            overrides=(ovr,),
            mandatory_constraints=(
                MandatoryConstraint(
                    constraint_id="VENUE.LOT_SIZE",
                    field_path=("quantity", "lot_size"),
                    expected_value=1000,
                ),
            ),
        )


def test_composition_cross_component_validation() -> None:
    # 1. Quotation denominator incompatible with contractual quantity (bbl volume vs tonne mass)
    with pytest.raises(ValueError, match="Incompatible quotation denominator vs quantity dimensions"):
        compose_specification(
            commodity_profile="crude_oil",
            instrument_profile="future",
            specification_id="BAD.DIM",
            version="1.0.0",
            product_id="BAD_CRUDE",
            commodity_id="CRUDE_OIL",
            name="Bad Dimensional Future",
            market_type=MarketType.EXCHANGE,
            settlement_type=SettlementType.CASH,
            venue_id="EX",
            quotation={"currency": "USD", "unit": "bbl", "tick_size": Decimal("0.01")},
            quantity={"lot_size": 100, "unit": "tonne"},
            lifecycle={"listing_cycle": "monthly", "expiry": "monthly"},
            pricing={"benchmark_id": "BRENT"},
            settlement={"settlement_type": "cash"},
        )

    # 2. Cash-settled specification with physical delivery mechanism rejected
    with pytest.raises(ValueError, match="Cash-settled specification cannot declare a physical delivery mechanism"):
        compose_specification(
            commodity_profile="crude_oil",
            instrument_profile="swap",
            specification_id="BAD.CASH.DEL",
            version="1.0.0",
            product_id="BAD_SWAP",
            commodity_id="CRUDE_OIL",
            name="Bad Cash Swap With Delivery",
            market_type=MarketType.OTC,
            settlement_type=SettlementType.CASH,
            quotation={"currency": "USD", "unit": "bbl"},
            quantity={"lot_size": 1000, "unit": "bbl"},
            lifecycle={"expiry": "monthly"},
            pricing={"benchmark_id": "BRENT", "pricing_period": "monthly"},
            settlement={"settlement_type": "cash", "payment_frequency": "monthly"},
            delivery={"delivery_mechanism": "vessel_loading"},
        )

    # 3 & 4. Unsupported delivery location commodity & spot-only cycle on future rejected
    bad_loc = ProductSpecification(
        specification_id="BAD.LOC",
        version="1.0.0",
        product_id="P1",
        commodity_id="CRUDE_OIL",
        instrument_type=InstrumentType.FUTURE,
        name="Bad Location",
        market_type=MarketType.EXCHANGE,
        quotation={"currency": "USD", "unit": "bbl"},
        quantity={"lot_size": 1000, "unit": "bbl"},
        lifecycle={"listing_cycle": "monthly"},
        settlement={"settlement_type": "physical"},
        delivery={"location_id": "GAS_HUB", "supported_commodities": ("NATURAL_GAS",)},
    )
    with pytest.raises(ValueError, match="does not support commodity"):
        validate_composed_specification(bad_loc)

    bad_cycle = ProductSpecification(
        specification_id="BAD.CYC",
        version="1.0.0",
        product_id="P2",
        commodity_id="CRUDE_OIL",
        instrument_type=InstrumentType.FUTURE,
        name="Bad Cycle",
        market_type=MarketType.EXCHANGE,
        quotation={"currency": "USD", "unit": "bbl"},
        quantity={"lot_size": 1000, "unit": "bbl"},
        lifecycle={"listing_cycle": "spot_only"},
        settlement={"settlement_type": "cash"},
    )
    with pytest.raises(ValueError, match="Spot-only contract cycle is incompatible"):
        validate_composed_specification(bad_cycle)

    # 7. Option underlying reference must be resolvable in registry when registry is supplied
    reg = SpecificationRegistry()
    opt = ProductSpecification(
        specification_id="OPT.1",
        version="1.0.0",
        product_id="GAS_OPT",
        commodity_id="NATURAL_GAS",
        instrument_type=InstrumentType.OPTION,
        name="Gas Option",
        market_type=MarketType.EXCHANGE,
        quotation={"currency": "EUR", "unit": "MWh"},
        quantity={"lot_size": 1000, "unit": "MWh"},
        lifecycle={"expiry": "monthly"},
        settlement={"settlement_type": "cash"},
        underlying=SpecificationReference("SPEC.MISSING.FUT", "1.0.0"),
    )
    with pytest.raises(ValueError, match="not resolvable in registry"):
        validate_composed_specification(opt, registry=reg)
    reg.register(_gas_future("SPEC.MISSING.FUT", "1.0.0"))
    validate_composed_specification(opt, registry=reg)


def test_overrides_versioning_and_serialisation() -> None:
    base_spec = _gas_future("SPEC.OV.1", "1.0.0", lot_size=1000)

    # Effective-dated contract-size amendment does NOT overwrite historical contracts
    size_change = EffectiveSpecificationOverride(
        override_id="OVR-CONTRACT-SIZE-2027H2",
        target_specification_id="SPEC.OV.1",
        category=OverrideTargetCategory.CONTRACT_SIZE,
        operation=OverrideOperation.REPLACE,
        field_path=("quantity", "lot_size"),
        value=500,
        effective_from=date(2027, 7, 1),
        reason="Mini-contract size transition",
    )
    before = apply_specification_override(base_spec, size_change, effective_date=date(2027, 3, 15))
    after = apply_specification_override(base_spec, size_change, effective_date=date(2027, 8, 1))
    assert before.effective_specification.quantity["lot_size"] == 1000
    assert after.effective_specification.quantity["lot_size"] == 500
    assert base_spec.quantity["lot_size"] == 1000  # original untouched

    # Protected field override rejected
    bad_ovr = EffectiveSpecificationOverride(
        override_id="OVR-ID",
        target_specification_id="SPEC.OV.1",
        field_path=("product_id",),
        value="HIJACKED",
    )
    with pytest.raises(OverridePolicyViolationError):
        apply_specification_override(base_spec, bad_ovr)

    # Concurrent temporary specification override isolation
    barrier = threading.Barrier(2)

    def _thread_ovr(val: int) -> int:
        o = EffectiveSpecificationOverride(
            override_id=f"TMP-{val}",
            target_specification_id="SPEC.OV.1",
            field_path=("quantity", "lot_size"),
            value=val,
        )
        with temporary_specification_override(o) as active:
            barrier.wait(timeout=5.0)
            res = apply_specification_overrides(base_spec, active)
            return int(res.effective_specification.quantity["lot_size"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_thread_ovr, 250)
        f2 = pool.submit(_thread_ovr, 750)
        assert (f1.result(), f2.result()) == (250, 750)

    # Versioning (Section 19.5): independent versions + bitemporal no-lookahead lookup
    vstore = SpecificationVersionStore()
    s1 = _gas_future("SPEC.HIST.1", "1.0.0", lot_size=1000, start=date(2027, 1, 1))
    s2 = _gas_future("SPEC.HIST.1", "2.0.0", lot_size=500, start=date(2027, 4, 1))
    e1 = vstore.register_version(
        s1,
        instrument_specification_version="1.0.0",
        commodity_profile_version="1.0.0",
        units_registry_version="1.0.0",
        provider_id="exchange_feed",
        provider_data_version="2027-01-10",
        published_at=datetime(2027, 1, 10, tzinfo=UTC),
        recorded_at=datetime(2027, 1, 10, tzinfo=UTC),
    )
    assert e1.record.package_version == commodex.__version__
    assert "FLOW_DAYS" in e1.record.convention_references
    assert "GAS_NL" in e1.record.calendar_references
    assert "TARGET2" in e1.record.calendar_references

    vstore.register_version(
        s2,
        supersedes="1.0.0",
        published_at=datetime(2027, 3, 15, tzinfo=UTC),
        recorded_at=datetime(2027, 3, 15, tzinfo=UTC),
    )
    assert vstore.get_version_as_of("SPEC.HIST.1", date(2027, 4, 15), datetime(2027, 2, 1, tzinfo=UTC)).record.product_specification_version == "1.0.0"
    assert vstore.get_version_as_of("SPEC.HIST.1", date(2027, 4, 15), datetime(2027, 3, 20, tzinfo=UTC)).record.product_specification_version == "2.0.0"

    # Serialisation (Section 19.6): JSON, bytes, exact Decimal, fingerprint, migration, atomic import
    rt_json = from_json(to_json(base_spec))
    rt_bytes = from_bytes(to_bytes(base_spec))
    assert rt_json == base_spec
    assert rt_bytes == base_spec
    assert rt_json.quotation["tick_size"] == Decimal("0.005")
    assert fingerprint(rt_json) == fingerprint(base_spec)

    # Tampered fingerprint rejected
    env = serialise_specification(base_spec)
    env["fingerprint"] = "0" * 64
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        deserialise_specification(env)

    # Schema migration + atomic bulk export/import
    register_migration("0.9.0", "1.0.0", lambda p: {**p, "schema_version": "1.0.0"})
    legacy_env = serialise_specification(base_spec)
    legacy_env["schema_version"] = "0.9.0"
    assert deserialise_specification(legacy_env) == base_spec

    bundle = export_specifications((s1, s2))
    target_reg = SpecificationRegistry()
    imported = import_specifications(bundle, registry=target_reg)
    assert len(imported) == 2
    assert target_reg.contains(SpecificationReference("SPEC.HIST.1", "1.0.0"))
    assert target_reg.contains(SpecificationReference("SPEC.HIST.1", "2.0.0"))

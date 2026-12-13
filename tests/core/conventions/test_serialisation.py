"""Comprehensive tests for commodex.core.conventions.serialisation (Sections 1.1-1.5)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction
import json
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest

from commodex.core.calendar.enums import CalendarType
from commodex.core.calendar.registry import CalendarRegistry
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarProvenance,
    WeekMask,
)
from commodex.core.conventions import (
    ConventionFamily,
    ConventionMetadata,
    ConventionReference,
    ConventionRegistry,
    ConventionSource,
    ConventionSpec,
    EffectivePeriod,
    OverridePolicy,
    SourceType,
    serialisation,
)
from commodex.core.conventions.day_count.registry import DEFAULT_REGISTRY as DAY_COUNT_REG
from commodex.core.conventions.market_profiles.energy import natural_gas_profile
from commodex.core.conventions.payment import (
    PaymentConvention,
    PaymentTermType,
    default_payment_terms,
)
from commodex.core.conventions.serialisation import (
    CalendarReference,
    CircularReferenceError,
    DuplicateConventionError,
    FormulaReference,
    FormulaRegistry,
    OMITTED,
    OptionalDependencyError,
    PayloadLimitError,
    SCHEMA_VERSION,
    SchemaVersionError,
    SerialisationError,
    SerialisationLimits,
    UnknownFieldError,
    UnknownFieldPolicy,
    UnsupportedCallableSerialisationError,
    UnsupportedConventionTypeError,
    canonicalise,
    content_hash,
    conventions_equal,
    deserialise_convention,
    deserialise_profile,
    deserialise_registry,
    export_conventions,
    fingerprint,
    from_bytes,
    from_csv,
    from_dict,
    from_json,
    from_json_lines,
    from_yaml,
    import_conventions,
    migrate_payload,
    register_codec,
    register_migration,
    serialise_convention,
    serialise_profile,
    serialise_registry,
    to_bytes,
    to_csv,
    to_dict,
    to_json,
    to_json_lines,
    to_yaml,
    unregister_codec,
    validate_payload,
    validate_schema_version,
)
from commodex.core.units import Q_, parse_unit


def test_lossless_round_trip_of_all_sixteen_supported_data_types():
    ny = ZoneInfo("America/New_York")
    # Ambiguous DST fall-back instant (2026-11-01 01:30 EDT vs EST): fold=0 vs fold=1
    dt_fold0 = datetime(2026, 11, 1, 1, 30, tzinfo=ny, fold=0)
    dt_fold1 = datetime(2026, 11, 1, 1, 30, tzinfo=ny, fold=1)
    assert dt_fold0.utcoffset() != dt_fold1.utcoffset()

    cal_def = CalendarDefinition(
        calendar_id="BUSINESS.TEST_SER",
        name="Test Serialisation Calendar",
        calendar_type=CalendarType.BANKING,
        timezone="UTC",
        weekmask=WeekMask.MON_FRI,
        holiday_rules=(),
        session_templates=(),
        overrides=(),
        valid_from=date(2020, 1, 1),
        valid_to=date(2030, 12, 31),
        version="2",
        provenance=CalendarProvenance(source="unit-test"),
    )

    sample = {
        "decimal_exact": Decimal("12.5000"),
        "date_val": date(2026, 6, 15),
        "time_val": time(14, 30, 0),
        "dt_fold0": dt_fold0,
        "dt_fold1": dt_fold1,
        "delta": timedelta(days=3, seconds=45, microseconds=123456),
        "zone": ny,
        "enum_val": ConventionFamily.SETTLEMENT,
        "fraction_val": Fraction(7, 360),
        "uuid_val": UUID("12345678-1234-5678-1234-567812345678"),
        "tuple_val": (Decimal("1.0"), "two", 3),
        "frozenset_val": frozenset({"beta", "alpha", "gamma"}),
        "unit_val": parse_unit("USD/bbl"),
        "quantity_val": Q_(Decimal("75.25"), "USD/bbl"),
        "calendar_ref": cal_def,
        "conv_ref": ConventionReference("CUSTOM.GAS.SETTLE", "2.0"),
        "day_count": DAY_COUNT_REG.get("ACT/360"),
        "formula": FormulaReference(
            formula_id="DESK.FORMULA.LINEAR_INDEX",
            parameters={"slope": Decimal("1.05"), "offset": Decimal("0.25")},
            expression="1.05 * P + 0.25",
            version="1",
        ),
        "explicit_null": None,
        "omitted_sentinel": OMITTED,
    }

    encoded = to_dict(sample)
    assert "explicit_null" in encoded and encoded["explicit_null"] is None
    assert "omitted_sentinel" not in encoded
    # Verify Units quantity_to_dict canonical format ("m", "u") is reused
    assert encoded["quantity_val"]["m"] == "75.25"
    assert "u" in encoded["quantity_val"]
    # Verify Calendar datetime fold-preserving format is reused
    assert encoded["dt_fold0"]["fold"] == 0
    assert encoded["dt_fold1"]["fold"] == 1
    assert encoded["dt_fold0"]["zone"] == "America/New_York"

    # Full JSON and compressed bytes round-trip
    restored = from_bytes(to_bytes(from_json(to_json(sample)), compress=True))
    assert restored["decimal_exact"] == Decimal("12.5000")
    assert restored["decimal_exact"].as_tuple().exponent == -4
    assert restored["date_val"] == date(2026, 6, 15)
    assert restored["time_val"] == time(14, 30, 0)
    assert restored["dt_fold0"] == dt_fold0 and restored["dt_fold0"].fold == 0
    assert restored["dt_fold1"] == dt_fold1 and restored["dt_fold1"].fold == 1
    assert restored["dt_fold0"].utcoffset() != restored["dt_fold1"].utcoffset()
    assert restored["delta"] == timedelta(days=3, seconds=45, microseconds=123456)
    assert restored["zone"] == ny
    assert restored["enum_val"] is ConventionFamily.SETTLEMENT
    assert restored["fraction_val"] == Fraction(7, 360)
    assert restored["uuid_val"] == UUID("12345678-1234-5678-1234-567812345678")
    assert restored["tuple_val"] == (Decimal("1.0"), "two", 3)
    assert restored["frozenset_val"] == frozenset({"alpha", "beta", "gamma"})
    assert restored["unit_val"] == parse_unit("USD/bbl")
    assert restored["quantity_val"] == Q_(Decimal("75.25"), "USD/bbl")
    assert restored["calendar_ref"] == CalendarReference("BUSINESS.TEST_SER", "2")
    assert restored["conv_ref"] == ConventionReference("CUSTOM.GAS.SETTLE", "2.0")
    assert restored["day_count"].convention_id == "ACT/360"
    assert restored["formula"].formula_id == "DESK.FORMULA.LINEAR_INDEX"
    assert restored["explicit_null"] is None
    assert "omitted_sentinel" not in restored

    # Optional resolution of CalendarReference via CalendarRegistry
    cal_reg = CalendarRegistry()
    cal_reg.register_calendar(cal_def)
    resolved_with_cal = from_dict(encoded, calendar_registry=cal_reg)
    assert resolved_with_cal["calendar_ref"].calendar_id == "BUSINESS.TEST_SER"

    # FormulaRegistry verification
    freg = FormulaRegistry()
    freg.register("DESK.FORMULA.LINEAR_INDEX", lambda p: Decimal("1.05") * p + Decimal("0.25"))
    assert from_dict(encoded, formula_registry=freg)["formula"].formula_id == "DESK.FORMULA.LINEAR_INDEX"
    with pytest.raises(SerialisationError, match="not registered"):
        from_dict(encoded, formula_registry=FormulaRegistry())

    # Reject arbitrary executable Python functions and pickle bytes
    with pytest.raises(UnsupportedCallableSerialisationError):
        to_dict({"fn": lambda x: x + 1})
    with pytest.raises(SerialisationError, match="pickle"):
        from_bytes(b"\x80\x04\x95\x05\x00\x00\x00\x00\x00\x00\x00K\x01.")


def test_section_1_4_envelope_schema_migration_and_unknown_field_policies():
    # Exact Section 1.4 portable envelope
    spec = ConventionSpec(
        convention_id="CUSTOM.DAY_COUNT.ACT360",
        family=ConventionFamily.DAY_COUNT,
        version="1.0.0",
        parameters={"denominator": 360},
        effective_period=EffectivePeriod(start=date(2027, 1, 1), end=None),
        metadata=ConventionMetadata(
            description="Custom ACT/360 day count",
            sources=(ConventionSource(provider="custom", source_id="SRC-1"),),
        ),
    )
    env = serialise_convention(
        spec,
        discriminator="actual_fixed",
        source_type=SourceType.USER_DEFINED,
        provider_id="custom",
    )
    assert env["schema_version"] == "1.0.0"
    assert env["convention_id"] == "CUSTOM.DAY_COUNT.ACT360"
    assert env["convention_family"] == "day_count"
    assert env["convention_version"] == "1.0.0"
    assert env["type"] == "actual_fixed"
    assert env["effective_from"] == "2027-01-01"
    assert env["effective_to"] is None
    assert env["parameters"] == {"denominator": 360}
    assert env["references"] == []
    assert env["metadata"]["source_type"] == "user_defined"
    assert env["metadata"]["provider_id"] == "custom"

    assert validate_payload(env) == ()
    restored = deserialise_convention(env)
    assert restored == spec

    # Deterministic canonicalisation, content_hash, and fingerprint
    assert canonicalise(spec) == canonicalise(restored)
    assert conventions_equal(spec, restored) is True
    assert len(content_hash(spec)) == 64
    assert fingerprint(spec) == f"sha256:{content_hash(spec)}"

    # Schema version validation & migration (0.9.0 -> 1.0.0)
    assert validate_schema_version("1.0.0") == (1, 0, 0)
    with pytest.raises(SchemaVersionError):
        validate_schema_version("9.9.9")

    legacy_09 = {
        "schema_version": "0.9.0",
        "convention_id": "LEGACY.DAYCOUNT",
        "family": "day_count",
        "version": "1",
        "parameters": {"denominator": 365},
    }
    migrated = migrate_payload(legacy_09)
    assert migrated["schema_version"] == SCHEMA_VERSION
    assert deserialise_convention(legacy_09).convention_id == "LEGACY.DAYCOUNT"

    # Custom migration registration
    register_migration(
        "0.8.0",
        "0.9.0",
        lambda p: {**p, "schema_version": "0.9.0", "parameters": {"denominator": 360}},
        overwrite=True,
    )
    migrated_chain = migrate_payload(
        {"schema_version": "0.8.0", "convention_id": "CHAIN.DC", "family": "day_count", "version": "1"}
    )
    assert migrated_chain["schema_version"] == "1.0.0"

    # Unknown-field policies: REJECT, IGNORE, PRESERVE
    env_extra = {**env, "vendor_flag": "X"}
    with pytest.raises(UnknownFieldError):
        deserialise_convention(env_extra, unknown_fields=UnknownFieldPolicy.REJECT)
    ignored = deserialise_convention(env_extra, unknown_fields=UnknownFieldPolicy.IGNORE)
    assert "__unknown_fields__" not in ignored.parameters
    preserved = deserialise_convention(env_extra, unknown_fields=UnknownFieldPolicy.PRESERVE)
    assert preserved.parameters["__unknown_fields__"] == {"vendor_flag": "X"}


def test_registry_profile_bulk_export_import_csv_jsonl_and_atomicity(tmp_path: Path):
    reg = ConventionRegistry(override_policy=OverridePolicy.REQUIRE_CONFIRMATION)
    s1 = ConventionSpec(
        convention_id="BULK.DC.1",
        family=ConventionFamily.DAY_COUNT,
        version="1",
        parameters={"basis": "ACT/360", "flag": True, "scale": Decimal("1.25")},
        effective_period=EffectivePeriod(start=date(2026, 1, 1), end=None),
        published_at=datetime(2026, 1, 1, 0, 0, tzinfo=UTC),
    )
    s2 = ConventionSpec(
        convention_id="BULK.PAY.1",
        family=ConventionFamily.PAYMENT,
        version="1",
        parameters={"lag_days": 30, "currency": "USD"},
    )
    reg.register(s1)
    reg.register(s2)
    reg.register_alias("DC_ALIAS", "BULK.DC.1")

    # Registry round-trip & hash integrity
    reg_payload = serialise_registry(reg)
    reg2 = deserialise_registry(reg_payload)
    assert reg2.snapshot().override_policy is OverridePolicy.REQUIRE_CONFIRMATION
    assert reg2.get("DC_ALIAS") == s1
    assert reg2.get("BULK.PAY.1") == s2

    tampered_reg = dict(reg_payload, aliases={"DC_ALIAS": "TAMPERED"})
    with pytest.raises(SerialisationError, match="content_hash mismatch"):
        deserialise_registry(tampered_reg)

    # Rich MarketConventionProfile round-trip (nested PaymentConvention, Delivery, Quality, etc.)
    gas_prof = natural_gas_profile(profile_id="CUSTOM.GAS.ROUNDTRIP")
    prof_payload = serialise_profile(gas_prof)
    gas_prof2 = deserialise_profile(prof_payload)
    assert gas_prof2 == gas_prof

    # Polymorphic typed convention envelope round-trip
    pay_conv = PaymentConvention(
        convention_id="PAY.TYPED.1",
        version="1",
        payment_terms=default_payment_terms(PaymentTermType.END_OF_MONTH),
    )
    pay_env = serialise_convention(pay_conv)
    assert deserialise_convention(pay_env) == pay_conv

    # JSON Lines bulk round-trip
    jl = to_json_lines([s1, s2])
    assert from_json_lines(jl) == (s1, s2)

    # Flat CSV round-trip & rejection of nested structures
    csv_text = to_csv([s1, s2])
    assert from_csv(csv_text) == (s1, s2)
    nested_spec = ConventionSpec(
        convention_id="NESTED.1",
        family=ConventionFamily.PRICING,
        version="1",
        parameters={"nested": {"a": 1}},
    )
    with pytest.raises(SerialisationError, match="flat scalar"):
        to_csv([nested_spec])

    # Export & atomic bulk import
    export_path = export_conventions(reg, tmp_path / "bundle.jsonl", fmt="jsonl")
    target_reg = ConventionRegistry()
    imported = import_conventions(export_path, registry=target_reg)
    assert len(imported) == 2
    assert target_reg.contains("BULK.DC.1") and target_reg.contains("BULK.PAY.1")

    # Atomic rollback: second item conflicts with duplicate -> first item must NOT be inserted
    atomic_reg = ConventionRegistry()
    s_new = ConventionSpec(
        convention_id="ATOMIC.NEW",
        family=ConventionFamily.DAY_COUNT,
        version="1",
        parameters={"denominator": 360},
    )
    with pytest.raises(DuplicateConventionError):
        import_conventions([s_new, s_new], registry=atomic_reg, atomic=True)
    assert not atomic_reg.contains("ATOMIC.NEW")


def test_limits_circular_refs_nonfinite_codecs_and_optional_yaml():
    # Circular reference detection
    cyclic: dict[str, object] = {}
    cyclic["self"] = cyclic
    with pytest.raises(CircularReferenceError):
        to_dict(cyclic)

    # Non-finite numerical rejection
    with pytest.raises(SerialisationError, match="Non-finite"):
        to_dict({"x": float("nan")})
    with pytest.raises(SerialisationError, match="Non-finite"):
        to_dict({"x": Decimal("Infinity")})
    with pytest.raises(SerialisationError, match="Non-finite"):
        from_json('{"x": NaN}')

    # Nesting-depth & byte-size limits
    deep: Any = "leaf"
    for _ in range(10):
        deep = [deep]
    with pytest.raises(PayloadLimitError):
        to_dict(deep, limits=SerialisationLimits(max_depth=5))
    with pytest.raises(PayloadLimitError):
        to_json({"data": "x" * 200}, limits=SerialisationLimits(max_bytes=50))

    # Custom allowlisted codec registration & unregistration
    @dataclass(frozen=True)
    class ProprietaryCurveTag:
        desk: str
        curve_code: str

    with pytest.raises(UnsupportedConventionTypeError):
        to_dict(ProprietaryCurveTag("GAS", "TTF"))

    register_codec(
        "desk.curve_tag",
        type_cls=ProprietaryCurveTag,
        encoder=lambda obj: {"desk": obj.desk, "curve_code": obj.curve_code},
        decoder=lambda d: ProprietaryCurveTag(str(d["desk"]), str(d["curve_code"])),
    )
    try:
        rt = from_json(to_json(ProprietaryCurveTag("GAS", "TTF")))
        assert rt == ProprietaryCurveTag("GAS", "TTF")
    finally:
        unregister_codec("desk.curve_tag")

    # Optional YAML dependency check (clean OptionalDependencyError if PyYAML absent)
    try:
        import yaml  # noqa: F401
    except ImportError:
        with pytest.raises(OptionalDependencyError):
            to_yaml({"a": 1})
        with pytest.raises(OptionalDependencyError):
            from_yaml("a: 1")

    # Public API check
    for symbol in serialisation.__all__:
        assert hasattr(serialisation, symbol)

from datetime import UTC, date, datetime
import json
from pathlib import Path

import pytest

from commodex.core.conventions import (
    ConventionContext,
    ConventionFamily,
    ConventionRegistry,
    ConventionSpec,
    EffectivePeriod,
    adapters,
)
from commodex.core.conventions.adapters import (
    AdapterError,
    CompositeConflictPolicy,
    CompositeConventionProvider,
    ConventionNotFoundError,
    ConventionProvider,
    CsvConventionProvider,
    CustomConventionProvider,
    JsonConventionProvider,
    MappingConventionProvider,
    MemoryConventionProvider,
    SnapshotConventionProvider,
    export_conventions_json,
)

REF_DATA_ROOT = (
    Path(__file__).resolve().parents[4]
    / "src"
    / "commodex"
    / "core"
    / "conventions"
    / "reference_data"
)


class MyInternalConventionProvider(CustomConventionProvider):
    """Illustrative external user provider backed by an internal database/API."""

    def __init__(self, records: list[dict[str, object]]) -> None:
        super().__init__(provider_id="internal_desk_db", cache_catalogue=True)
        self._records = records

    def fetch_all_conventions(self, *, family: ConventionFamily | None = None):
        return self._records


def test_memory_mapping_and_custom_provider_register_into_registry():
    registry = ConventionRegistry()

    mem = MemoryConventionProvider(provider_id="desk_memory")
    mem.add(
        ConventionSpec(
            convention_id="DESK.DAYCOUNT.ACT360",
            family=ConventionFamily.DAY_COUNT,
            version="1",
            parameters={"basis": "ACT/360"},
        )
    )
    assert isinstance(mem, ConventionProvider)
    registry.register_provider(mem)
    assert registry.get("DESK.DAYCOUNT.ACT360").parameters["basis"] == "ACT/360"

    mapping_prov = MappingConventionProvider(
        {
            "DESK.PRICING.AVG": {
                "family": "pricing",
                "version": "1",
                "parameters": {"method": "average_price", "currency": "USD", "price_unit": "USD/bbl"},
            }
        },
        provider_id="desk_mapping",
    )
    registry.register_provider(mapping_prov)
    assert registry.get("DESK.PRICING.AVG").family is ConventionFamily.PRICING

    internal = MyInternalConventionProvider(
        [
            {
                "convention_id": "INTERNAL.CRUDE.SETTLE",
                "family": "settlement",
                "version": "2",
                "parameters": {"method": "cash", "currency": "USD"},
                "effective_period": {"start": "2026-01-01", "end": "2026-12-31"},
            }
        ]
    )
    registry.register_provider(internal)
    res = registry.resolve(
        "INTERNAL.CRUDE.SETTLE",
        ConventionContext(effective_date=date(2026, 6, 15)),
    )
    assert res.spec.version == "2"
    assert res.parameters["currency"] == "USD"
    assert set(registry.list_providers()) == {"desk_memory", "desk_mapping", "internal_desk_db"}


def test_json_csv_composite_and_snapshot_roundtrip(tmp_path: Path):
    json_prov = JsonConventionProvider(REF_DATA_ROOT / "examples" / "synthetic_conventions.json")
    csv_prov = CsvConventionProvider(REF_DATA_ROOT / "examples" / "synthetic_conventions.csv")

    assert len(json_prov.list_conventions()) == 2
    assert len(csv_prov.list_conventions()) == 2
    assert csv_prov.get_convention(
        "SYNTH.POWER.QUOTATION",
        context=ConventionContext(effective_date=date(2026, 6, 1)),
    ).parameters["allow_negative_prices"] is True

    # Composite with conflict policies
    override_mem = MemoryConventionProvider(
        [
            {
                "convention_id": "SYNTH.GAS.SETTLEMENT",
                "family": "settlement",
                "version": "1",
                "parameters": {"method": "cash", "currency": "EUR"},
            }
        ],
        provider_id="override_mem",
    )
    comp_first = CompositeConventionProvider(
        [override_mem, json_prov, csv_prov],
        provider_id="comp_first",
        conflict_policy=CompositeConflictPolicy.FIRST_WINS,
    )
    assert comp_first.get_convention("SYNTH.GAS.SETTLEMENT").parameters["currency"] == "EUR"
    assert len(comp_first.list_conventions()) == 4

    comp_last = CompositeConventionProvider(
        [override_mem, json_prov],
        provider_id="comp_last",
        conflict_policy=CompositeConflictPolicy.LAST_WINS,
    )
    assert comp_last.get_convention(
        "SYNTH.GAS.SETTLEMENT",
        context=ConventionContext(effective_date=date(2026, 6, 1)),
    ).parameters["currency"] == "USD"

    comp_raise = CompositeConventionProvider(
        [override_mem, json_prov],
        conflict_policy=CompositeConflictPolicy.RAISE,
    )
    with pytest.raises(AdapterError):
        comp_raise.list_conventions()

    # Snapshot creation, integrity verification, persistence, and tamper detection
    snap = SnapshotConventionProvider.from_provider(
        comp_first,
        snapshot_id="SNAP-2026-06-01",
        created_at=datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
        notes="Reproducible desk snapshot",
    )
    assert snap.verify_integrity() is True
    snap_path = snap.save_json(tmp_path / "snapshot.json")
    loaded = SnapshotConventionProvider.load_json(snap_path)
    assert loaded.manifest.content_hash == snap.manifest.content_hash
    assert len(loaded.list_conventions()) == 4

    # Registering snapshot directly into ConventionRegistry works seamlessly
    reg = ConventionRegistry()
    reg.register_provider(loaded)
    assert reg.contains("SYNTH.POWER.QUOTATION")

    # Tampered snapshot fails hash check
    tampered = json.loads(snap_path.read_text(encoding="utf-8"))
    tampered["conventions"][0]["parameters"]["tampered"] = True
    with pytest.raises(AdapterError, match="integrity check failed"):
        SnapshotConventionProvider.from_json_dict(tampered, verify_hash=True)

    # Export JSON roundtrip
    exported_path = export_conventions_json(snap.list_conventions(), tmp_path / "exported.json")
    reloaded_json = JsonConventionProvider(exported_path)
    assert len(reloaded_json.list_conventions()) == 4

    with pytest.raises(ConventionNotFoundError):
        loaded.get_convention("DOES.NOT.EXIST")


def test_reference_data_schemas_templates_examples_and_manifests_are_valid():
    expected_schemas = {
        "convention.schema.json",
        "day_count.schema.json",
        "settlement.schema.json",
        "quotation.schema.json",
        "pricing.schema.json",
        "delivery.schema.json",
        "quantity.schema.json",
        "quality.schema.json",
        "payment.schema.json",
        "market_profile.schema.json",
    }
    schemas_dir = REF_DATA_ROOT / "schemas"
    found_schemas = {p.name for p in schemas_dir.glob("*.json")}
    assert found_schemas == expected_schemas

    for schema_path in sorted(schemas_dir.glob("*.json")):
        doc = json.loads(schema_path.read_text(encoding="utf-8"))
        assert doc["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert "title" in doc

    # Templates load cleanly through adapters
    tmpl_json = JsonConventionProvider(REF_DATA_ROOT / "templates" / "convention.template.json")
    tmpl_csv = CsvConventionProvider(REF_DATA_ROOT / "templates" / "conventions_export.template.csv")
    assert len(tmpl_json.list_conventions()) == 1
    assert len(tmpl_csv.list_conventions()) == 1

    # Manifest references resolve on disk
    manifest_path = REF_DATA_ROOT / "manifests" / "synthetic_snapshot.manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["synthetic"] is True
    for entry in manifest["entries"]:
        assert (manifest_path.parent / entry["path"]).is_file()
        assert (manifest_path.parent / entry["schema"]).is_file()

    for symbol in adapters.__all__:
        assert hasattr(adapters, symbol)

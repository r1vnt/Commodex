"""External observation inputs and registry integration without network access."""
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
import subprocess
import sys

import pytest

from commodex.core.units.types import PhysicalQuantity
from commodex.instruments.lifecycle.types import LifecycleEventId
from commodex.instruments.observables import adapters as a
from commodex.instruments.observables.registry import ObservableRegistry
from commodex.instruments.observables.requirements import ObservationRequirement
from commodex.instruments.observables.resolution import resolve_observation
from commodex.instruments.observables.types import (
    ObservableDefinition, ObservableReference, ObservationContext, ObservationKey, ObservationSeries,
    ObservationSnapshot, ObservationValue, ObservationWindow,
)

T = datetime(2027, 1, 15, 12, tzinfo=UTC)
DAY = timedelta(days=1)
REF = ObservableReference(observable_id="OIL.X", observation_type="price")
KEY = ObservationKey(observation_date=T.date())
REQ = ObservationRequirement(requirement_id="fix", observable_reference=REF, observation_key=KEY)
CTX = ObservationContext(as_of=T)
ROW = dict(observation_id="r1", observable_id="OIL.X", observation_type="price",
           observation_date=T.date().isoformat(), available_at=T.isoformat(), value="-75.200",
           currency="USD", unit="USD/bbl", status="final")
REC = a.parse_observation_record(ROW)


def lookup(provider, context=CTX):
    return provider.get_observation(REQ, context=context).observation


def registered(provider):
    reg = ObservableRegistry([ObservableDefinition(
        observable_id="OIL.X", name="Oil", observable_type="price", value_type="decimal",
        currency="USD", unit="USD/bbl")])
    reg.register_provider(provider)
    return resolve_observation(REQ, registry=reg, context=CTX, provider_id=provider.provider_id)


def test_memory_mapping_and_registry():
    source = ROW.copy()
    del source["observation_id"]
    provider = a.MappingObservationAdapter({"r1": source})
    source["value"] = "999"
    assert lookup(provider) == REC
    assert registered(provider).observation == REC
    assert registered(a.MemoryObservationAdapter([REC])).observation == REC
    batch = provider.get_observations_bulk([REQ, replace(REQ, requirement_id="other")], context=CTX)
    assert tuple(r.observation for r in batch.results) == (REC, REC)
    assert str(REC.value.value) == "-75.200"
    with pytest.raises(a.AdapterError, match="Duplicate"):
        a.MemoryObservationAdapter([REC, REC])
    with pytest.raises(a.AdapterError):
        a.MappingObservationAdapter({"conflict": ROW})


def test_json_csv_and_file_paths(tmp_path):
    path = a.export_observations_json([REC], tmp_path / "observations.json")
    assert lookup(a.JsonObservationAdapter(path)) == REC
    text = "id,series,observation_type,day,available_at,value,currency,unit,status,comment\n" \
           "r1,OIL.X,price,2027-01-15,2027-01-15T12:00:00Z,-75.200,USD,USD/bbl,final,ignored\n"
    columns = {"id": "observation_id", "series": "observable_id", "day": "observation_date", "comment": None}
    assert lookup(a.CsvObservationAdapter.from_csv_string(text, columns=columns)) == REC
    csv = tmp_path / "prices.csv"
    csv.write_text(text, encoding="utf-8")
    assert registered(a.CsvObservationAdapter(csv, columns=columns)).observation == REC
    with pytest.raises(a.AdapterError, match="Duplicate"):
        a.JsonObservationAdapter.from_json_string('{"value":1,"value":2}')
    with pytest.raises(a.AdapterError):
        a.CsvObservationAdapter.from_csv_string("id,id\na,b\n")


def test_all_tagged_payloads_round_trip():
    def value(tag, payload, **kwargs):
        return ObservationValue(value_type=tag, value=payload, **kwargs)
    series = ObservationSeries(observable_reference=REF, observations=(REC,))
    values = [
        REC.value, value("integer", 12), value("boolean", False), value("category", "AB"),
        value("quantity", PhysicalQuantity(Decimal("10.1"), "kg")),
        value("monetary_amount", Decimal("-12.50"), currency="EUR"),
        value("rate", Decimal("1.5"), unit="MW"), value("range", (Decimal(2), Decimal(3))),
        value("interval", ObservationWindow(start=T, end=T+DAY)),
        value("composition", {"methane": Decimal("0.98")}),
        value("vector", (Decimal(1), Decimal(2))),
        value("record", {"confirmed": value("boolean", True)}),
        value("event_reference", LifecycleEventId("transfer")), value("time_series", series),
    ]
    records = tuple(replace(REC, observation_id=f"item{i}", value=item) for i, item in enumerate(values))
    from commodex.instruments.observables import serialisation
    assert serialisation.from_json_lines(serialisation.to_json_lines(records)) == records
    text = a.observations_to_json(records)
    restored = a.JsonObservationAdapter.from_json_string(text).list_observations()
    assert restored == records


@pytest.mark.parametrize("change", [
    {"value": None}, {"value": "NaN"}, {"available_at": "2027-01-01T00:00:00"},
    {"value_type": "integer", "value": True}, {"observation_date": "not a day"},
    {"available_at": "2027-01-01T00:00:00.000000001Z"},
])
def test_reject_malformed_records(change):
    with pytest.raises(a.AdapterError):
        a.MappingObservationAdapter([{**ROW, **change}])


def test_history_and_snapshot_do_not_leak_future_revisions():
    revised = replace(REC, observation_id="r2", supersedes_id="r1", received_at=T+DAY,
                      value=replace(REC.value, value=Decimal("80")), status="corrected")
    archive = a.HistoricalObservationAdapter([revised, REC])
    assert archive.get_observation_as_of(REQ, knowledge_time=T).observation == REC
    assert lookup(archive, replace(CTX, as_of=T+DAY)) == revised
    assert registered(archive).observation == REC
    window = dict(start=T-DAY, end=T+DAY, context=CTX)
    assert archive.get_historical_observations(REF, **window) == (REC,)
    assert archive.get_series(REF, **window).observations == (REC,)
    snap = ObservationSnapshot(snapshot_id="s", as_of=T+DAY, observations=(REC, revised))
    adapter = a.SnapshotObservationAdapter(snap)
    assert lookup(adapter) == REC
    assert registered(adapter).observation == REC
    assert adapter.get_snapshot("other") is None
    with pytest.raises(a.AdapterError):
        adapter.get_snapshot("s", context=CTX)


class External:
    provider_id = "internal"

    def __init__(self):
        self.calls = 0

    def get_observation(self, requirement, *, context):
        self.calls += 1
        return REC


def test_user_provider_and_cache_context_isolation():
    provider = External()
    assert registered(provider).observation == REC
    cached = a.CachingObservationAdapter(provider, maxsize=1)
    assert lookup(cached) == lookup(cached) == REC
    assert provider.calls == 2
    assert lookup(cached, replace(CTX, as_of=T-DAY)) is None
    assert lookup(cached) == REC and provider.calls == 3
    assert lookup(cached, replace(CTX, as_of=T+DAY)) == REC
    assert lookup(cached) == REC and provider.calls == 5
    cached.clear()
    assert registered(cached).observation == REC and provider.calls == 6


def test_external_restrictions_checked_before_lookup():
    external = External()
    allowed = replace(REQ, metadata={"allowed_provider_ids": ["internal"]})
    restricted = replace(REQ, metadata={"allowed_provider_ids": ["another"]})
    provider = a.ProviderAdapter(external)
    assert provider.get_observation(allowed, context=CTX).observation == REC
    for adapter in (provider, a.CachingObservationAdapter(external),
                    a.NormalisingObservationAdapter(external),
                    a.CustomObservationAdapter("internal", external.get_observation)):
        with pytest.raises(a.AdapterError):
            adapter.get_observation(restricted, context=CTX)
        with pytest.raises(a.AdapterError):
            lookup(adapter, replace(CTX, provider_id="another"))
    assert external.calls == 1


def test_snapshot_cache_respects_snapshot_id_and_cutoff():
    snapshot = ObservationSnapshot(snapshot_id="frozen", as_of=T, observations=(REC,))
    cached = a.CachingObservationAdapter(a.SnapshotObservationAdapter(snapshot))
    assert lookup(cached, replace(CTX, snapshot_id="frozen")) == REC
    assert lookup(cached, replace(CTX, snapshot_id="frozen", as_of=T-DAY)) is None
    with pytest.raises(ValueError, match="Snapshot ID mismatch"):
        lookup(cached, replace(CTX, snapshot_id="other"))


def test_custom_normalising_and_composite_routing():
    class Vendor:
        provider_id = "vendor"

        def get_observation(self, requirement, *, context):
            raw = dict(ROW)
            raw["quote"] = raw.pop("value")
            return raw

    vendor = a.NormalisingObservationAdapter(Vendor(), columns={"quote": "value"})
    assert registered(vendor).observation == REC
    empty = a.CustomObservationAdapter("empty", lambda requirement, *, context: None)
    adapter = a.CompositeObservationAdapter([empty, vendor], primary="empty")
    assert lookup(adapter) is None
    assert lookup(adapter, replace(CTX, provider_id="vendor")) == REC
    fallback = a.CompositeObservationAdapter([empty, vendor], primary="empty", fallback_ids=["vendor"])
    assert registered(fallback).observation == REC
    assert lookup(fallback, replace(CTX, provider_id="empty")) is None
    assert lookup(a.ProviderAdapter(External())) == REC
    with pytest.raises(a.AdapterError, match="primary"):
        lookup(a.CompositeObservationAdapter([empty, vendor]))


def test_dataframe():
    pandas = pytest.importorskip("pandas")
    frame = pandas.DataFrame([dict(ROW, available_at=pandas.Timestamp(T))])
    assert registered(a.DataFrameObservationAdapter(frame)).observation == REC


def test_arrow_parquet():
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    table = pa.Table.from_pylist([dict(ROW, value=Decimal("-75.200"), observation_date=T.date(), available_at=T)])
    assert lookup(a.ArrowObservationAdapter(table)) == REC
    buffer = BytesIO()
    pq.write_table(table, buffer)
    buffer.seek(0)
    assert registered(a.ParquetObservationAdapter(buffer)).observation == REC


def test_lazy_import():
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); "
        "import commodex.instruments.observables.adapters; "
        "assert 'pandas' not in sys.modules and 'pyarrow' not in sys.modules"
    )
    subprocess.run([sys.executable, "-B", "-c", code, str(Path(__file__).parents[3] / "src")], check=True)

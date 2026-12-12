"""Provider-agnostic data socket: no vendor subscription or network needed."""

import csv
import json
from datetime import UTC, date, datetime

import pytest

from commodex.core.calendar import (
    CalendarRegistry,
    CompositeCalendarProvider,
    CsvCalendarProvider,
    InMemoryCalendarProvider,
    JsonCalendarProvider,
    export_provider,
)
from commodex.core.calendar.config import compile_configuration
from commodex.core.calendar.exceptions import (
    DuplicateCalendarError,
    HistoricalDataUnavailableError,
    UnknownCalendarError,
)

START, END = date(2027, 1, 4), date(2027, 1, 8)
KNOWN = datetime(2026, 1, 1, tzinfo=UTC)


def document():
    return {
        "schema_version": "1.0",
        "calendar": {
            "id": "CUSTOM.DESK",
            "type": "business",
            "timezone": "UTC",
            "valid_from": "2027-01-01",
            "valid_to": "2028-01-01",
            "provenance": {
                "source_id": "SYNTHETIC",
                "published_at": KNOWN.isoformat(),
                "status": "confirmed",
            },
        },
    }


def provider():
    return InMemoryCalendarProvider(compile_configuration(document()))


def query(registry):
    return registry.resolve("CUSTOM.DESK", start=START, end=END)


def test_custom_provider_registration_replacement_unregistration_and_isolation():
    p = provider()
    registry = CalendarRegistry()
    registry.register_provider(p)
    first = query(registry)
    assert first.is_business_day(START)
    snapshot = registry.clone()
    old_hash = registry.registry_hash()
    replacement = InMemoryCalendarProvider(
        compile_configuration(document()), version="2"
    )
    registry.register_provider(replacement, replace_existing=True)
    assert registry.registry_hash() != old_hash
    assert query(snapshot).definition_hash == first.definition_hash
    registry.unregister_provider("MEMORY")
    with pytest.raises(UnknownCalendarError):
        query(registry)
    assert query(snapshot).is_business_day(START)


def test_identical_repeated_import_is_idempotent_but_conflicting_providers_reject():
    registry = CalendarRegistry()
    registry.register_provider(provider())
    fingerprint = registry.registry_hash()
    registry.register_provider(provider())
    assert registry.registry_hash() == fingerprint
    registry.register_provider(
        InMemoryCalendarProvider(compile_configuration(document()), provider_id="OTHER")
    )
    with pytest.raises(DuplicateCalendarError):
        query(registry)


def test_failed_provider_replacement_is_atomic():
    registry = CalendarRegistry()
    registry.register_provider(provider())
    fingerprint = registry.registry_hash()
    with pytest.raises(TypeError):
        registry.register_provider(
            "MEMORY", object(), version="2", replace_existing=True
        )
    assert registry.registry_hash() == fingerprint
    assert query(registry).is_business_day(START)


def test_capability_only_provider_does_not_need_calendar_methods():
    class Products:
        provider_id, version = "PRODUCTS", "1"

        def get_product(self, product_id, *, as_of=None):
            raise LookupError("Unsupported product: " + product_id)

    registry = CalendarRegistry()
    registry.register_provider(Products())
    with pytest.raises(TypeError, match="another capability"):
        registry.discover_calendars("PRODUCTS")
    with pytest.raises(LookupError, match="Unsupported product"):
        registry.get_provider("PRODUCTS").implementation.get_product("UNKNOWN")


def test_empty_json_directory_and_unsupported_csv_schema(tmp_path):
    assert JsonCalendarProvider(tmp_path).discover() == ()
    csv_path = tmp_path / "bad.csv"
    csv_path.write_text("unknown\nvalue\n")
    with pytest.raises(ValueError):
        CsvCalendarProvider(csv_path)


def test_forged_identity_is_rejected_and_callback_results_are_not_cached():
    class Custom:
        provider_id, version = "CUSTOM", "1"
        calls = 0

        def discover(self):
            return ("CUSTOM.DESK",)

        def get_calendar(self, *args, **kwargs):
            self.calls += 1
            return compile_configuration(document())[0]

    backend = Custom()
    registry = CalendarRegistry()
    registry.register_provider(backend)
    query(registry)
    query(registry)
    assert backend.calls == 2

    class Forged(Custom):
        def get_calendar(self, *args, **kwargs):
            data = document()
            data["calendar"]["id"] = "WRONG.IDENTITY"
            return compile_configuration(data)[0]

    from commodex.core.calendar.exceptions import InvalidCalendarError

    registry.register_provider(Forged(), replace_existing=True)
    with pytest.raises(InvalidCalendarError):
        query(registry)


def test_json_csv_and_snapshot_roundtrips_use_shared_schema(tmp_path):
    source = tmp_path / "calendar.json"
    source.write_text(json.dumps(document()))
    csv_path = tmp_path / "calendar.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=["configuration"])
        writer.writeheader()
        writer.writerow({"configuration": json.dumps(document())})
    json_provider = JsonCalendarProvider(source)
    csv_provider = CsvCalendarProvider(csv_path)
    expected = json_provider.get_calendar("CUSTOM.DESK", start=START, end=END)
    assert (
        csv_provider.get_calendar("CUSTOM.DESK", start=START, end=END).definition_hash
        == expected.definition_hash
    )
    snapshot = tmp_path / "snapshot.json"
    snapshot.write_text(export_provider(json_provider, start=START, end=END))
    restored = JsonCalendarProvider(snapshot)
    assert (
        restored.get_calendar("CUSTOM.DESK", start=START, end=END).definition_hash
        == expected.definition_hash
    )


def test_conflicts_missing_data_empty_provider_and_explicit_override():
    registry = CalendarRegistry()
    with pytest.raises(UnknownCalendarError):
        query(registry)
    registry.register_provider(InMemoryCalendarProvider())
    with pytest.raises(UnknownCalendarError):
        query(registry)
    a = provider()
    b = InMemoryCalendarProvider(compile_configuration(document()), provider_id="OTHER")
    conflict = CompositeCalendarProvider((a, b))
    with pytest.raises(DuplicateCalendarError):
        conflict.get_calendar("CUSTOM.DESK", start=START, end=END)
    explicit = CompositeCalendarProvider((a, b), precedence="first")
    registry.register_provider(explicit)
    assert query(registry).calendar_id == "CUSTOM.DESK"


def test_provider_failures_and_future_information_are_not_suppressed():
    class Failing:
        provider_id, version = "FAILING", "1"

        def discover(self):
            return ("CUSTOM.DESK",)

        def get_calendar(self, *args, **kwargs):
            raise RuntimeError("backend unavailable")

    registry = CalendarRegistry()
    registry.register_provider(Failing())
    with pytest.raises(RuntimeError, match="backend unavailable"):
        query(registry)
    p = provider()
    with pytest.raises(HistoricalDataUnavailableError):
        p.get_calendar(
            "CUSTOM.DESK", start=START, end=END, as_of=datetime(2025, 1, 1, tzinfo=UTC)
        )
    with pytest.raises(HistoricalDataUnavailableError):
        p.get_calendar("CUSTOM.DESK", start=START, end=date(2029, 1, 1))


@pytest.mark.parametrize(
    "payload",
    [
        {"schema_version": "999", "calendar": {}},
        {"schema_version": "1.0", "calendar": {"id": "BAD"}},
    ],
)
def test_invalid_provider_files_are_rejected(tmp_path, payload):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError):
        JsonCalendarProvider(path)


def test_user_holidays_sessions_and_historical_versions_share_public_socket():
    from commodex.core.calendar.types import UTCTimestamp

    original = document()
    original["calendar"]["sessions"] = [
        {"name": "custom", "open": "09:00:00", "close": "17:00:00"}
    ]
    amendment = json.loads(json.dumps(original))
    amendment["calendar"]["version"] = "2"
    amendment["calendar"]["provenance"]["published_at"] = "2026-12-15T00:00:00+00:00"
    amendment["calendar"]["holidays"] = [
        {"name": "User closure", "rule": "fixed_date", "month": 1, "day": 4}
    ]
    p = InMemoryCalendarProvider(
        (*compile_configuration(original), *compile_configuration(amendment))
    )
    registry = CalendarRegistry()
    registry.register_provider(p)
    before = registry.resolve(
        "CUSTOM.DESK", start=START, end=END, as_of=datetime(2026, 12, 10, tzinfo=UTC)
    )
    after = registry.resolve(
        "CUSTOM.DESK", start=START, end=END, as_of=datetime(2026, 12, 16, tzinfo=UTC)
    )
    assert before.version == "1" and after.version == "2"
    assert before.is_business_day(START) and not after.is_business_day(START)
    session = before.session_for_date(START)
    assert session.open_time == UTCTimestamp.from_iso("2027-01-04T09:00:00Z")
    assert after.session_for_date(START) is None
    assert before.registry_hash == after.registry_hash == registry.registry_hash()

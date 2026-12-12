"""Safe persistence, exact temporal metadata and columnar/flat interchange."""

import json
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from zoneinfo import ZoneInfo

import pytest

from commodex.core.calendar import serialisation as s
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.composite_calendars import (
    CalendarComponent,
    CalendarDateBasis,
    CompositeCalendar,
)
from commodex.core.calendar.date_rules import (
    CalendarDayOffsetRule,
    FixedDateRule,
    SequenceRule,
)
from commodex.core.calendar.enums import CalendarStatus, CalendarType
from commodex.core.calendar.exceptions import (
    BackendUnavailableError,
    InvalidCalendarPayloadError,
    InvalidSchemaVersionError,
    ReferenceDataIntegrityError,
    TimezoneVersionMismatchError,
    UnsupportedSerialisationError,
)
from commodex.core.calendar.policies import policy_profile
from commodex.core.calendar.provenance import create_result
from commodex.core.calendar.registry import CalendarRegistry
from commodex.core.calendar.sessions import (
    SessionCalendar,
    SessionSchedule,
    SessionTemplate,
    get_session,
)
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarOverride,
    CalendarProvenance,
    DateRange,
    DeliveryPeriod,
    HolidayRule,
    IntervalSet,
    TimeInterval,
    UTCTimestamp,
    WeekMask,
)
from commodex.core.calendar.versioning import CalendarVersionHistory

D = date(2027, 1, 4)
PUB = datetime(2026, 1, 1, tzinfo=UTC)


def rehash(document):
    body = {key: value for key, value in document.items() if key != "content_hash"}
    document["content_hash"] = sha256(
        json.dumps(
            body,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode()
    ).hexdigest()
    return document


def interval():
    return TimeInterval(UTCTimestamp(PUB), UTCTimestamp(PUB + timedelta(hours=8)))


def source():
    return CalendarProvenance(
        "Synthetic published schedule",
        source_version="1",
        published_at=UTCTimestamp(PUB),
        status=CalendarStatus.CONFIRMED,
    )


def definition():
    return CalendarDefinition(
        "BUSINESS.TEST",
        "Synthetic",
        CalendarType.BUSINESS,
        "Europe/London",
        WeekMask.MON_FRI,
        (HolidayRule("Christmas", month=12, day=25),),
        (SessionTemplate("day", time(9), time(17)),),
        (),
        date(2020, 1, 1),
        None,
        "1",
        source(),
    )


@pytest.mark.parametrize(
    "value",
    [
        None,
        True,
        17,
        -2.5,
        "é漢字",
        D,
        PUB,
        datetime(2027, 1, 1, 3, 4, 5, 123456),
        time(12, 34, 56, 1),
        timedelta(days=-1, microseconds=7),
        Decimal("1.0000000000000000001"),
        Fraction(7, 13),
        ZoneInfo("Europe/London"),
        b"\x00\xff",
        CalendarStatus.CONFIRMED,
        WeekMask.MON_FRI,
        DateRange(D, D + timedelta(days=3)),
        CalendarOverride(D, "Synthetic"),
        policy_profile("strict"),
    ],
)
def test_exact_data_roundtrip(value):
    assert s.loads(s.dumps(value)) == value
    assert s.loads(s.dumps(value).encode()) == value


def test_mapping_deep_freeze_reserved_keys_and_set_determinism():
    value = {
        "type": "shared_record",
        "id": "user data",
        "value": [1, {"x": 2}],
        "dates": {D},
    }
    result = s.immutable_copy(value)
    assert result["type"] == "shared_record" and result["value"][1]["x"] == 2
    with pytest.raises(TypeError):
        result["value"][1]["x"] = 3
    a, b = DateRange(D, D + timedelta(days=1)), DateRange(D, D + timedelta(days=2))
    assert s.dumps({a, b}) == s.dumps(frozenset((b, a)))


def test_timestamp_fold_zone_and_absolute_instant_are_preserved():
    zone = ZoneInfo("Europe/London")
    a = datetime(2027, 10, 31, 1, 30, 0, 123456, tzinfo=zone, fold=0)
    b = a.replace(fold=1)
    first, second = s.loads(s.dumps((a, b)))
    assert first.fold == 0 and second.fold == 1
    assert first.tzinfo.key == second.tzinfo.key == "Europe/London"
    assert first.astimezone(UTC) != second.astimezone(UTC)
    assert second.microsecond == 123456
    fixed = datetime(
        2027, 1, 1, tzinfo=timezone(timedelta(hours=5, minutes=30), "custom offset")
    )
    assert s.loads(s.dumps(fixed)).tzname() == "custom offset"


def test_timestamp_metadata_disagreement_is_rejected():
    document = s.to_dict(
        datetime(2027, 10, 31, 1, 30, tzinfo=ZoneInfo("Europe/London"), fold=1)
    )
    document["value"]["fold"] = 0
    with pytest.raises(TimezoneVersionMismatchError):
        s.from_dict(rehash(document))


def test_timezone_ruleset_pin_and_document_context(monkeypatch):
    monkeypatch.setattr(
        "commodex.core.calendar.timezones.timezone_data_version", lambda: "test-tz-1"
    )
    context = s.PersistenceContext("Europe/London", "test-tz-1")
    encoded = s.dumps(interval(), context=context)
    document = s.loads(encoded, return_document=True)
    assert document.context == context and document.value == interval()
    monkeypatch.setattr(
        "commodex.core.calendar.timezones.timezone_data_version", lambda: "test-tz-2"
    )
    with pytest.raises(TimezoneVersionMismatchError):
        s.loads(encoded)
    assert s.loads(encoded, validate_timezone_version=False) == interval()


def test_definitions_snapshots_history_rules_delivery_and_audit():
    cal = definition()
    history = CalendarVersionHistory(cal.calendar_id).append_version(
        cal, recorded_at=PUB
    )
    rule = SequenceRule((FixedDateRule(D), CalendarDayOffsetRule(2)))
    result = create_result(
        D,
        calendar_id=cal.calendar_id,
        calendar_version="1",
        calculation_method="synthetic",
        provenance=(source(),),
        as_of=PUB,
    )
    values = (
        cal,
        cal.snapshot(UTCTimestamp(PUB)),
        history,
        rule,
        interval(),
        IntervalSet((interval(),)),
        DeliveryPeriod(DateRange(D, D + timedelta(days=1)), timezone="Europe/London"),
        result,
    )
    restored = s.loads(s.dumps(values))
    assert restored[0] == cal and restored[1] == values[1] and restored[2] == history
    assert restored[3].evaluate(D) == D + timedelta(days=2)
    assert restored[-1].result_hash == result.result_hash
    assert restored[4:7] == values[4:7]


def test_registry_roundtrip_is_frozen_and_integrity_checked():
    registry = CalendarRegistry()
    registry.register_calendar(definition(), aliases=("TEST",))
    restored = s.loads(s.dumps(registry))
    assert restored.is_frozen()
    assert restored.registry_hash() == registry.registry_hash()
    assert restored.resolve_alias("TEST") == "BUSINESS.TEST"
    assert restored.get_calendar("TEST").is_business_day(D)
    document = s.to_dict(registry)
    document["value"]["registry_hash"] = "0" * 64
    with pytest.raises(ReferenceDataIntegrityError):
        s.from_dict(rehash(document))


def test_shared_composite_dependency_identity_is_preserved():
    leaf = BusinessDayCalendar()
    component = CalendarComponent("BUSINESS.LEAF", "1", leaf)
    a = CompositeCalendar("COMPOSITE.A", (component,), CalendarDateBasis("UTC"))
    b = CompositeCalendar("COMPOSITE.B", (component,), CalendarDateBasis("UTC"))
    root = CompositeCalendar(
        "COMPOSITE.ROOT",
        (
            CalendarComponent(a.calendar_id, "1", a),
            CalendarComponent(b.calendar_id, "1", b),
        ),
        CalendarDateBasis("UTC"),
    )
    restored = s.loads(s.dumps(root))
    assert (
        restored.components[0].calendar.components[0].calendar
        is restored.components[1].calendar.components[0].calendar
    )
    assert restored.is_business_day(D)


def test_explicit_versioned_bindings_only():
    callback = lambda day: day
    binding = s.ExtensionBinding("trusted.callback", "1", callback)
    with pytest.raises(UnsupportedSerialisationError):
        s.dumps(callback)
    encoded = s.dumps(callback, bindings=(binding,))
    assert s.loads(encoded, bindings=(binding,)) is callback
    with pytest.raises(UnsupportedSerialisationError):
        s.loads(encoded)
    with pytest.raises(UnsupportedSerialisationError):
        s.loads(
            encoded, bindings=(s.ExtensionBinding("trusted.callback", "2", callback),)
        )
    with pytest.raises(ValueError):
        s.dumps(callback, bindings=(binding, binding))


@pytest.mark.parametrize(
    "text", ['{"schema_version":"1.0","schema_version":"1.0"}', "NaN", "{", b"\xff"]
)
def test_malformed_input(text):
    with pytest.raises(InvalidCalendarPayloadError):
        s.loads(text)


def test_checksum_schema_unknown_types_and_fields():
    document = s.to_dict(D)
    document["value"]["value"] = "2027-01-05"
    with pytest.raises(ReferenceDataIntegrityError):
        s.from_dict(document)
    with pytest.raises(InvalidSchemaVersionError):
        s.from_dict({"schema_version": "999"})
    document = s.to_dict(D)
    document["value"] = {
        "type": "record",
        "name": "os.system",
        "fields": {"command": "echo unsafe"},
    }
    with pytest.raises(InvalidCalendarPayloadError):
        s.from_dict(rehash(document))
    document = s.to_dict(D)
    document["value"]["unknown"] = 1
    with pytest.raises(InvalidCalendarPayloadError):
        s.from_dict(rehash(document))


def test_resource_limits_cycles_and_nonfinite_numbers():
    recursive = []
    recursive.append(recursive)
    for value in (recursive, float("nan"), Decimal("Infinity")):
        with pytest.raises(InvalidCalendarPayloadError):
            s.dumps(value)
    with pytest.raises(InvalidCalendarPayloadError):
        s.dumps("x" * 1000, limits=s.SerialisationLimits(max_bytes=100))
    with pytest.raises(InvalidCalendarPayloadError):
        s.dumps([[[[1]]]], limits=s.SerialisationLimits(max_depth=2))
    document = s.to_dict(D)
    document["value"] = {
        "type": "shared_record",
        "id": "cycle",
        "value": {"type": "reference", "id": "cycle"},
    }
    with pytest.raises(InvalidCalendarPayloadError, match="recursive"):
        s.from_dict(rehash(document))


def test_shared_reference_forward_resolution_and_expansion_limit():
    shared = WeekMask.MON_FRI
    original = s.to_dict((shared, shared))
    # Canonical JSON can place references before definitions. Decoding indexes
    # the complete graph first and must not depend on object field order.
    first, second = original["value"]["items"]
    original["value"]["items"] = [second, first]
    restored = s.from_dict(rehash(original))
    assert restored[0] is restored[1]
    document = s.to_dict(D)
    document["value"] = {
        "type": "tuple",
        "items": [
            {"type": "shared_record", "id": "leaf", "value": first["value"]},
            *({"type": "reference", "id": "leaf"} for _ in range(100)),
        ],
    }
    with pytest.raises(InvalidCalendarPayloadError):
        s.from_dict(rehash(document), limits=s.SerialisationLimits(max_nodes=50))


def test_json_schema_allowlist():
    schema = s.json_schema()
    assert schema["additionalProperties"] is False
    import jsonschema

    jsonschema.Draft202012Validator.check_schema(schema)
    validator = jsonschema.Draft202012Validator(schema)
    document = s.to_dict((definition(), interval(), policy_profile()))
    validator.validate(document)
    document["value"] = {"type": "record", "name": "os.system", "fields": {}}
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(document)


def test_csv_roundtrip_sessions_and_index_tampering():
    cal = SessionCalendar(
        "TRADING.TEST",
        "Europe/London",
        (
            SessionSchedule(
                (SessionTemplate("day", time(9), time(17)),), provenance=source()
            ),
        ),
    )
    session = get_session(cal, D)
    context = s.PersistenceContext("Europe/London")
    text = s.to_csv((session, interval()), context=context)
    assert s.from_csv(text) == (session, interval())
    assert s.from_csv(text, return_documents=True)[0].context == context
    with pytest.raises(ReferenceDataIntegrityError):
        s.from_csv(text.replace("TRADING.TEST", "TRADING.OTHER", 1))
    assert s.from_csv(s.to_csv(())) == ()
    with pytest.raises(InvalidCalendarPayloadError):
        s.from_csv("arbitrary,columns\n")


def test_optional_arrow_parquet_roundtrip(tmp_path):
    pytest.importorskip("pyarrow")
    context = s.PersistenceContext("Europe/London")
    assert s.from_arrow(s.to_arrow((interval(),), context=context)) == (interval(),)
    path = tmp_path / "schedule.parquet"
    s.to_parquet((interval(),), path, context=context)
    assert s.from_parquet(path) == (interval(),)
    assert s.from_arrow(s.to_arrow(())) == ()


def test_optional_backend_absence(monkeypatch):
    real = s.importlib.import_module

    def missing(name):
        if name == "pyarrow":
            raise ModuleNotFoundError(name)
        return real(name)

    monkeypatch.setattr(s.importlib, "import_module", missing)
    with pytest.raises(BackendUnavailableError):
        s.to_arrow(())


def test_icalendar_roundtrip_folded_attachment_and_boundary_integrity():
    context = s.PersistenceContext("Europe/London")
    text = s.to_icalendar((interval(),), published_at=PUB, context=context)
    assert all(len(line.encode()) <= 75 for line in text.splitlines())
    assert s.from_icalendar(text) == (interval(),)
    assert s.from_icalendar(text, return_documents=True)[0].context == context
    with pytest.raises(ReferenceDataIntegrityError):
        s.from_icalendar(
            text.replace("DTSTART:20260101T000000Z", "DTSTART:20260101T010000Z")
        )
    with pytest.raises(UnsupportedSerialisationError):
        s.to_icalendar((D,), published_at=PUB)
    with pytest.raises(InvalidCalendarPayloadError):
        s.from_icalendar(text.replace("DTSTART:", "RRULE:"))
    assert s.from_icalendar(s.to_icalendar((), published_at=PUB)) == ()

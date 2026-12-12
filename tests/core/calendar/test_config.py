"""Data-only configuration formats, inheritance, safety and registry transactions."""

import json
from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime, time

import pytest

from commodex.core.calendar import config as c
from commodex.core.calendar.enums import CalendarStatus
from commodex.core.calendar.exceptions import (
    ConfigurationSchemaError,
    DuplicateCalendarError,
    HistoricalDataUnavailableError,
    InvalidCalendarError,
)
from commodex.core.calendar.registry import CalendarRegistry
from commodex.core.calendar.types import CalendarOverride, UTCTimestamp

D = date(2027, 1, 4)
PUB = "2026-01-01T00:00:00+00:00"


def calendar(**updates):
    result = {
        "id": "CUSTOM.DESK_A",
        "type": "business",
        "timezone": "Europe/London",
        "weekmask": dict(zip(c._DAYS, (True, True, True, True, True, False, False))),
        "holidays": [
            {"name": "Christmas Day", "rule": "fixed_date", "month": 12, "day": 25}
        ],
        "sessions": [{"name": "regular", "open": "08:00:00", "close": "17:00:00"}],
        "policies": {
            "ambiguous_time": "raise",
            "nonexistent_time": "raise",
            "missing_data": "raise",
        },
    }
    result.update(updates)
    return result


def document(**updates):
    return {"schema_version": "1.0", "calendar": calendar(**updates)}


def stamp(hour):
    return datetime(2027, 1, 4, hour, tzinfo=UTC)


def test_minimal_requested_calendar_is_functional_and_not_a_full_uk_calendar():
    registry = CalendarRegistry()
    loaded = c.load_configuration(document(), registry=registry)
    view = loaded.calendars[0]
    assert view.calendar_id == "CUSTOM.DESK_A" and view.is_business_day(D)
    assert view.is_holiday(date(2027, 12, 25))
    assert not view.is_business_day(date(2027, 12, 25))
    assert view.is_business_day(date(2027, 12, 27))  # No invented substitute rule.
    assert view.session_for_date(D).open_time.value.hour == 8
    assert view.session_for_date(D).close_time.value.hour == 17
    assert view.is_trading_day(D)
    assert (
        view.session_intervals(stamp(0), stamp(23)).intervals[0].start.value.hour == 8
    )
    assert view.session_for_date(D).status == CalendarStatus.PROJECTED
    with pytest.raises(InvalidCalendarError, match="Settlement eligibility"):
        view.is_settlement_day(D)
    settlement = c.compile_configuration(document(type="settlement"))[0]
    assert settlement.is_settlement_day(D)
    assert c.compile_configuration(document(sessions=[]))[0].is_trading_day(D) is False


@pytest.mark.parametrize("format", ["mapping", "json", "toml", "yaml", "yml"])
def test_export_round_trips_and_format_independent_hash(format):
    if format in {"yaml", "yml"}:
        pytest.importorskip("yaml")
    snapshot = c.validate_configuration(document())
    exported = c.export_configuration(snapshot, format=format)
    restored = c.parse_configuration(exported, format=format)
    assert restored.document == snapshot.document
    assert c.configuration_hash(restored) == c.configuration_hash(document())
    assert c.configuration_hash(restored) == snapshot.configuration_hash
    assert c.compile_configuration(restored)[0].is_holiday(date(2027, 12, 25))
    with pytest.raises(FrozenInstanceError):
        snapshot.configuration_hash = "changed"
    with pytest.raises(TypeError):
        snapshot.document["calendar"]["policies"]["missing_data"] = "mask"
    if format == "mapping":
        exported["calendar"]["timezone"] = "UTC"
        assert snapshot.document["calendar"]["timezone"] == "Europe/London"


def test_utf8_bytes_bom_native_toml_dates_and_environment_independence(monkeypatch):
    monkeypatch.setenv("TZ", "Pacific/Kiritimati")
    data = document(name="Calendrier été")
    snapshot = c.parse_configuration(
        ("\ufeff" + json.dumps(data, ensure_ascii=False)).encode()
    )
    assert snapshot.document["calendar"]["name"] == "Calendrier été"
    assert (
        c.parse_configuration("\ufeff" + json.dumps(data)).configuration_hash
        == snapshot.configuration_hash
    )
    native = document(
        valid_from=date(2027, 1, 1),
        provenance={"published_at": datetime.fromisoformat(PUB)},
    )
    assert (
        c.parse_configuration(native).document["calendar"]["valid_from"] == "2027-01-01"
    )
    normalized = c.parse_configuration(
        document(sessions=[{"name": "t", "open": time(8), "close": time(17)}])
    )
    assert normalized.document["calendar"]["sessions"][0]["open"] == "08:00:00"
    assert (
        c.load_configuration(normalized, registry=CalendarRegistry())
        .calendars[0]
        .session_for_date(D)
        .open_time.value.hour
        == 8
    )


def test_version_migration_and_conflicting_legacy_fields():
    legacy = {
        "schema_version": "0.9",
        "calendar": {
            "calendar_id": "CUSTOM.DESK_A",
            "tz": "UTC",
            "working_week": "1111100",
        },
    }
    migrated = c.migrate_configuration(legacy)
    assert migrated.migrations == ("0.9->1.0",)
    assert migrated.configuration_hash == c.configuration_hash(
        {
            "schema_version": "1.0",
            "calendar": {
                "id": "CUSTOM.DESK_A",
                "timezone": "UTC",
                "weekmask": "1111100",
            },
        }
    )
    assert c.compile_configuration(migrated)[0].is_business_day(D)
    batch = {
        "schema_version": "0.9",
        "defaults": {"tz": "UTC"},
        "calendars": [{"calendar_id": "CUSTOM.A"}, {"calendar_id": "CUSTOM.B"}],
    }
    assert len(c.compile_configuration(c.migrate_configuration(batch))) == 2
    with pytest.raises(ConfigurationSchemaError, match="Conflicting migration"):
        c.migrate_configuration(
            {
                "schema_version": "0.9",
                "calendar": dict(legacy["calendar"], id="CUSTOM.A"),
            }
        )
    with pytest.raises(ConfigurationSchemaError):
        c.migrate_configuration({"schema_version": "0.9", "calendar": []})


def test_inheritance_precedence_mapping_merge_list_replace_and_alias_noninheritance():
    data = {
        "schema_version": "1.0",
        "defaults": {
            "timezone": "UTC",
            "version": "1",
            "policies": {"ambiguous_time": "raise"},
        },
        "calendars": [
            {
                "id": "CUSTOM.CHILD",
                "extends": "CUSTOM.BASE",
                "weekmask": {"friday": False},
                "holidays": [],
                "aliases": ["CHILD"],
            },
            calendar(
                id="CUSTOM.BASE",
                aliases=["BASE"],
                policies={"mode": "research", "nonexistent_time": "shift_forward"},
            ),
        ],
    }
    loaded = c.load_configuration(data, registry=CalendarRegistry())
    child, parent = loaded.calendars
    assert child.timezone == "Europe/London"  # Parent overrides defaults.
    assert parent.is_business_day(date(2027, 1, 8)) and not child.is_business_day(
        date(2027, 1, 8)
    )
    assert parent.is_holiday(date(2027, 12, 25)) and not child.is_holiday(
        date(2027, 12, 25)
    )
    assert child.configuration["policies"] == {
        "mode": "research",
        "ambiguous_time": "raise",
        "nonexistent_time": "shift_forward",
    }
    assert child.configuration["aliases"] == ("CHILD",)
    external_registry = CalendarRegistry()
    c.load_configuration(document(aliases=["BASE"]), registry=external_registry)
    external = document(
        id="CUSTOM.EXTERNAL",
        extends={"id": "CUSTOM.DESK_A", "version": "1"},
        holidays=[],
    )
    external["calendar"].pop("sessions")
    c.load_configuration(external, registry=external_registry)
    assert (
        external_registry.get_calendar("CUSTOM.EXTERNAL").session_for_date(D)
        is not None
    )


def test_invalid_inheritance_context_cycles_and_depth_are_bounded():
    cases = [
        {
            "schema_version": "1.0",
            "calendars": [
                {"id": "CUSTOM.A", "extends": "CUSTOM.B"},
                {"id": "CUSTOM.B", "extends": "CUSTOM.A"},
            ],
        },
        document(extends="CUSTOM.MISSING"),
        document(extends={"id": "CUSTOM.BASE", "version": "1"}),
    ]
    for data in cases:
        with pytest.raises(ConfigurationSchemaError):
            c.compile_configuration(data)
    registry = CalendarRegistry()
    from commodex.core.calendar.business_days import BusinessDayCalendar

    registry.register_calendar(
        BusinessDayCalendar(), calendar_id="CUSTOM.BASE", version="1"
    )
    with pytest.raises(ConfigurationSchemaError, match="exportable"):
        c.compile_configuration(
            document(extends={"id": "CUSTOM.BASE", "version": "1"}), registry=registry
        )
    records = [{"id": f"CUSTOM.N{i}", "extends": f"CUSTOM.N{i + 1}"} for i in range(35)]
    records.append({"id": "CUSTOM.N35", "timezone": "UTC"})
    with pytest.raises(ConfigurationSchemaError, match="deep"):
        c.compile_configuration({"schema_version": "1.0", "calendars": records})


def test_atomic_loading_rollback_duplicate_detection_and_desk_overrides():
    registry = CalendarRegistry()
    c.load_configuration(document(provenance={"published_at": PUB}), registry=registry)
    before = registry.registry_hash()
    with pytest.raises(DuplicateCalendarError):
        c.load_configuration(
            {
                "schema_version": "1.0",
                "calendars": [calendar(id="CUSTOM.NEW"), calendar()],
            },
            registry=registry,
        )
    assert (
        not registry.has_calendar("CUSTOM.NEW") and registry.registry_hash() == before
    )
    close = CalendarOverride(
        D, "Desk closure", published_at=UTCTimestamp(datetime.fromisoformat(PUB))
    )
    registry.register_override("CUSTOM.DESK_A", close, desk="A")
    assert not registry.get_calendar("CUSTOM.DESK_A", desk="A").is_business_day(D)
    assert registry.get_calendar("CUSTOM.DESK_A").is_business_day(D)
    assert (
        registry.get_snapshot(
            "CUSTOM.DESK_A", as_of=datetime.fromisoformat(PUB), desk="A"
        ).session_for_date(D)
        is None
    )


def test_exception_precedence_early_close_late_open_reopening_and_replacement():
    exceptions = [
        {"id": "close", "date": D.isoformat(), "action": "closure"},
        {"id": "open", "date": D.isoformat(), "action": "reopening"},
    ]
    configured = c.compile_configuration(document(overrides=exceptions))[0]
    assert configured.is_business_day(D) and not configured.is_holiday(D)
    assert configured.session_for_date(D) is not None
    assert not c.compile_configuration(document(overrides=exceptions[:1]))[
        0
    ].is_business_day(D)
    early = c.compile_configuration(
        document(
            overrides=[
                {"date": D.isoformat(), "action": "early_close", "time": "13:00:00"}
            ]
        )
    )[0]
    assert (
        early.is_business_day(D)
        and early.session_for_date(D).close_time.value.hour == 13
    )
    late = c.compile_configuration(
        document(
            overrides=[
                {"date": D.isoformat(), "action": "late_open", "time": "11:00:00"}
            ]
        )
    )[0]
    assert late.session_for_date(D).open_time.value.hour == 11
    replacement = c.compile_configuration(
        document(
            overrides=[
                {
                    "date": D.isoformat(),
                    "action": "session_amendment",
                    "sessions": [
                        {"name": "special", "open": "10:00", "close": "12:00"}
                    ],
                }
            ]
        )
    )[0]
    assert replacement.session_for_date(D).open_time.value.hour == 10
    weekend = date(2027, 1, 9)
    opened = c.compile_configuration(
        document(overrides=[{"date": weekend.isoformat(), "action": "reopening"}])
    )[0]
    assert (
        opened.is_business_day(weekend) and opened.session_for_date(weekend) is not None
    )
    registry = CalendarRegistry()
    c.load_configuration(
        document(
            provenance={"published_at": PUB},
            overrides=[
                {
                    "date": D.isoformat(),
                    "action": "closure",
                    "published_at": "2026-02-01T00:00:00+00:00",
                }
            ],
        ),
        registry=registry,
    )
    assert not registry.get_calendar("CUSTOM.DESK_A").is_business_day(D)
    assert registry.get_snapshot(
        "CUSTOM.DESK_A", as_of=datetime.fromisoformat(PUB)
    ).is_business_day(D)


def test_effective_schedules_historical_working_weeks_and_explicit_working_dates():
    data = document(
        schedules=[
            dict(
                version="old",
                **{"from": "2026-01-01", "to": "2027-01-01"},
                sessions=[{"name": "old", "open": "09:00", "close": "16:00"}],
            ),
            dict(
                version="new",
                **{"from": "2027-01-01"},
                published_at=PUB,
                sessions=[{"name": "new", "open": "10:00", "close": "18:00"}],
            ),
        ],
        weekmask_changes=[{"from": "2027-01-01", "weekmask": "1111110"}],
        working_days=["2027-01-10"],
    )
    del data["calendar"]["sessions"]
    compiled = c.compile_configuration(data)[0]
    assert compiled.session_for_date(D).open_time.value.hour == 10
    assert compiled.is_business_day(date(2027, 1, 9)) and compiled.is_business_day(
        date(2027, 1, 10)
    )
    assert not compiled.is_business_day(date(2027, 1, 17))


def test_registered_custom_holiday_provider_is_pinned_and_never_imported_from_data():
    registry = CalendarRegistry()
    registry.register_provider(
        "dates",
        lambda year, month=2: [date(year, month, 6)],
        version="v1",
        capabilities=["holiday_rules"],
    )
    holiday = {
        "name": "Custom observation",
        "rule": "custom",
        "provider": {"id": "dates", "version": "v1", "parameters": {"month": 2}},
        "available_years": [2027],
    }
    snapshot = c.parse_configuration(document(holidays=[holiday]))
    compiled = c.compile_configuration(snapshot, registry=registry)[0]
    assert compiled.is_holiday(date(2027, 2, 6))
    c.load_configuration(snapshot, registry=registry)
    assert registry.get_calendar("CUSTOM.DESK_A").is_holiday(date(2027, 2, 6))
    with pytest.raises(ConfigurationSchemaError, match="explicit registry"):
        c.compile_configuration(snapshot)
    for updates in (
        {"version": "wrong"},
        {"parameters": {"year": 2027}},
        {"parameters": []},
    ):
        invalid = dict(holiday, provider=dict(holiday["provider"], **updates))
        with pytest.raises(ConfigurationSchemaError):
            c.compile_configuration(document(holidays=[invalid]), registry=registry)
    registry.register_provider("unsupported", lambda year: [], version="1")
    with pytest.raises(ConfigurationSchemaError, match="capability"):
        c.compile_configuration(
            document(
                holidays=[dict(holiday, provider={"id": "unsupported", "version": "1"})]
            ),
            registry=registry,
        )

    class DiscoveryOnly:
        def discover(self):
            return []

    registry.register_provider(
        "discovery", DiscoveryOnly(), version="1", capabilities=["holiday_rules"]
    )
    with pytest.raises(ConfigurationSchemaError, match="holiday_dates"):
        c.compile_configuration(
            document(
                holidays=[dict(holiday, provider={"id": "discovery", "version": "1"})]
            ),
            registry=registry,
        )


def test_official_schedule_adapter_is_explicit_pinned_and_atomic():
    registry = CalendarRegistry()

    class Adapter:
        def adapt(self, data):
            return c.compile_configuration(
                document(id="CUSTOM.OFFICIAL", holidays=[], name=data["name"])
            )[0]

    registry.register_adapter("schedule", Adapter(), version="2027")
    data = {
        "schema_version": "1.0",
        "calendar": {
            "id": "CUSTOM.OFFICIAL",
            "adapter": {
                "id": "schedule",
                "version": "2027",
                "data": {"name": "Official file adapter example"},
            },
        },
    }
    assert (
        c.load_configuration(data, registry=registry).calendars[0].name
        == "Official file adapter example"
    )
    with pytest.raises(ConfigurationSchemaError, match="explicit registry"):
        c.compile_configuration(data)
    data["calendar"]["adapter"]["version"] = "wrong"
    with pytest.raises(ConfigurationSchemaError, match="version"):
        c.compile_configuration(data, registry=registry)
    registry.register_adapter(
        "broken",
        lambda data: (_ for _ in ()).throw(TypeError("adapter defect")),
        version="1",
    )
    before = registry.registry_hash()
    with pytest.raises(TypeError, match="adapter defect"):
        c.load_configuration(
            {
                "schema_version": "1.0",
                "calendar": {
                    "id": "CUSTOM.BROKEN",
                    "adapter": {"id": "broken", "version": "1"},
                },
            },
            registry=registry,
        )
    assert registry.registry_hash() == before


def test_file_loading_is_explicit_bounded_and_does_not_expand_environment(
    tmp_path, monkeypatch
):
    path = tmp_path / "calendar.json"
    path.write_text(c.export_configuration(document()), encoding="utf-8")
    assert (
        c.load_configuration_file(path, registry=CalendarRegistry())
        .calendars[0]
        .calendar_id
        == "CUSTOM.DESK_A"
    )
    with pytest.raises(ConfigurationSchemaError, match="byte limit"):
        c.load_configuration_file(
            path,
            registry=CalendarRegistry(),
            limits=c.ConfigurationLimits(max_bytes=20),
        )
    with pytest.raises(ConfigurationSchemaError, match="Cannot read"):
        c.load_configuration_file(
            tmp_path / "missing.json", registry=CalendarRegistry()
        )
    monkeypatch.setenv("CALENDAR_PATH", str(path))
    with pytest.raises(ConfigurationSchemaError, match="Cannot read"):
        c.load_configuration_file("$CALENDAR_PATH", registry=CalendarRegistry())


@pytest.mark.parametrize(
    "source,format",
    [
        ('{"schema_version":"1.0","schema_version":"1.0"}', "json"),
        (
            '{"schema_version":"1.0","calendar":{"id":"CUSTOM.A","timezone":"UTC","month":NaN}}',
            "json",
        ),
        ('{"unclosed":', "json"),
        ("invalid = [", "toml"),
        (b"\xff", "json"),
        ("[]", "json"),
        ("", "unknown"),
        (123, None),
    ],
)
def test_invalid_text_and_duplicate_keys_are_rejected(source, format):
    with pytest.raises(ConfigurationSchemaError):
        c.parse_configuration(source, format=format)


@pytest.mark.parametrize(
    "change",
    [
        lambda doc: doc.update(extra="unknown"),
        lambda doc: doc["calendar"].update(extra=True),
        lambda doc: doc["calendar"]["holidays"][0].update(extra=True),
        lambda doc: doc["calendar"]["sessions"][0].update(extra=True),
        lambda doc: doc["calendar"]["policies"].update(extra=True),
        lambda doc: doc["calendar"].update(
            provenance={"verification_status": "official_reference_verified"}
        ),
    ],
)
def test_strict_unknown_keys_rejected_and_non_strict_keys_ignored(change):
    data = document()
    change(data)
    with pytest.raises(ConfigurationSchemaError):
        c.parse_configuration(data)
    snapshot = c.parse_configuration(data, strict=False)
    assert c.compile_configuration(snapshot)[0].is_business_day(D)


@pytest.mark.parametrize(
    "data",
    [
        {"schema_version": "9.0", "calendar": calendar()},
        {"schema_version": 1.0, "calendar": calendar()},
        {"schema_version": "1.0"},
        {"schema_version": "1.0", "calendar": calendar(), "calendars": []},
        {"schema_version": "1.0", "calendars": []},
        {"schema_version": "1.0", "calendars": [calendar(), calendar()]},
        {"schema_version": "1.0", "calendar": []},
        {
            "schema_version": "1.0",
            "defaults": {"id": "CUSTOM.DEFAULT"},
            "calendar": calendar(),
        },
        document(sessions="not a list"),
        document(sessions=[{"name": "x", "open": "09:00Z", "close": "17:00"}]),
        document(
            sessions=[
                {"name": "x", "open": "09:00", "close": "17:00", "execution_allowed": 1}
            ]
        ),
        document(holidays=[{"name": "impossible", "month": 2, "day": 30}]),
        document(holidays=[{"name": "custom", "rule": "custom"}]),
        document(
            overrides=[{"date": D.isoformat(), "action": "closure", "time": "12:00"}]
        ),
        document(
            overrides=[{"date": D.isoformat(), "action": "closure", "sessions": []}]
        ),
        document(provenance={"notes": "not a list"}),
        document(provenance={"published_at": "2027-01-01T12:00:00"}),
        document(weekmask={"monday": 1}),
        document(valid_from="not-a-date"),
        document(aliases="not-a-list"),
    ],
)
def test_schema_value_errors(data):
    with pytest.raises(ConfigurationSchemaError):
        c.validate_configuration(data)


def test_compile_time_context_and_cross_field_errors():
    cases = [
        document(weekmask={"monday": True}),
        document(policies={"missing_data": "mask"}),
        document(schedules=[]),
        document(
            overrides=[
                {"id": "dup", "date": D.isoformat()},
                {"id": "dup", "date": "2027-01-05"},
            ]
        ),
    ]
    for data in cases:
        with pytest.raises(ConfigurationSchemaError):
            c.compile_configuration(data)
    data = {"schema_version": "1.0", "calendar": {"id": "CUSTOM.MISSING"}}
    with pytest.raises(ConfigurationSchemaError):
        c.compile_configuration(data)


def test_resource_limits_cycles_and_python_objects_are_rejected():
    cycle = {}
    cycle["self"] = cycle
    for value in (
        cycle,
        {1: "bad key"},
        {"function": lambda: None},
        {"nan": float("inf")},
    ):
        with pytest.raises(ConfigurationSchemaError):
            c.parse_configuration(value)
    for limits in (
        c.ConfigurationLimits(max_nodes=3),
        c.ConfigurationLimits(max_depth=1),
        c.ConfigurationLimits(max_string_length=4),
        c.ConfigurationLimits(max_bytes=10),
    ):
        with pytest.raises(ConfigurationSchemaError):
            c.parse_configuration(document(), limits=limits)
    with pytest.raises(ConfigurationSchemaError):
        c.parse_configuration(
            {
                "schema_version": "1.0",
                "calendars": [calendar(), calendar(id="CUSTOM.B")],
            },
            limits=c.ConfigurationLimits(max_calendars=1),
        )
    with pytest.raises(ConfigurationSchemaError):
        c.ConfigurationLimits(max_depth=True)
    with pytest.raises(ConfigurationSchemaError):
        c.parse_configuration(document(), strict=1)
    with pytest.raises(ConfigurationSchemaError):
        c.parse_configuration(document(), limits={})
    with pytest.raises(ConfigurationSchemaError):
        c.parse_configuration(document(), format="json")
    with pytest.raises(ConfigurationSchemaError):
        c.parse_configuration("{}", format=1)
    with pytest.raises(ConfigurationSchemaError):
        c.parse_configuration("x" * 100, limits=c.ConfigurationLimits(max_bytes=10))


def test_yaml_safe_loader_duplicate_keys_tags_aliases_and_limits():
    pytest.importorskip("yaml")
    for text in (
        "!!python/object/apply:builtins.eval ['1+1']",
        "x: 1\nx: 2",
        "x: &a [1]\ny: *a",
        "true: value",
        "[unterminated",
    ):
        with pytest.raises(ConfigurationSchemaError):
            c.parse_configuration(text, format="yaml")
    with pytest.raises(ConfigurationSchemaError, match="YAML node/depth"):
        c.parse_configuration(
            "x: [1, 2, 3]", format="yaml", limits=c.ConfigurationLimits(max_nodes=3)
        )
    # Alias rejection also applies independently of anchor rejection.
    with pytest.raises(ConfigurationSchemaError, match="aliases"):
        c.parse_configuration("x: *missing", format="yaml")


def test_optional_yaml_absence_and_export_errors(monkeypatch):
    original = c.importlib.import_module

    def missing(name):
        if name == "yaml":
            raise ModuleNotFoundError("optional dependency absent")
        return original(name)

    monkeypatch.setattr(c.importlib, "import_module", missing)
    with pytest.raises(ConfigurationSchemaError, match="optional PyYAML"):
        c.parse_configuration("schema_version: '1.0'", format="yaml")
    with pytest.raises(ConfigurationSchemaError):
        c.export_configuration(document(), format="yaml")
    with pytest.raises(ConfigurationSchemaError):
        c.export_configuration(document(), format="unknown")
    with pytest.raises(ConfigurationSchemaError, match="null"):
        c.export_configuration(document(provenance={"authority": None}), format="toml")


def test_session_weekmask_mapping_and_direct_historical_queries():
    data = document(
        provenance={"published_at": PUB},
        sessions=[
            {
                "name": "mapped",
                "open": "08:00",
                "close": "17:00",
                "weekmask": calendar()["weekmask"],
            }
        ],
        overrides=[
            {
                "date": D.isoformat(),
                "action": "closure",
                "published_at": "2026-02-01T00:00:00+00:00",
            }
        ],
    )
    configured = c.compile_configuration(data)[0]
    instant = datetime.fromisoformat(PUB)
    assert not configured.is_business_day(D) and configured.is_business_day(
        D, as_of=instant
    )
    assert configured.is_holiday(D) and not configured.is_holiday(D, as_of=instant)
    assert configured.is_trading_day(D, as_of=instant)
    assert configured.session_for_date(D, as_of=instant) is not None
    assert configured.session_intervals(stamp(0), stamp(23), as_of=instant).intervals
    assert c.compile_configuration(
        document(type="settlement", provenance={"published_at": PUB})
    )[0].is_settlement_day(D, as_of=instant)
    with pytest.raises(HistoricalDataUnavailableError):
        configured.is_business_day(D, as_of=datetime(2025, 1, 1, tzinfo=UTC))
    with pytest.raises(HistoricalDataUnavailableError):
        c.compile_configuration(document())[0].is_business_day(D, as_of=instant)


def test_snapshot_inputs_are_revalidated_and_topological_inheritance_is_bounded():
    invalid = c.ConfigurationSnapshot(
        {"schema_version": "1.0", "calendar": dict(calendar(), python="eval('unsafe')")}
    )
    with pytest.raises(ConfigurationSchemaError, match="Unknown keys"):
        c.compile_configuration(invalid)
    registry = CalendarRegistry()
    with pytest.raises(ConfigurationSchemaError, match="Unknown keys"):
        c.load_configuration(invalid, registry=registry)
    assert not registry.list_calendars()
    records = [{"id": f"CUSTOM.N{i}", "extends": f"CUSTOM.N{i + 1}"} for i in range(35)]
    records.append({"id": "CUSTOM.N35", "timezone": "UTC"})
    with pytest.raises(ConfigurationSchemaError, match="inheritance depth"):
        c.compile_configuration(
            {"schema_version": "1.0", "calendars": list(reversed(records))}
        )

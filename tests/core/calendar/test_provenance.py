"""Source lineage, calculation explanations and data-only reproducible audit exports."""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction
from zoneinfo import ZoneInfo

import pytest

from commodex.core.calendar import provenance as p
from commodex.core.calendar import types as ct
from commodex.core.calendar.config import compile_configuration
from commodex.core.calendar.date_rules import (
    BusinessDayOffsetRule,
    FixedDayOfMonthRule,
    MonthOffsetRule,
    RuleContext,
    SequenceRule,
    evaluate_rule,
)
from commodex.core.calendar.enums import CalendarStatus as Status
from commodex.core.calendar.enums import VerificationStatus as Verification
from commodex.core.calendar.exceptions import (
    HistoricalDataUnavailableError,
    InvalidCalendarPayloadError,
    ReferenceDataIntegrityError,
)
from commodex.core.calendar.historical import HistoricalCalendar
from commodex.core.calendar.policies import RESEARCH, CalendarCalculator, shift_date
from commodex.core.calendar.registry import CalendarRegistry
from commodex.core.calendar.versioning import CalendarVersionHistory

DAY = date(2027, 1, 4)
PUB = datetime(2026, 11, 1, tzinfo=UTC)
ASOF = datetime(2026, 12, 5, tzinfo=UTC)


def source(**changes):
    values = {
        "source_id": "NOTICE.TEST",
        "source_name": "Synthetic market publisher",
        "source_url": "https://example.test/notices/2027",
        "document_title": "Synthetic contract calendar",
        "document_version": "2027.1",
        "document_section": "Trading dates",
        "published_at": PUB,
        "retrieved_at": PUB + timedelta(days=1),
        "effective_from": date(2027, 1, 1),
        "effective_to": date(2028, 1, 1),
        "verification_status": Verification.INDEPENDENTLY_VERIFIED,
        "status": Status.CONFIRMED,
    }
    values.update(changes)
    return p.CalendarProvenance(**values)


def result(value=True, **changes):
    values = {
        "calendar_id": "CUSTOM.AUDIT",
        "calendar_version": "1",
        "calculation_method": "is_business_day",
        "inputs": {"date": DAY},
        "parameters": {"weekmask": "1111100"},
        "provenance": [source()],
        "as_of": ASOF,
        "timezone": "UTC",
        "timezone_data_version": "fixture-tzdb-2026",
    }
    values.update(changes)
    return p.create_result(value, **values)


def configured():
    return compile_configuration(
        {
            "schema_version": "1.0",
            "calendar": {
                "id": "CUSTOM.AUDIT",
                "timezone": "UTC",
                "policies": {"mode": "research"},
                "provenance": {
                    "source": "Contract fixture",
                    "published_at": PUB.isoformat(),
                },
                "sessions": [{"name": "regular", "open": "09:00", "close": "17:00"}],
            },
        }
    )[0]


def test_rich_provenance_is_the_canonical_type_and_preserves_legacy_sources():
    assert p.CalendarProvenance is ct.CalendarProvenance
    assert p.CalendarResult is ct.CalendarResult
    rich = source()
    assert (
        rich.source_id == "NOTICE.TEST"
        and rich.source_name == "Synthetic market publisher"
    )
    assert rich.source == rich.source_url
    assert rich.source_version == rich.document_version == "2027.1"
    assert rich.published_at.value == PUB and rich.retrieved_at == PUB + timedelta(
        days=1
    )
    legacy = ct.CalendarProvenance(
        "Legacy rulebook", source_version="v1", published_at=ct.UTCTimestamp(PUB)
    )
    assert legacy.source_name == "Legacy rulebook" and legacy.document_version == "v1"
    assert legacy.source_id.startswith("source:")
    assert legacy.source_id == ct.CalendarProvenance("Legacy rulebook").source_id
    assert (
        ct.CalendarProvenance("https://example.test/notice").source_url
        == "https://example.test/notice"
    )
    explicit = source(
        source="Underlying dataset",
        source_version="dataset-v2",
        document_version="edition-1",
    )
    assert (
        explicit.source_version == "dataset-v2"
        and explicit.document_version == "edition-1"
    )
    with pytest.raises(FrozenInstanceError):
        rich.document_title = "changed"


def test_content_checksums_do_not_upgrade_verification_or_normalise_source_bytes():
    original = source(verification_status=Verification.UNVERIFIED)
    hashed = p.with_content_hash(original, b"notice\r\n")
    assert hashed.content_hash == hashed.checksum
    assert hashed.verification_status == Verification.UNVERIFIED
    assert original.content_hash is None
    assert p.verify_source_content(hashed, "notice\r\n")
    with pytest.raises(ReferenceDataIntegrityError):
        p.verify_source_content(hashed, "notice\n")
    with pytest.raises(ReferenceDataIntegrityError):
        p.verify_source_content(original, "notice")
    with pytest.raises(TypeError):
        p.with_content_hash(original, 1)
    with pytest.raises(TypeError):
        p.with_content_hash(None, "notice")
    with pytest.raises(ReferenceDataIntegrityError):
        p.merge_provenance([hashed, p.with_content_hash(original, "different")])
    assert p.merge_provenance([original, original]) == (original,)
    assert (
        len(
            p.merge_provenance(
                [hashed, replace(hashed, retrieved_at=PUB + timedelta(days=2))]
            )
        )
        == 2
    )


def test_trace_and_result_are_detached_immutable_and_content_addressed():
    inputs, output = {"dates": [DAY]}, {"eligible": [True]}
    step = p.CalculationStep(
        0, "eligibility", inputs=inputs, output=output, source_ids=[source().source_id]
    )
    recorded = result(output, calculation_trace=[step])
    checksum = recorded.result_hash
    inputs["dates"].append(date(2027, 1, 5))
    output["eligible"].append(False)
    assert recorded.calculation_trace[0].inputs["dates"] == (DAY,)
    assert recorded.value["eligible"] == (True,)
    assert recorded.result_hash == checksum and p.verify_result_integrity(
        recorded, checksum
    )
    with pytest.raises(TypeError):
        recorded.value["eligible"] = ()
    with pytest.raises(FrozenInstanceError):
        recorded.calculation_trace = ()
    with pytest.raises(ReferenceDataIntegrityError):
        p.verify_result_integrity(recorded, "wrong")
    object.__setattr__(recorded.calculation_trace[0], "content_hash", "0" * 64)
    with pytest.raises(ReferenceDataIntegrityError, match="step"):
        p.verify_result_integrity(recorded)


def test_projection_flags_cannot_hide_unconfirmed_sources_or_future_publications():
    projected = result(provenance=[source(status=Status.PROJECTED)], is_projected=False)
    assert projected.is_projected
    assert not result().is_projected
    with pytest.raises(HistoricalDataUnavailableError):
        result(provenance=[source(published_at=ASOF + timedelta(days=1))])
    with pytest.raises(TypeError):
        result(is_projected=1)


def test_legacy_calendar_result_query_constructor_and_json_roundtrip():
    query = ct.CalendarQuery("CUSTOM.AUDIT", "business_days", target_date=DAY)
    legacy = ct.CalendarResult(
        [DAY],
        query,
        "CUSTOM.AUDIT",
        "1",
        "legacy-definition",
        "UTC",
        ct.UTCTimestamp(ASOF),
    )
    assert legacy.calculation_method == "business_days" and legacy.value == (DAY,)
    assert p.result_from_json(legacy.to_json()) == legacy


@pytest.mark.parametrize(
    "value",
    [
        True,
        4,
        "date",
        1.25,
        Decimal("1.2300"),
        Fraction(2, 3),
        DAY,
        time(9, 30),
        ASOF,
        timedelta(microseconds=7),
        b"\x00notice",
        frozenset({"A", "B"}),
        {"amount": Decimal("2.50"), "when": [DAY, ASOF]},
        ZoneInfo("UTC"),
        Status.CONFIRMED,
        ct.DateRange(DAY, date(2027, 1, 5)),
        ct.TimeInterval(
            ct.UTCTimestamp(ASOF), ct.UTCTimestamp(ASOF + timedelta(hours=1))
        ),
    ],
)
def test_safe_audit_value_roundtrips_and_stable_hashes(value):
    original = result(value)
    restored = p.result_from_dict(original.to_dict())
    assert p.result_to_json(restored) == original.to_json()
    assert restored.result_hash == original.result_hash
    assert p.verify_result_integrity(restored)


def test_policy_calculator_audits_actual_reads_and_scoped_amendments():
    registry = CalendarRegistry()
    calendar = configured()
    registry.register_calendar(calendar)
    close = ct.CalendarOverride(
        DAY, "Global closure", published_at=ct.UTCTimestamp(PUB)
    )
    open_again = ct.CalendarOverride(
        DAY,
        "Desk reopening",
        override_type="reopening",
        published_at=ct.UTCTimestamp(PUB),
    )
    registry.register_override("CUSTOM.AUDIT", close, override_id="GLOBAL")
    registry.register_override("CUSTOM.AUDIT", open_again, desk="A", override_id="DESK")
    # A future notice must not be disclosed in an earlier audit, including as rejected.
    future = ct.CalendarOverride(
        DAY, "Future notice", published_at=ct.UTCTimestamp(ASOF + timedelta(days=1))
    )
    registry.register_override("CUSTOM.AUDIT", future, override_id="FUTURE")
    calculator = CalendarCalculator(registry, RESEARCH)
    audited = calculator.calculate_audited(
        "CUSTOM.AUDIT", DAY, version="1", as_of=ASOF, desk="A"
    )
    assert isinstance(audited, p.CalendarResult) and audited.value
    assert audited.policy_hash and audited.registry_hash and audited.definition_hash
    assert any(
        step.method == "calendar_read.is_business_day"
        for step in audited.calculation_trace
    )
    decisions = {
        step.parameters["amendment_id"]: step.status
        for step in audited.calculation_trace
        if step.method == "override_selection"
    }
    assert decisions == {"GLOBAL": "rejected", "DESK": "applied"}
    assert "FUTURE" not in audited.to_json()
    counted = calculator.calculate_audited(
        "CUSTOM.AUDIT", DAY, operation="add_business_days", offset=2, as_of=ASOF
    )
    assert (
        len(
            [
                step
                for step in counted.calculation_trace
                if step.method == "calendar_read.is_business_day"
            ]
        )
        >= 2
    )
    assert p.verify_result_integrity(counted)
    with pytest.raises(ValueError):
        calculator.calculate_audited(
            "CUSTOM.AUDIT",
            DAY,
            operation="add_business_days",
            offset=5,
            as_of=ASOF,
            max_trace_steps=1,
        )
    raw = calculator.calculate("CUSTOM.AUDIT", DAY, as_of=ASOF)
    converted = raw.to_calendar_result(calculation_method="is_business_day")
    assert converted.value == raw.value and converted.is_projected
    with pytest.raises(ValueError):
        shift_date(DAY, 1).to_calendar_result(calculation_method="shift_date")


def test_declarative_rules_preserve_calculation_order_and_parameters():
    rule = SequenceRule(
        (MonthOffsetRule(-1), FixedDayOfMonthRule(25), BusinessDayOffsetRule(-3))
    )
    native = evaluate_rule(
        rule,
        date(2027, 3, 1),
        context=RuleContext(as_of=ct.UTCTimestamp(ASOF)),
        return_result=True,
    )
    audited = p.from_rule_result(
        native, calendar_id="CUSTOM.AUDIT", calendar_version="1", provenance=[source()]
    )
    assert audited.value == date(2027, 2, 22)
    assert len(audited.calculation_trace) == len(native.trace) + 1
    assert audited.calculation_trace[0].parameters["definition"] == native.definition
    assert [step.index for step in audited.calculation_trace] == list(
        range(len(native.trace) + 1)
    )
    assert p.result_from_json(audited.to_json()).value == audited.value


def test_historical_audit_records_both_axes_and_known_applied_rejected_amendments():
    calendar = ct.CalendarDefinition(
        "CUSTOM.AUDIT",
        "Audit fixture",
        ct.CalendarType.BUSINESS,
        "UTC",
        weekmask=ct.WeekMask.MON_FRI,
        provenance=source(),
        valid_from=date(2027, 1, 1),
        holiday_rules=(),
        session_templates=(),
        overrides=(),
        valid_to=None,
        version="1",
    )
    close = ct.CalendarOverride(
        DAY, "CLOSE", published_at=ct.UTCTimestamp(PUB), amendment_version="0"
    )
    opening = ct.CalendarOverride(
        DAY,
        "DESK",
        override_type="reopening",
        published_at=ct.UTCTimestamp(PUB + timedelta(days=1)),
        amendment_version="1",
    )
    future = ct.CalendarOverride(
        DAY,
        "FUTURE",
        published_at=ct.UTCTimestamp(ASOF + timedelta(days=1)),
        amendment_version="2",
    )
    calendar = replace(calendar, overrides=(close, opening, future))
    ledger = CalendarVersionHistory(calendar.calendar_id).append_version(
        calendar, recorded_at=PUB + timedelta(days=3), published_at=PUB
    )
    public = HistoricalCalendar(ledger, as_of=ASOF)
    public_audit = p.from_historical_reconstruction(
        public,
        public.is_business_day(DAY),
        effective_date=DAY,
        calculation_method="is_business_day",
    )
    assert public_audit.calculation_trace[0].parameters["recorded_as_of"] is None
    reconstruction = HistoricalCalendar(
        ledger, as_of=ASOF, recorded_as_of=ASOF + timedelta(days=1)
    )
    audited = p.from_historical_reconstruction(
        reconstruction,
        reconstruction.is_business_day(DAY),
        effective_date=DAY,
        calculation_method="is_business_day",
    )
    historical = audited.calculation_trace[0]
    assert historical.parameters["recorded_as_of"] == ASOF + timedelta(days=1)
    assert historical.parameters["published_as_of"] == ASOF
    assert "hindsight/backfill" in audited.warnings[0]
    statuses = {
        step.parameters["amendment_id"]: step.status
        for step in audited.calculation_trace
        if step.method == "historical_override"
    }
    assert statuses == {"CLOSE": "rejected", "DESK": "applied"}
    assert "FUTURE" not in audited.to_json()
    assert p.verify_result_integrity(audited)
    assert p.result_from_json(audited.to_json()) == audited
    early = HistoricalCalendar(ledger, as_of=PUB, recorded_as_of=ASOF)
    assert not early.is_business_day(DAY)
    early_audit = p.from_historical_reconstruction(
        early, False, effective_date=DAY, calculation_method="is_business_day"
    )
    assert {
        step.parameters["amendment_id"]
        for step in early_audit.calculation_trace
        if step.method == "historical_override"
    } == {"CLOSE"}
    with pytest.raises(HistoricalDataUnavailableError):
        HistoricalCalendar(ledger, as_of=ASOF, recorded_as_of=PUB).is_business_day(DAY)


def test_timezone_database_attribution_is_an_observation_not_verification():
    record = p.timezone_provenance("UTC", version="fixture-2026", retrieved_at=ASOF)
    assert (
        record.document_version == "fixture-2026" and record.document_section == "UTC"
    )
    assert (
        record.verification_status == Verification.UNVERIFIED
        and record.source_url is None
    )
    captured = p.timezone_provenance("UTC")
    assert captured.source_id == "TZDB.INSTALLED"
    assert captured.document_version is None or captured.document_version


@pytest.mark.parametrize(
    "changes,error",
    [
        ({"source_id": ""}, ValueError),
        ({"source_name": ""}, ValueError),
        ({"effective_from": DAY, "effective_to": DAY}, ValueError),
        ({"published_at": datetime(2026, 11, 1)}, ValueError),
        ({"retrieved_at": datetime(2026, 11, 1)}, ValueError),
        ({"content_hash": "not-sha256"}, ValueError),
        ({"content_hash": "0" * 64, "checksum": "1" * 64}, ValueError),
    ],
)
def test_invalid_source_metadata(changes, error):
    with pytest.raises(error):
        source(**changes)


def test_rejected_audit_values_traces_and_recursive_data():
    cycle = []
    cycle.append(cycle)
    for value in (
        cycle,
        {1: "nonstring"},
        object(),
        lambda: None,
        float("nan"),
        Decimal("sNaN"),
    ):
        with pytest.raises((ValueError, TypeError)):
            result(value)
    for step in (
        lambda: p.CalculationStep(True, "invalid"),
        lambda: p.CalculationStep(0, "valid", status="unknown"),
        lambda: p.CalculationStep(0, "valid", inputs=[]),
        lambda: p.CalculationStep(0, "valid", source_ids="bad"),
    ):
        with pytest.raises((ValueError, TypeError)):
            step()
    with pytest.raises(ValueError):
        result(calculation_trace=[p.CalculationStep(2, "gap")])
    with pytest.raises(ValueError):
        result(
            calculation_trace=[
                p.CalculationStep(0, "unknown source", source_ids=["missing"])
            ]
        )
    with pytest.raises(TypeError):
        p.merge_provenance("source")
    with pytest.raises(TypeError):
        p.merge_provenance(["source"])


def test_corrupted_unknown_or_executable_serialisation_is_rejected():
    original = result()
    corrupted = original.to_dict()
    corrupted["value"] = False
    with pytest.raises(ReferenceDataIntegrityError):
        p.result_from_dict(corrupted)
    for payload in (
        {"schema_version": "99"},
        {"schema_version": "1.0", "unknown": 1},
        {"schema_version": "1.0"},
        [],
    ):
        with pytest.raises(InvalidCalendarPayloadError):
            p.result_from_dict(payload)
    for replacement in (
        {"type": "record", "name": "os.system", "fields": {}},
        {"type": "enum", "name": "__import__", "value": "os"},
        {"type": "mapping", "items": []},
        {"type": "tuple", "items": "bad"},
        {"type": "date", "value": "2027-01-04", "execute": "code"},
    ):
        document = original.to_dict()
        document["value"] = replacement
        with pytest.raises(InvalidCalendarPayloadError):
            p.result_from_dict(document)
    for text in (
        '{"schema_version":"1.0","schema_version":"1.0"}',
        "{",
        "NaN",
        "[" * 1100 + "]" * 1100,
        b"{}",
    ):
        with pytest.raises(InvalidCalendarPayloadError):
            p.result_from_json(text)


def test_adapter_type_errors_and_integrity_checks():
    with pytest.raises(TypeError):
        p.from_policy_result(None, calculation_method="invalid")
    with pytest.raises(TypeError):
        p.from_rule_result(None, calendar_id="CUSTOM.AUDIT", calendar_version="1")
    with pytest.raises(TypeError):
        p.from_historical_reconstruction(None, True, calculation_method="invalid")
    with pytest.raises(TypeError):
        p.verify_result_integrity(None)
    value = result()
    object.__setattr__(value, "value", False)
    with pytest.raises(ReferenceDataIntegrityError):
        p.verify_result_integrity(value)


def test_configuration_preserves_document_citations_without_self_certification():
    document = {
        "schema_version": "1.0",
        "calendar": {
            "id": "CUSTOM.DOCUMENTED",
            "timezone": "UTC",
            "policies": {"mode": "research"},
            "provenance": {
                "source_id": "PUBLISHER.NOTICE",
                "source_name": "Publisher",
                "source_url": "https://example.test/notice",
                "document_title": "Contract specification",
                "document_version": "2027",
                "document_section": "Settlement dates",
                "published_at": PUB.isoformat(),
                "retrieved_at": ASOF.isoformat(),
                "effective_from": "2027-01-01",
                "effective_to": "2028-01-01",
                "content_hash": "0" * 64,
            },
        },
    }
    compiled = compile_configuration(document)[0]
    assert compiled.provenance.source_name == "Publisher"
    assert compiled.provenance.document_section == "Settlement dates"
    assert compiled.provenance.retrieved_at == ASOF
    assert compiled.provenance.verification_status == Verification.UNVERIFIED
    audited = compiled.calculate(DAY, as_of=ASOF, audit=True)
    assert audited.provenance[0].source_id == "PUBLISHER.NOTICE"
    assert audited.is_projected and p.verify_result_integrity(audited)


def test_legacy_query_parameters_are_deeply_detached_and_asof_is_consistent():
    dates = [DAY]
    query = ct.CalendarQuery(
        "CUSTOM.AUDIT",
        "business_days",
        as_of=ct.UTCTimestamp(ASOF),
        parameters={"dates": dates},
    )
    audited = ct.CalendarResult(True, query, "CUSTOM.AUDIT", "1", "definition", "UTC")
    dates.append(date(2027, 1, 5))
    assert audited.query.parameters["dates"] == (DAY,) and audited.as_of.value == ASOF
    with pytest.raises(ValueError, match="contexts disagree"):
        ct.CalendarResult(
            True,
            query,
            "CUSTOM.AUDIT",
            "1",
            "definition",
            "UTC",
            as_of=ASOF + timedelta(days=1),
        )
    assert p.result_from_json(audited.to_json()) == audited


def test_explicit_unknown_source_versions_remain_unknown_when_copying():
    original = source()
    assert original.source_version == original.document_version == "2027.1"
    cleared = replace(original, source_version=None)
    assert cleared.source_version is None and cleared.document_version == "2027.1"
    explicit = p.CalendarProvenance(
        source_name="Reference", source_version=None, document_version="edition-1"
    )
    assert explicit.source_version is None and explicit.document_version == "edition-1"
    recorded = result(provenance=[cleared])
    assert p.result_from_json(recorded.to_json()).provenance[0].source_version is None

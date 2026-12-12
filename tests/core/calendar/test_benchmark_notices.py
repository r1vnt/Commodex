"""Offline benchmark/correction/notice regression tests using shared ledger semantics."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime
from hashlib import sha256

import pytest

from commodex.core.calendar.adapters.exchange_notices import (
    ExchangeNoticeAdapter,
    ExchangeNoticeType,
)
from commodex.core.calendar.benchmark_calendars.correction_schedules import (
    CorrectionSchedule,
)
from commodex.core.calendar.benchmark_calendars.registry import BenchmarkRegistry
from commodex.core.calendar.exceptions import (
    ConflictingOverrideError,
    HistoricalDataUnavailableError,
    ReferenceDataIntegrityError,
)
from commodex.core.calendar.reference import (
    NoticeAudit,
    ReferenceLedger,
    ReferenceRecord,
    ReferenceSource,
    load_reference_records,
)
from commodex.core.calendar.serialisation import dumps, loads
from commodex.core.calendar.types import UTCTimestamp

DAY = date(2027, 1, 1)
SOURCE = ReferenceSource("synthetic", "Example", "Synthetic timing fixture")


def ts(day, hour=0):
    return UTCTimestamp(datetime(2027, 1, day, hour, tzinfo=UTC))


def record(
    identity="base", entity="BENCH", category="benchmark", payload=None, **options
):
    defaults = {
        "record_id": identity,
        "entity_id": entity,
        "category": category,
        "version": identity,
        "version_basis": "assessment_date",
        "valid_from": DAY,
        "valid_to": None,
        "published_at": ts(1),
        "recorded_at": ts(1),
        "source": SOURCE,
        "payload": payload or {},
        "confirmation_status": "confirmed",
        "verification_status": "unverified",
    }
    return ReferenceRecord(**(defaults | options))


def registry():
    return BenchmarkRegistry().register(
        record(
            payload={
                "provider_id": "EXAMPLE",
                "assessment_timezone": "UTC",
                "assessment_calendar_id": "CAL",
                "publication_schedule_id": "PUB",
                "correction_schedule_id": "CORR",
            }
        ),
        record(
            "cal", "CAL", "assessment", {"timezone": "UTC", "weekdays": [0, 1, 2, 3, 4]}
        ),
        record(
            "pub",
            "PUB",
            "publication",
            {"timezone": "UTC", "local_time": "16:30", "lag_days": 0},
        ),
        record(
            "corr",
            "CORR",
            "correction",
            {"timezone": "UTC", "window_start": "16:30", "deadline": "18:00"},
        ),
        record("alias", "EXAMPLE.ALIAS", "benchmark_alias", {"benchmark_id": "BENCH"}),
    )


def publication(
    identity, number, *, supersedes=(), published=1, recorded=1, value=None
):
    payload = {
        "publication_id": identity,
        "assessment_date": DAY.isoformat(),
        "original_publication_at": ts(1, 12).isoformat(),
        "publication_at": ts(published, 12).isoformat(),
        "effective_at": ts(1, 12).isoformat(),
        "revision_number": number,
        "window_start": ts(1, 12).isoformat(),
        "correction_deadline": ts(4, 12).isoformat(),
    }
    payload.update(value or {})
    return record(
        identity,
        "ASSESSMENT",
        "assessment_publication",
        payload,
        published_at=ts(published, 12),
        recorded_at=ts(recorded, 13),
        supersedes=supersedes,
        targets={"assessment_date": DAY.isoformat()},
    )


def corrections():
    return CorrectionSchedule(
        ReferenceLedger(
            (
                publication("original", 0),
                publication(
                    "revision", 1, supersedes=("original",), published=2, recorded=3
                ),
            )
        ),
        "ASSESSMENT",
    )


def test_registry_separate_components_alias_effectivity_and_immutable_snapshots():
    old = registry()
    current = old.register(
        record(
            "v2",
            payload={
                "provider_id": "EXAMPLE",
                "assessment_timezone": "Europe/London",
                "assessment_calendar_id": "CAL",
                "publication_schedule_id": "PUB",
                "correction_schedule_id": "CORR",
            },
            published_at=ts(2),
            recorded_at=ts(3),
            supersedes=("base",),
        )
    )
    query = {"on_date": DAY, "as_of": ts(2, 23)}
    assert current.get("EXAMPLE.ALIAS", **query).records[0].record_id == "v2"
    assert (
        current.get("BENCH", knowledge="system", **query).records[0].record_id == "base"
    )
    assert old.get("BENCH", **query).records[0].record_id == "base"
    assert current.get_assessment_calendar("BENCH", **query).entity_id == "CAL"
    assert current.get_publication_calendar("BENCH", **query).entity_id == "PUB"
    assert current.get_correction_schedule("BENCH", **query).entity_id == "CORR"
    assert current.contains("BENCH", **query)
    assert not current.contains("UNKNOWN", **query)
    assert current.list_benchmarks() == ("BENCH",)
    assert current.list_providers() == ("EXAMPLE",)
    with pytest.raises(FrozenInstanceError):
        current.ledger = ReferenceLedger()
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert (
            list(
                pool.map(
                    lambda _: current.get("BENCH", **query).records[0].record_id,
                    range(30),
                )
            )
            == ["v2"] * 30
        )
    with pytest.raises(TypeError):
        current.get("BENCH", **query).value["provider_id"] = "mutated"


def test_registry_rejects_conflicts_alias_chains_unknown_fields_and_invalid_clocks():
    original = registry()
    conflict = original.register(
        record(
            "conflict",
            payload={
                "provider_id": "OTHER",
                "assessment_timezone": "UTC",
                "assessment_calendar_id": "CAL",
                "publication_schedule_id": "PUB",
                "correction_schedule_id": "CORR",
            },
        )
    )
    with pytest.raises(ConflictingOverrideError):
        conflict.get("BENCH", on_date=DAY, as_of=ts(2))
    chained = original.register(
        record("chain", "CHAIN", "benchmark_alias", {"benchmark_id": "EXAMPLE.ALIAS"})
    )
    with pytest.raises(ValueError, match="canonical"):
        chained.resolve_alias("CHAIN", on_date=DAY, as_of=ts(2))
    for category, payload in (
        ("publication", {"local_time": "16:00+01:00"}),
        ("correction", {"price": "42"}),
        ("assessment", {"weekdays": [True]}),
    ):
        with pytest.raises((ValueError, TypeError)):
            BenchmarkRegistry().register(record(category=category, payload=payload))
    future = original.register(
        record(
            "future",
            "FUTURE",
            "benchmark_alias",
            {"benchmark_id": "BENCH"},
            valid_from=date(2027, 2, 1),
        )
    )
    with pytest.raises(HistoricalDataUnavailableError):
        future.resolve_alias("FUTURE", on_date=DAY, as_of=ts(2))


def test_corrections_keep_publication_effectivity_ingestion_and_history_separate():
    schedule = corrections()
    assert schedule.get_original_publication(DAY, as_of=ts(4)).record_id == "original"
    assert (
        schedule.get_publication_as_of(DAY, as_of=ts(2, 11)).value["publication_id"]
        == "original"
    )
    assert (
        schedule.get_publication_as_of(DAY, as_of=ts(2, 12)).value["publication_id"]
        == "revision"
    )
    assert (
        schedule.get_publication_as_of(DAY, as_of=ts(2, 23), knowledge="system").value[
            "publication_id"
        ]
        == "original"
    )
    assert (
        schedule.get_latest_publication(DAY, as_of=ts(4)).value["publication_id"]
        == "revision"
    )
    assert len(schedule.get_revision_history(DAY, as_of=ts(2, 11))) == 1
    assert (
        len(schedule.get_revision_history(DAY, as_of=ts(4), recorded_as_of=ts(2))) == 1
    )
    assert len(schedule.get_revision_history(DAY, as_of=ts(4))) == 2
    assert schedule.is_correction_window_open(DAY, at=ts(1, 12), as_of=ts(4))
    assert not schedule.is_correction_window_open(DAY, at=ts(4, 12), as_of=ts(4))
    assert schedule.get_correction_deadline(DAY, as_of=ts(4)) == ts(4, 12)


def test_correction_conflicts_and_data_only_validation():
    sched = corrections().append(
        publication(
            "rival",
            1,
            supersedes=("original",),
            published=2,
            recorded=3,
            value={"reason": "Different correction"},
        )
    )
    with pytest.raises(ConflictingOverrideError):
        sched.get_latest_publication(DAY, as_of=ts(4))
    for bad in (
        publication("priced", 0, value={"price": "42"}),
        publication("wrong-sequence", 3, supersedes=("original",), published=2),
    ):
        with pytest.raises(ValueError):
            corrections().append(bad)


def notice_bytes(**updates):
    row = {
        "record_id": "notice-patch",
        "entity_id": "SESSION",
        "category": "session",
        "version": "2",
        "version_basis": "session_date",
        "valid_from": "2027-01-01",
        "valid_to": "2027-01-02",
        "published_at": ts(2).isoformat(),
        "recorded_at": ts(2).isoformat(),
        "source": {
            "source_id": "EXAMPLE",
            "issuer": "Example",
            "document": "Synthetic notice",
        },
        "payload": {"close_local": "12:00"},
        "confirmation_status": "confirmed",
        "verification_status": "unverified",
        "role": "override",
        "targets": {"exchange_id": "VENUE", "session_date": "2027-01-01"},
    }
    row.update(updates)
    return json.dumps(
        {
            "schema_version": "1.0",
            "notice_id": "NOTICE",
            "exchange_id": "VENUE",
            "notice_type": "early_closure",
            "source_url": "https://example.invalid/notice",
            "records": [row],
        }
    ).encode()


def test_notice_source_hash_review_public_and_system_replay_and_atomic_patches():
    raw = notice_bytes()
    notice = ExchangeNoticeAdapter().parse(raw, retrieved_at=ts(3))
    assert notice.document_hash == sha256(raw).hexdigest()
    assert notice.amendments[0].published_at == ts(2)
    assert notice.retrieved_at == ts(3)
    assert notice.amendments[0].verification_status == "unverified"
    base = record(
        "session",
        "SESSION",
        "session",
        {"open_local": "08:00", "close_local": "17:00"},
        version_basis="session_date",
    )
    original = ReferenceLedger((base,))
    with pytest.raises(ValueError, match="review"):
        notice.apply(original)
    reviewed = notice.review("tester", reviewed_at=ts(4))
    ledger = reviewed.apply(original)
    query = {
        "applicability": {"session_date": DAY},
        "targets": {"exchange_id": "VENUE", "session_date": DAY.isoformat()},
    }
    assert ledger.lookup("SESSION", as_of=ts(2), **query).value == {
        "open_local": "08:00",
        "close_local": "12:00",
    }
    assert (
        ledger.lookup("SESSION", as_of=ts(3), knowledge="system", **query).value[
            "close_local"
        ]
        == "17:00"
    )
    assert (
        ledger.lookup("SESSION", as_of=ts(4), knowledge="system", **query).value[
            "close_local"
        ]
        == "12:00"
    )
    assert original.records == (base,)
    with pytest.raises(ValueError, match="Duplicate"):
        reviewed.apply(ledger)
    rival = replace(
        notice.amendments[0], record_id="rival", payload={"close_local": "13:00"}
    )
    conflicting = ledger.append(rival)
    with pytest.raises(ConflictingOverrideError):
        conflicting.lookup("SESSION", as_of=ts(5), **query)


@pytest.mark.parametrize(
    "updates",
    [
        {"targets": {"exchange_id": "OTHER", "session_date": "2027-01-01"}},
        {"targets": {"exchange_id": "VENUE"}},
        {"payload": {"close_local": "12:00+00:00"}},
        {"payload": {"code": "__import__('os').system('bad')"}},
        {"verification_status": "official_reference_verified"},
        {"category": "expiry"},
        {"role": "base"},
        {"payload": {"close_local": "25:00"}},
    ],
)
def test_notice_rejects_unsupported_or_unsafe_records(updates):
    with pytest.raises((ValueError, TypeError)):
        ExchangeNoticeAdapter().parse(notice_bytes(**updates), retrieved_at=ts(3))


def test_notice_parser_rejects_nonjson_duplicate_keys_oversize_and_false_review():
    adapter = ExchangeNoticeAdapter()
    for raw in (b"__import__('os')", b'{"x":1,"x":2}', b'{"x":NaN}', b"\xff"):
        with pytest.raises((ValueError, UnicodeError)):
            adapter.parse(raw, retrieved_at=ts(3))
    with pytest.raises(ValueError):
        adapter.parse(notice_bytes(), retrieved_at=ts(3), max_bytes=5)
    notice = adapter.parse(notice_bytes(), retrieved_at=ts(3))
    with pytest.raises(ValueError):
        notice.review("", reviewed_at=ts(4))
    with pytest.raises(ValueError):
        notice.review("tester", reviewed_at=ts(2))


@pytest.mark.parametrize(
    "kind, category, basis, targets, payload",
    [
        (
            "holiday_amendment",
            "national_holiday",
            "calendar_date",
            {"calendar_id": "CAL", "date": "2027-01-01"},
            {"is_business_day": False},
        ),
        (
            "early_closure",
            "session",
            "session_date",
            {"session_date": "2027-01-01"},
            {"close_local": "12:00"},
        ),
        (
            "late_opening",
            "session",
            "session_date",
            {"session_date": "2027-01-01"},
            {"open_local": "10:00"},
        ),
        (
            "emergency_closure",
            "session",
            "session_date",
            {"session_date": "2027-01-01"},
            {"closed": True},
        ),
        (
            "session_amendment",
            "session",
            "session_date",
            {"session_date": "2027-01-01"},
            {"open_day_offset": -1, "close_day_offset": 0},
        ),
        (
            "expiry_amendment",
            "expiry",
            "contract_month",
            {"contract_id": "X.JAN27"},
            {"expiry_date": "2026-12-31"},
        ),
        (
            "delivery_amendment",
            "delivery",
            "delivery_date",
            {"contract_id": "X.JAN27"},
            {"delivery_start": "2027-01-01", "delivery_end": "2027-02-01"},
        ),
        (
            "prompt_substitution",
            "prompt",
            "contract_month",
            {"contract_id": "X.JAN27"},
            {"prompt_date": "2027-01-02"},
        ),
        (
            "settlement_amendment",
            "settlement",
            "contract_month",
            {"contract_id": "X.JAN27"},
            {"due_date": "2027-02-01"},
        ),
        (
            "regulatory_amendment",
            "regulatory",
            "calendar_date",
            {"scheme_id": "SCHEME", "event_id": "SURRENDER"},
            {"event_date": "2027-04-01"},
        ),
        (
            "product_launch",
            "product",
            "calendar_date",
            {"product_id": "X"},
            {"status": "active"},
        ),
        (
            "product_delisting",
            "product",
            "calendar_date",
            {"product_id": "X"},
            {"status": "delisted"},
        ),
    ],
)
def test_supported_structured_notice_types(kind, category, basis, targets, payload):
    data = json.loads(
        notice_bytes(
            category=category,
            version_basis=basis,
            targets={"exchange_id": "VENUE", **targets},
            payload=payload,
        )
    )
    data["notice_type"] = kind
    parsed = ExchangeNoticeAdapter().parse(
        json.dumps(data).encode(), retrieved_at=ts(3)
    )
    assert parsed.notice_type == ExchangeNoticeType(kind)
    assert parsed.amendments[0].payload == payload


def test_publication_exact_targets_and_no_future_assessment_leakage():
    schedule = corrections()
    with pytest.raises(HistoricalDataUnavailableError):
        schedule.get_latest_publication(date(2027, 1, 2), as_of=ts(4))
    bad = replace(publication("bad", 0), targets={})
    with pytest.raises(ValueError, match="exact assessment_date"):
        CorrectionSchedule(ReferenceLedger((bad,)), "ASSESSMENT")


def test_registry_withdrawal_is_append_only_and_historical_alias_still_resolves():
    original = registry()
    base = original.ledger.records[0]
    withdrawal = replace(
        base,
        record_id="withdrawal",
        version="withdrawn",
        confirmation_status="withdrawn",
        supersedes=(base.record_id,),
        published_at=ts(2),
        recorded_at=ts(3),
    )
    withdrawn = original.unregister(withdrawal)
    assert original.contains("BENCH", on_date=DAY, as_of=ts(4))
    assert withdrawn.contains("EXAMPLE.ALIAS", on_date=DAY, as_of=ts(1))
    assert not withdrawn.contains("BENCH", on_date=DAY, as_of=ts(4))
    assert withdrawn.contains("BENCH", on_date=DAY, as_of=ts(2), knowledge="system")
    with pytest.raises(ValueError, match="withdrawal"):
        original.unregister(base)


@pytest.mark.parametrize(
    "record_url",
    [None, "https://example.invalid/notice", "https://example.invalid/original-rule"],
)
def test_applied_notice_retains_source_bytes_review_urls_and_cutoffs_after_json(
    record_url,
):
    data = json.loads(notice_bytes())
    data["records"][0]["source"]["url"] = record_url
    raw = json.dumps(data).encode()
    notice = (
        ExchangeNoticeAdapter()
        .parse(raw, retrieved_at=ts(3))
        .review("auditor", reviewed_at=ts(4))
    )
    ledger = notice.apply(ReferenceLedger())
    amendment = ledger.records[0]
    audit = amendment.notice_audit
    assert audit == NoticeAudit(
        "NOTICE",
        "VENUE",
        "early_closure",
        sha256(raw).hexdigest(),
        data["source_url"],
        record_url,
        ts(3),
        "auditor",
        ts(4),
    )
    assert amendment.source.url == record_url
    assert amendment.published_at == ts(2)
    assert audit.retrieved_at == ts(3)
    assert audit.reviewed_at == amendment.recorded_at == ts(4)
    assert amendment.verification_status == "unverified"
    restored = loads(dumps(ledger))
    assert restored == ledger
    assert restored.records[0].notice_audit == audit
    assert restored.registry_hash() == ledger.registry_hash()
    assert restored.verify_integrity()
    object.__setattr__(restored.records[0].notice_audit, "reviewed_by", "forged")
    with pytest.raises(ReferenceDataIntegrityError):
        restored.verify_integrity()
    assert (
        replace(
            amendment, notice_audit=replace(audit, reviewed_by="another-reviewer")
        ).content_hash
        != amendment.content_hash
    )
    assert replace(amendment, notice_audit=None).content_hash != amendment.content_hash
    with pytest.raises(FrozenInstanceError):
        audit.reviewed_by = "changed"
    with pytest.raises(ValueError, match="source URL"):
        replace(
            amendment,
            source=replace(amendment.source, url="https://example.invalid/different"),
        )


@pytest.mark.parametrize(
    "publication,zone", [(None, None), ("2027-01-02", "Europe/London")]
)
def test_notice_audit_preserves_unknown_and_date_only_publication(publication, zone):
    raw = notice_bytes(published_at=publication, publication_timezone=zone)
    ledger = (
        ExchangeNoticeAdapter()
        .parse(raw, retrieved_at=ts(3))
        .review("auditor", reviewed_at=ts(4))
        .apply(ReferenceLedger())
    )
    restored = loads(dumps(ledger)).records[0]
    assert restored.published_at == (None if publication is None else date(2027, 1, 2))
    assert restored.publication_timezone == zone
    assert restored.notice_audit.retrieved_at == ts(3)
    assert restored.recorded_at == ts(4)


def test_notice_audit_import_and_record_hash_compatibility_validation():
    original = record(payload={"value": "synthetic"})
    from dataclasses import fields

    from commodex.core.calendar.lifecycle.types import content_hash

    previous_fields = {
        f.name: getattr(original, f.name)
        for f in fields(original)
        if f.name not in ("content_hash", "notice_audit")
    }
    assert original.content_hash == content_hash(previous_fields)

    raw = notice_bytes()
    notice = (
        ExchangeNoticeAdapter()
        .parse(raw, retrieved_at=ts(3))
        .review("auditor", reviewed_at=ts(4))
    )
    amendment = notice.apply(ReferenceLedger()).records[0]
    audit = amendment.notice_audit
    row = json.loads(raw)["records"][0]
    row["recorded_at"] = amendment.recorded_at.isoformat()
    row["notice_audit"] = {
        f.name: getattr(audit, f.name).isoformat()
        if f.name.endswith("_at")
        else getattr(audit, f.name)
        for f in fields(audit)
    }
    normalised = json.dumps({"schema_version": "1.0", "records": [row]})
    assert load_reference_records(normalised) == (amendment,)
    with pytest.raises(ValueError, match="not imported claims"):
        ExchangeNoticeAdapter().parse(
            notice_bytes(notice_audit=row["notice_audit"]), retrieved_at=ts(3)
        )
    with pytest.raises(TypeError, match="immutable"):
        replace(amendment, notice_audit=row["notice_audit"])
    with pytest.raises(ValueError, match="precede review"):
        replace(amendment, recorded_at=ts(3))
    with pytest.raises(ValueError, match="precede retrieval"):
        replace(audit, reviewed_at=ts(2))
    with pytest.raises(ValueError, match="SHA-256"):
        replace(audit, source_document_hash="invalid")

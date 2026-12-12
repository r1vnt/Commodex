"""Synthetic notices establish public-knowledge and system-replay contracts."""

from dataclasses import replace
from datetime import date

import pytest

from commodex.core.calendar.exceptions import (
    ConflictingOverrideError,
    HistoricalDataUnavailableError,
    UnconfirmedCalendarError,
)
from commodex.core.calendar.reference import (
    ReferenceLedger,
    ReferenceRecord,
    ReferenceSource,
    load_packaged_reference_ledger,
    load_reference_records,
)
from commodex.core.calendar.reference_adapters import (
    calculate_reference_expiry,
    resolve_reference_delivery_convention,
    resolve_reference_fixing_schedule,
    resolve_reference_session,
)
from commodex.core.calendar.types import UTCTimestamp


def stamp(value):
    return UTCTimestamp.from_iso(value + "T00:00:00Z")


def record(**changes):
    data = {
        "record_id": "BASE",
        "entity_id": "EXAMPLE.RULE",
        "category": "session",
        "version": "1",
        "version_basis": "session_date",
        "valid_from": date(2027, 1, 1),
        "valid_to": None,
        "published_at": stamp("2027-01-01"),
        "recorded_at": stamp("2027-01-01"),
        "source": ReferenceSource(
            "SYNTHETIC", "Commodex tests", "Synthetic reference cases"
        ),
        "payload": {"open_local": "08:00:00", "close_local": "17:00:00"},
        "confirmation_status": "confirmed",
        "verification_status": "unverified",
    }
    data.update(changes)
    return ReferenceRecord(**data)


def lookup(ledger, **options):
    query = {
        "applicability": {"session_date": date(2027, 3, 19)},
        "as_of": stamp("2027-04-01"),
    }
    query.update(options)
    return ledger.lookup("EXAMPLE.RULE", **query)


def test_public_knowledge_does_not_require_that_the_notice_was_already_ingested():
    old = record()
    new = record(
        record_id="REVISION",
        version="2",
        published_at=stamp("2027-03-10"),
        recorded_at=stamp("2027-06-01"),
        supersedes=("BASE",),
        payload={"open_local": "08:00:00", "close_local": "14:00:00"},
    )
    history = ReferenceLedger((old,)).append(new)
    assert lookup(history, as_of=stamp("2027-03-09")).value["close_local"] == "17:00:00"
    assert lookup(history).value["close_local"] == "14:00:00"
    assert lookup(history, knowledge="system").value["close_local"] == "17:00:00"
    assert (
        lookup(history, knowledge="system", as_of=stamp("2027-07-01")).value[
            "close_local"
        ]
        == "14:00:00"
    )
    assert (
        lookup(history, recorded_as_of=stamp("2027-04-01")).value["close_local"]
        == "17:00:00"
    )
    assert old.superseded_at is None
    assert len(ReferenceLedger((old,)).records) == 1


def test_source_lineage_is_independent_of_ingestion_order():
    old = record(recorded_at=stamp("2027-06-01"))
    newer = record(
        record_id="NEW",
        published_at=stamp("2027-03-01"),
        recorded_at=stamp("2027-04-01"),
        supersedes=("BASE",),
        payload={"close_local": "14:00:00"},
    )
    ledger = ReferenceLedger((old, newer))
    assert (
        lookup(ledger, knowledge="system", as_of=stamp("2027-05-01")).value[
            "close_local"
        ]
        == "14:00:00"
    )


@pytest.mark.parametrize(
    ("cutoff", "knowledge", "closing"),
    [
        ("2027-03-09", "public", 17),
        ("2027-03-11", "public", 14),
        ("2027-03-11", "system", 17),
        ("2027-06-02", "system", 14),
    ],
)
def test_packaged_session_preserves_opening_when_only_close_changes(
    cutoff, knowledge, closing
):
    result = resolve_reference_session(
        "EXAMPLE.SESSION", date(2027, 3, 19), as_of=stamp(cutoff), knowledge=knowledge
    )
    assert result.value.intervals[0].start.value.hour == 8
    assert result.value.intervals[0].end.value.hour == closing
    assert result.resolution.recorded_as_of == (
        stamp(cutoff) if knowledge == "system" else None
    )


def test_session_override_is_targeted_to_one_date():
    result = resolve_reference_session(
        "EXAMPLE.SESSION", date(2027, 3, 18), as_of=stamp("2027-07-01")
    )
    assert result.value.intervals[0].end.value.hour == 17


def test_expiry_version_is_selected_by_contract_month_before_calculation():
    old = calculate_reference_expiry(
        "EXAMPLE.ENERGY.EXPIRY",
        date(2027, 7, 1),
        contract_id="EXAMPLE.ENERGY.JUL27",
        as_of=stamp("2027-03-09"),
    )
    public = calculate_reference_expiry(
        "EXAMPLE.ENERGY.EXPIRY",
        date(2027, 7, 1),
        contract_id="EXAMPLE.ENERGY.JUL27",
        as_of=stamp("2027-04-01"),
    )
    system = calculate_reference_expiry(
        "EXAMPLE.ENERGY.EXPIRY",
        date(2027, 7, 1),
        contract_id="EXAMPLE.ENERGY.JUL27",
        as_of=stamp("2027-04-01"),
        knowledge="system",
    )
    assert (old.value, public.value, system.value) == (
        date(2027, 6, 22),
        date(2027, 6, 23),
        date(2027, 6, 22),
    )
    other = calculate_reference_expiry(
        "EXAMPLE.ENERGY.EXPIRY",
        date(2027, 8, 1),
        contract_id="EXAMPLE.ENERGY.AUG27",
        as_of=stamp("2027-04-01"),
    )
    assert other.value == date(2027, 7, 22)
    with pytest.raises(HistoricalDataUnavailableError):
        load_packaged_reference_ledger().lookup(
            "EXAMPLE.ENERGY.EXPIRY",
            applicability={"session_date": date(2027, 6, 22)},
            as_of=stamp("2027-04-01"),
        )


def test_date_only_publication_is_conservative_for_intraday_backtests():
    ledger = ReferenceLedger(
        (record(published_at=date(2027, 3, 10), publication_timezone="Europe/London"),)
    )
    with pytest.raises(HistoricalDataUnavailableError):
        lookup(ledger, as_of=UTCTimestamp.from_iso("2027-03-10T23:59:59Z"))
    assert lookup(ledger, as_of=stamp("2027-03-11")).value["open_local"] == "08:00:00"
    with pytest.raises(ValueError):
        record(published_at=date(2027, 3, 10))


def test_projected_rules_do_not_silently_fall_back_to_confirmed_predecessors():
    projected = record(
        record_id="PROJECTED",
        version="2",
        published_at=stamp("2027-03-01"),
        supersedes=("BASE",),
        confirmation_status="projected",
    )
    confirmed = replace(
        projected,
        record_id="CONFIRMED",
        version="3",
        published_at=stamp("2027-05-01"),
        recorded_at=stamp("2027-05-01"),
        supersedes=("PROJECTED",),
        confirmation_status="confirmed",
    )
    ledger = ReferenceLedger((record(), projected, confirmed))
    with pytest.raises(UnconfirmedCalendarError):
        lookup(ledger)
    assert lookup(ledger, allow_projected=True).is_projected
    assert not lookup(ledger, as_of=stamp("2027-06-01")).is_projected
    assert lookup(ledger, as_of=stamp("2027-04-01"), allow_projected=True).is_projected


def test_equal_priority_conflicts_are_rejected_instead_of_order_dependent():
    first = record(
        record_id="A",
        role="override",
        targets={"session_date": "2027-03-19"},
        payload={"close_local": "14:00:00"},
        priority=100,
    )
    second = replace(first, record_id="B", payload={"close_local": "15:00:00"})
    for records in ((record(), first, second), (second, first, record())):
        with pytest.raises(ConflictingOverrideError):
            lookup(ReferenceLedger(records), targets={"session_date": "2027-03-19"})


def test_validity_is_half_open_and_unknown_publication_is_explicit():
    ledger = ReferenceLedger((record(valid_to=date(2027, 3, 19)),))
    with pytest.raises(HistoricalDataUnavailableError):
        lookup(ledger)
    unknown = ReferenceLedger((record(published_at=None),))
    with pytest.raises(HistoricalDataUnavailableError):
        lookup(unknown)
    assert lookup(unknown, unknown_publication="include").warnings


def test_withdrawal_and_partial_effective_supersession():
    old = record()
    withdrawn = record(
        record_id="WITHDRAWN",
        version="2",
        valid_from=date(2027, 3, 1),
        valid_to=date(2027, 4, 1),
        supersedes=("BASE",),
        confirmation_status="withdrawn",
    )
    ledger = ReferenceLedger((old, withdrawn))
    with pytest.raises(HistoricalDataUnavailableError):
        lookup(ledger)
    assert (
        lookup(ledger, applicability={"session_date": date(2027, 4, 2)}).value
        == old.payload
    )


def test_ledger_is_immutable_atomic_and_rejects_bad_dependency_links():
    ledger = ReferenceLedger((record(),))
    before = ledger.registry_hash()
    with pytest.raises(ValueError):
        ledger.append(record())
    with pytest.raises(ValueError):
        ledger.append(record(record_id="BAD", supersedes=("UNKNOWN",)))
    with pytest.raises(ValueError):
        ReferenceLedger(
            (
                record(record_id="A", supersedes=("B",)),
                record(record_id="B", supersedes=("A",)),
            )
        )
    assert ledger.registry_hash() == before
    with pytest.raises(TypeError):
        ledger.records[0].payload["open_local"] = "09:00:00"


def test_safe_codec_preserves_reference_history_and_results():
    from commodex.core.calendar.serialisation import dumps, loads

    ledger = ReferenceLedger((record(),))
    result = lookup(ledger)
    assert loads(dumps(ledger)) == ledger and loads(dumps(result)) == result
    with pytest.raises(ValueError):
        load_reference_records(
            '{"schema_version":"1.0","schema_version":"2.0","records":[]}'
        )
    with pytest.raises(ValueError):
        load_reference_records('{"schema_version":"9.0","records":[]}')


def test_public_delivery_convention_keeps_real_ingestion_timestamp():
    from commodex.core.calendar.periods.types import PricingPeriodContext
    from commodex.core.calendar.physical.gas_days import gas_day

    row = record(
        entity_id="GAS.EXAMPLE",
        category="delivery",
        version_basis="delivery_date",
        published_at=stamp("2027-03-01"),
        recorded_at=stamp("2027-06-01"),
        payload={
            "kind": "gas",
            "timezone": "UTC",
            "day_boundary": "06:00:00",
            "day_label": "start",
            "system_id": "EXAMPLE",
            "resolution_seconds": 3600,
        },
    )
    ledger = ReferenceLedger((row,))
    selected = resolve_reference_delivery_convention(
        "GAS.EXAMPLE", date(2027, 4, 2), ledger=ledger, as_of=stamp("2027-04-01")
    )
    assert selected.value.profile.recorded_at == stamp("2027-06-01")
    context = PricingPeriodContext(
        stamp("2027-04-01"), stamp("2027-04-01"), strict=False
    )
    assert (
        gas_day(date(2027, 4, 2), selected.value, context=context).start.value.hour == 6
    )
    with pytest.raises(HistoricalDataUnavailableError):
        resolve_reference_delivery_convention(
            "GAS.EXAMPLE",
            date(2027, 4, 2),
            ledger=ledger,
            as_of=stamp("2027-04-01"),
            knowledge="system",
        )


def test_fixing_schedule_reuses_reference_knowledge_and_preserves_projection():
    from commodex.core.calendar.periods.types import (
        PricingPeriodContext,
        PricingPeriodProfile,
    )
    from commodex.core.calendar.pricing_periods import resolve_pricing_period

    context = PricingPeriodContext(
        stamp("2027-04-01"), stamp("2027-04-01"), strict=False
    )
    profile = PricingPeriodProfile(
        "EXAMPLE",
        "UTC",
        published_at=stamp("2027-01-01"),
        recorded_at=stamp("2027-01-01"),
    )
    period = resolve_pricing_period("2027-04", context=context, profile=profile)
    result = resolve_reference_fixing_schedule(
        "EXAMPLE.PROVIDER.ASSESSMENT", period, as_of=context.as_of
    )
    assert len(result.value.fixings) == 30
    assert result.value.fixings[0].observation_timestamp.value.hour == 16
    assert result.value.fixings[0].expected_publication_timestamp.value.hour == 17

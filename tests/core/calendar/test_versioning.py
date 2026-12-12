"""Unit tests for bitemporal + publication-time historical calendar reconstruction."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

import commodex.core.calendar.enums as ce
import commodex.core.calendar.exceptions as cx
import commodex.core.calendar.types as ct
import commodex.core.calendar.versioning as cver


def _make_ice_def(
    version: str,
    *,
    overrides: tuple[ct.CalendarOverride, ...] = (),
    published_iso: str = "2025-11-01T12:00:00Z",
    status: ce.CalendarStatus = ce.CalendarStatus.CONFIRMED,
) -> ct.CalendarDefinition:
    return ct.CalendarDefinition(
        calendar_id="ICE_IFEU",
        name="ICE Futures Europe",
        calendar_type=ce.CalendarType.TRADING,
        timezone="Europe/London",
        weekmask=ct.WeekMask.MON_FRI,
        holiday_rules=(
            ct.HolidayRule(
                name="Christmas Day", month=12, day=25, observance="next_weekday"
            ),
            ct.HolidayRule(
                name="Boxing Day", month=12, day=26, observance="substitute_day"
            ),
        ),
        session_templates=(),
        overrides=overrides,
        valid_from=date(2020, 1, 1),
        valid_to=None,
        version=version,
        provenance=ct.CalendarProvenance(
            source="ICE Circular",
            published_at=ct.UTCTimestamp.from_iso(published_iso),
            status=status,
            verification_status=ce.VerificationStatus.OFFICIAL_REFERENCE_VERIFIED,
        ),
    )


def test_december_backtest_prevents_lookahead_and_preserves_immutable_history():
    """Backtest as of 5 Dec MUST NOT see an amendment announced on 10 Dec and ingested on 11 Dec."""
    v1_def = _make_ice_def("2026.1", published_iso="2025-11-01T12:00:00Z")

    # Exchange circular announced 10 Dec 2026 declaring 24 Dec 2026 closed; ingested into system 11 Dec 2026
    dec24_closure = ct.CalendarOverride(
        effective_date=date(2026, 12, 24),
        reason="Special Christmas Eve Closure Notice",
        override_type=ce.OverrideType.CLOSURE,
        published_at=ct.UTCTimestamp.from_iso("2026-12-10T09:00:00Z"),
        amendment_version="2026.2",
    )
    v2_def = _make_ice_def(
        "2026.2",
        overrides=(dec24_closure,),
        published_iso="2026-12-10T09:00:00Z",
    )

    history = cver.CalendarVersionHistory("ICE_IFEU")
    history = history.append_version(v1_def, recorded_at="2025-11-02T08:00:00Z")
    history_after_v2 = history.append_version(
        v2_def, recorded_at="2026-12-11T07:30:00Z"
    )

    # 1. Historical record v1 is NEVER overwritten or deleted when v2 arrives
    assert len(history.records) == 1
    assert len(history_after_v2.records) == 2
    v1_meta = cver.get_version(history_after_v2, "2026.1")
    v2_meta = cver.get_version(history_after_v2, "2026.2")
    assert v1_meta.superseded_at == datetime(2026, 12, 11, 7, 30, tzinfo=UTC)
    assert v2_meta.superseded_at is None
    assert cver.reconstruct_calendar(history_after_v2, "2026.1") == v1_def

    # 2. Duplicate / overwrite attempt with existing version_id is strictly rejected
    with pytest.raises(cx.DuplicateCalendarError):
        history_after_v2.append_version(v2_def, recorded_at="2026-12-12T00:00:00Z")

    # 3. Backtest conducted as of 5 December 2026 sees ONLY 2026.1 -> 24 Dec 2026 is a business day!
    ver_dec05 = cver.get_version_as_of(
        history_after_v2, "2026-12-05T18:00:00Z", effective_date=date(2026, 12, 24)
    )
    assert ver_dec05.version_id == "2026.1"
    snap_dec05 = cver.reconstruct_calendar_as_of(
        history_after_v2, "2026-12-05T18:00:00Z"
    )
    assert snap_dec05.version == "2026.1"
    assert snap_dec05.is_business_day(date(2026, 12, 24))

    # 4. Between announcement (10 Dec 09:00Z) and system ingestion (11 Dec 07:30Z):
    #    - Public announcement axis already shows 2026.2
    #    - System-recorded transaction axis still shows 2026.1!
    #    - Strict bitemporal get_version_as_of(respect_recorded_time=True) shows 2026.1,
    #      while respect_recorded_time=False (market-announcement backtest on backfilled data) shows 2026.2!
    mid_ts = "2026-12-10T15:00:00Z"
    assert cver.get_published_version(history_after_v2, mid_ts).version_id == "2026.2"
    assert cver.get_recorded_version(history_after_v2, mid_ts).version_id == "2026.1"
    assert (
        cver.get_version_as_of(
            history_after_v2, mid_ts, respect_recorded_time=True
        ).version_id
        == "2026.1"
    )
    assert (
        cver.get_version_as_of(
            history_after_v2, mid_ts, respect_recorded_time=False
        ).version_id
        == "2026.2"
    )

    # 5. After 11 Dec 07:30Z, all axes see 2026.2 -> 24 Dec 2026 is closed!
    snap_dec12 = cver.reconstruct_calendar_as_of(
        history_after_v2, "2026-12-12T10:00:00Z"
    )
    assert snap_dec12.version == "2026.2"
    assert not snap_dec12.is_business_day(date(2026, 12, 24))
    assert (
        cver.get_effective_version(history_after_v2, date(2026, 12, 24)).version_id
        == "2026.2"
    )


def test_compare_versions_list_amendments_override_precedence_and_integrity_checks():
    v1_def = _make_ice_def("2026.1")
    ov_close = ct.CalendarOverride(
        effective_date=date(2026, 9, 14),
        reason="Initial Closure Notice",
        override_type=ce.OverrideType.CLOSURE,
        published_at=ct.UTCTimestamp.from_iso("2026-09-01T08:00:00Z"),
        amendment_version="2026.2a",
    )
    ov_reopen = ct.CalendarOverride(
        effective_date=date(2026, 9, 14),
        reason="Subsequent Reopening Notice",
        override_type=ce.OverrideType.REOPENING,
        published_at=ct.UTCTimestamp.from_iso("2026-09-05T08:00:00Z"),
        amendment_version="2026.2b",
    )
    v2_def = _make_ice_def(
        "2026.2", overrides=(ov_close,), published_iso="2026-09-01T08:00:00Z"
    )

    # Version diff detects exact changed business days in 2026!
    diff = cver.compare_versions(v1_def, v2_def, evaluation_year=2026)
    assert diff.hash_changed
    assert diff.added_override_dates == (date(2026, 9, 14),)
    assert diff.changed_business_days == (date(2026, 9, 14),)

    # Override precedence: as of Sep 3 -> CLOSURE; as of Sep 6 -> REOPENING supersedes CLOSURE
    ovs_sep03 = cver.resolve_overrides(
        (ov_close, ov_reopen), as_of="2026-09-03T00:00:00Z"
    )
    ovs_sep06 = cver.resolve_overrides(
        (ov_close, ov_reopen), as_of="2026-09-06T00:00:00Z"
    )
    assert len(ovs_sep03) == 1 and ovs_sep03[0].override_type is ce.OverrideType.CLOSURE
    assert (
        len(ovs_sep06) == 1 and ovs_sep06[0].override_type is ce.OverrideType.REOPENING
    )

    # Integrity verification catches content_hash tampering
    valid_ver = ct.CalendarVersion.from_definition(
        v1_def, recorded_at=datetime(2025, 11, 2, tzinfo=UTC)
    )
    assert cver.verify_version_integrity(valid_ver, v1_def) is True
    tampered_ver = replace(valid_ver, content_hash="f" * 64)
    with pytest.raises(cx.ReferenceDataIntegrityError, match="Content hash mismatch"):
        cver.verify_version_integrity(tampered_ver, v1_def)

    # Conflict detection catches two unsuperseded overlapping active versions & amendment listing works
    unsuperseded_v2 = ct.CalendarVersion.from_definition(
        v2_def, recorded_at=datetime(2026, 9, 1, 9, 0, tzinfo=UTC)
    )
    conflicts = cver.detect_version_conflicts([valid_ver, unsuperseded_v2])
    assert any(
        c.conflict_type == "overlapping_active_effective_window" for c in conflicts
    )

    hist = (
        cver.CalendarVersionHistory("ICE_IFEU")
        .append_version(v1_def, recorded_at="2025-11-02T08:00:00Z")
        .append_version(v2_def, recorded_at="2026-09-01T09:00:00Z")
    )
    assert cver.detect_version_conflicts(hist) == ()
    amendments_2026 = cver.list_amendments(hist, since="2026-01-01T00:00:00Z")
    assert len(amendments_2026) == 1
    assert amendments_2026[0].version.version_id == "2026.2"


def test_public_default_and_independent_recorded_cutoff_match_arithmetic_history():
    from commodex.core.calendar.historical import bind_calendar

    v1 = _make_ice_def("old", published_iso="2026-12-01T00:00:00Z")
    v2 = _make_ice_def(
        "notice",
        published_iso="2026-12-10T09:00:00Z",
        overrides=(
            ct.CalendarOverride(
                effective_date=date(2026, 12, 24),
                reason="Synthetic closure",
                override_type=ce.OverrideType.CLOSURE,
                published_at=ct.UTCTimestamp.from_iso("2026-12-10T09:00:00Z"),
            ),
        ),
    )
    history = (
        cver.CalendarVersionHistory("ICE_IFEU")
        .append_version(v1, recorded_at="2026-12-01T01:00:00Z")
        .append_version(v2, recorded_at="2026-12-11T07:30:00Z")
    )
    public = "2026-12-10T15:00:00Z"
    replay = "2026-12-10T14:00:00Z"
    assert cver.get_version_as_of(history, public).version_id == "notice"
    assert cver.reconstruct_calendar_as_of(history, public).version == "notice"
    assert not bind_calendar(
        history, as_of=ct.UTCTimestamp.from_iso(public)
    ).is_business_day(date(2026, 12, 24))
    assert (
        cver.get_version_as_of(
            history, "2026-12-12T00:00:00Z", recorded_as_of=replay
        ).version_id
        == "old"
    )
    assert (
        cver.reconstruct_calendar_as_of(
            history, "2026-12-12T00:00:00Z", recorded_as_of=replay
        ).version
        == "old"
    )
    assert bind_calendar(
        history,
        as_of=ct.UTCTimestamp.from_iso(public),
        recorded_as_of=ct.UTCTimestamp.from_iso(replay),
    ).is_business_day(date(2026, 12, 24))
    # Explicit system replay never revives an already superseded transaction.
    with pytest.raises(cx.HistoricalDataUnavailableError):
        cver.get_version_as_of(
            history, "2026-12-10T08:00:00Z", recorded_as_of="2026-12-12T00:00:00Z"
        )
    with pytest.raises(TypeError):
        cver.get_version_as_of(history, public, respect_recorded_time=1)
    with pytest.raises(ValueError):
        cver.get_version_as_of(
            history, public, respect_recorded_time=True, recorded_as_of=replay
        )

"""Unit tests for standardised calendar enumerations and stable wire serialisation."""

from __future__ import annotations

import json
import pickle

import pytest

import commodex.core.calendar.enums as ce
import commodex.core.calendar.types as ct

EXPECTED_ENUM_MEMBERS: dict[type[ce.CalendarEnum], tuple[str, ...]] = {
    ce.CalendarType: (
        "trading",
        "business",
        "banking",
        "clearing",
        "settlement",
        "delivery",
        "pricing",
        "fixing",
        "composite",
        "public",
        "exchange",
    ),
    ce.BusinessDayConvention: (
        "unadjusted",
        "following",
        "modified_following",
        "preceding",
        "modified_preceding",
        "nearest",
        "half_month_modified_following",
    ),
    ce.EndOfMonthPolicy: (
        "preserve",
        "clamp",
        "reject",
        "business_month_end",
    ),
    ce.OffsetType: (
        "calendar_days",
        "business_days",
        "trading_days",
        "weeks",
        "months",
        "quarters",
        "years",
    ),
    ce.IntervalBoundary: (
        "closed",
        "open",
        "left_closed",
        "right_closed",
    ),
    ce.SessionState: (
        "pre_open",
        "auction",
        "trading",
        "break",
        "maintenance",
        "halted",
        "closed",
    ),
    ce.SessionEventType: (
        "open",
        "close",
        "settlement",
        "auction",
        "interruption",
        "resumption",
    ),
    ce.HolidayType: (
        "national",
        "regional",
        "religious",
        "exchange",
        "banking",
        "emergency",
        "settlement",
        "delivery",
        "election",
        "lunar",
        "observational",
        "working_day",
    ),
    ce.HolidayObservance: (
        "none",
        "following",
        "preceding",
        "nearest",
        "monday_if_weekend",
        "friday_if_saturday",
        "monday_if_sunday",
        "substitute_workday",
        "custom",
    ),
    ce.ObservancePolicy: (
        "none",
        "next_weekday",
        "previous_weekday",
        "nearest_weekday",
        "substitute_day",
    ),
    ce.AmbiguousTimePolicy: ("raise", "earlier", "later"),
    ce.NonexistentTimePolicy: ("raise", "shift_forward", "shift_backward"),
    ce.DurationBasis: (
        "elapsed_time",
        "wall_clock_time",
        "business_days",
        "delivery_days",
        "trading_time",
        "calendar_days",
        "trading_days",
        "trading_hours",
        "settlement_days",
        "delivery_hours",
        "peak_hours",
        "off_peak_hours",
        "pricing_days",
        "calendar_months",
        "contractual_periods",
    ),
    ce.CalendarCombination: (
        "intersection",
        "union",
        "difference",
        "symmetric_difference",
        "k_of_n",
        "exclusive",
        "majority",
        "custom",
    ),
    ce.CalendarStatus: (
        "confirmed",
        "projected",
        "provisional",
        "revised",
        "withdrawn",
    ),
    ce.CalculationPolicy: ("strict", "research", "legacy"),
    ce.MissingDataPolicy: (
        "raise",
        "mask",
        "collect_errors",
        "explicitly_permitted_fallback",
    ),
    ce.OverrideType: (
        "closure",
        "reopening",
        "early_close",
        "late_open",
        "holiday_replacement",
        "session_amendment",
    ),
    ce.DateRuleType: ("fixed", "relative", "recurring", "conditional", "composite"),
    ce.TenorType: (
        "daily",
        "weekly",
        "monthly",
        "quarterly",
        "seasonal",
        "annual",
        "irregular",
    ),
    ce.VerificationStatus: (
        "unverified",
        "synthetic",
        "source_checked",
        "independently_verified",
        "official_reference_verified",
        "officially_verified",
        "conflicting",
        "stale",
        "unsupported",
        "superseded",
    ),
    ce.CalendarVerificationPolicy: (
        "strict",
        "permissive",
        "research",
        "synthetic",
    ),
}


def test_all_enumerations_and_exact_required_members():
    assert len(ce.ALL_CALENDAR_ENUMS) == 22
    assert set(ce.ALL_CALENDAR_ENUMS) == set(EXPECTED_ENUM_MEMBERS)
    for enum_cls, expected_wires in EXPECTED_ENUM_MEMBERS.items():
        assert enum_cls.wire_values() == expected_wires
        schema = enum_cls.json_schema()
        assert schema == {
            "title": enum_cls.__name__,
            "type": "string",
            "enum": list(expected_wires),
        }


def test_stable_wire_json_and_pickle_serialisation_across_all_members():
    for enum_cls in ce.ALL_CALENDAR_ENUMS:
        for member in enum_cls:
            wire = ce.serialize_enum(member)
            assert wire == member.to_wire()
            assert json.loads(json.dumps(wire)) == wire
            assert ce.deserialize_enum(enum_cls, wire) is member
            assert enum_cls.from_wire(member) is member

            # Human-readable spaces, hyphens, and uppercase normalize deterministically
            spaced = wire.replace("_", " ").upper()
            hyphenated = f"  {wire.replace('_', '-')}  "
            assert enum_cls.from_wire(spaced) is member
            assert enum_cls.from_wire(hyphenated) is member

            # Envelope & pickle round-trips
            envelope = member.to_dict()
            assert envelope == {"enum": enum_cls.__name__, "value": wire}
            assert pickle.loads(pickle.dumps(member)) is member


def test_enum_type_and_value_error_contracts_and_dst_policy_integration():
    with pytest.raises(TypeError):
        ce.BusinessDayConvention.from_wire(ce.CalendarType.TRADING)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        ce.BusinessDayConvention.from_wire(123)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        ce.BusinessDayConvention.from_wire("   ")
    with pytest.raises(ValueError):
        ce.BusinessDayConvention.from_wire("not_a_convention")
    with pytest.raises(TypeError):
        ce.serialize_enum("following")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        ce.deserialize_enum(str, "following")  # type: ignore[arg-type]

    # Verify DST AmbiguousTimePolicy & NonexistentTimePolicy in LocalTimestamp
    from datetime import datetime, timedelta

    spring_gap = ct.LocalTimestamp(datetime(2026, 3, 29, 1, 30), "Europe/London")
    fwd = spring_gap.to_utc(nonexistent=ce.NonexistentTimePolicy.SHIFT_FORWARD)
    bwd = spring_gap.to_utc(nonexistent=ce.NonexistentTimePolicy.SHIFT_BACKWARD)
    assert fwd > bwd

    fall_fold = ct.LocalTimestamp(datetime(2026, 10, 25, 1, 30), "Europe/London")
    early = fall_fold.to_utc(ambiguous=ce.AmbiguousTimePolicy.EARLIER)
    late = fall_fold.to_utc(ambiguous=ce.AmbiguousTimePolicy.LATER)
    assert (late - early) == timedelta(hours=1)

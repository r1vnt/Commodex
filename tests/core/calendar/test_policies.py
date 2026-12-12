"""Strict-default policy modes, audited fallbacks and immutable context isolation."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta

import pytest

from commodex.core.calendar import config
from commodex.core.calendar import policies as p
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.composite_calendars import (
    CalendarComponent,
    CalendarDateBasis,
    CompositeCalendar,
)
from commodex.core.calendar.enums import CalendarStatus as S
from commodex.core.calendar.enums import CalendarType, SessionState
from commodex.core.calendar.enums import VerificationStatus as V
from commodex.core.calendar.exceptions import (
    AmbiguousLocalTimeError,
    ConflictingOverrideError,
    HistoricalDataUnavailableError,
    HolidayCollisionError,
    HolidayDataUnavailableError,
    InvalidConfigurationError,
    InvalidDateRuleError,
    NonexistentLocalTimeError,
    UnconfirmedCalendarError,
    UnknownCalendarError,
)
from commodex.core.calendar.registry import CalendarRegistry
from commodex.core.calendar.sessions import (
    SessionCalendar,
    SessionSchedule,
    SessionTemplate,
)
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarProvenance,
    Holiday,
    UTCTimestamp,
)

D = date(2027, 1, 4)
PUB = UTCTimestamp(datetime(2026, 1, 1, tzinfo=UTC))
ASOF = UTCTimestamp(datetime(2026, 12, 1, tzinfo=UTC))


def provenance(**kwargs):
    values = {
        "source": "Reviewed synthetic contract",
        "source_version": "2027",
        "published_at": PUB,
        "status": S.CONFIRMED,
        "verification_status": V.INDEPENDENTLY_VERIFIED,
    }
    values.update(kwargs)
    return CalendarProvenance(**values)


def definition(identifier="BUSINESS.TEST", **kwargs):
    from commodex.core.calendar.types import WeekMask

    values = {
        "calendar_id": identifier,
        "name": "Synthetic",
        "calendar_type": CalendarType.BUSINESS,
        "timezone": "UTC",
        "weekmask": WeekMask.MON_FRI,
        "holiday_rules": (),
        "session_templates": (),
        "overrides": (),
        "valid_from": date(2000, 1, 1),
        "valid_to": None,
        "version": "1",
        "provenance": provenance(),
    }
    values.update(kwargs)
    return CalendarDefinition(**values)


def registry():
    result = CalendarRegistry()
    result.register_calendar(definition())
    return result


def test_policy_calculator_resolves_each_candidate_against_effective_versions():
    from commodex.core.calendar.types import WeekMask

    result = CalendarRegistry()
    result.register_calendar(
        definition(), effective_from=D, effective_to=D + timedelta(days=2)
    )
    result.register_calendar(
        definition(
            version="2",
            weekmask=WeekMask.from_spec("0000011"),
            provenance=provenance(published_at=ASOF),
        ),
        effective_from=D + timedelta(days=2),
    )
    profile = replace(p.STRICT, historical=p.HistoricalPolicy(require_version=False))
    calculated = p.CalendarCalculator(result, profile).calculate(
        "BUSINESS.TEST", D, operation="add_business_days", offset=2, as_of=ASOF
    )
    assert calculated.value == D + timedelta(days=5)
    assert calculated.calendar_versions == (
        ("BUSINESS.TEST", "1"),
        ("BUSINESS.TEST", "2"),
    )
    with pytest.raises(HistoricalDataUnavailableError):
        p.CalendarCalculator(result).calculate(
            "BUSINESS.TEST",
            D,
            operation="add_business_days",
            offset=2,
            version="1",
            as_of=ASOF,
        )
    with pytest.raises(HistoricalDataUnavailableError):
        p.CalendarCalculator(result, profile).calculate(
            "BUSINESS.TEST", D, operation="add_business_days", offset=2, as_of=PUB
        )


def fallback(**kwargs):
    values = {
        "missing_data": p.MissingDataPolicy(
            "explicitly_permitted_fallback",
            "BUSINESS.TEST",
            "1",
            "Explicit modelling proxy",
        )
    }
    values.update(kwargs)
    return p.policy_profile("research", **values)


def test_all_fifteen_policies_and_strict_production_defaults():
    assert len(p._SECTIONS) == 15
    assert p.current_policies() is p.STRICT
    assert p.CalculationPolicies() == p.policy_profile()
    assert p.STRICT.require_provenance and p.RESEARCH.require_provenance
    assert not p.LEGACY.require_provenance and p.LEGACY.compatibility_notes
    assert p.RESEARCH.projection.allow_unconfirmed
    assert not p.STRICT.projection.allow_unconfirmed
    calculator = p.CalendarCalculator(registry())
    with pytest.raises(HistoricalDataUnavailableError):
        calculator.calculate("BUSINESS.TEST", D)
    with pytest.raises(HistoricalDataUnavailableError):
        calculator.calculate("BUSINESS.TEST", D, as_of=ASOF)
    result = calculator.calculate("BUSINESS.TEST", D, version="1", as_of=ASOF)
    assert result.value is True and result.mode == "strict"
    assert result.version == "1" and result.as_of == ASOF
    assert result.provenance == (provenance(),) and result.decisions == ()
    assert (
        len(result.policy_hash)
        == len(result.definition_hash)
        == len(result.registry_hash)
        == 64
    )
    with pytest.raises(FrozenInstanceError):
        result.mode = "legacy"


def test_strict_missing_and_projection_rejects_and_explicit_authorisation_is_recorded():
    calculator = p.CalendarCalculator(registry())
    with pytest.raises(UnknownCalendarError):
        calculator.calculate("BUSINESS.MISSING", D, version="1", as_of=ASOF)
    source = provenance(status=S.PROJECTED)
    with pytest.raises(UnconfirmedCalendarError):
        p.check_provenance(source, as_of=ASOF)
    authorised = p.policy_profile(
        projection=p.ProjectionPolicy(True, "RISK-APPROVAL-42")
    )
    decisions = p.check_provenance(source, policies=authorised, as_of=ASOF)
    assert (
        decisions[0].code == "projection_used"
        and decisions[0].reason == "RISK-APPROVAL-42"
    )
    research = p.check_provenance(source, policies=p.RESEARCH, as_of=ASOF)
    assert research[0].code == "projection_used"
    with pytest.raises(UnconfirmedCalendarError):
        p.check_provenance(provenance(status=S.WITHDRAWN), policies=p.LEGACY)


def test_verification_and_history_guards_do_not_claim_compliance():
    for source in (
        provenance(verification_status=V.UNVERIFIED),
        provenance(verification_status=V.SYNTHETIC),
        provenance(source_version=None),
    ):
        with pytest.raises(UnconfirmedCalendarError, match="minimum reference"):
            p.check_provenance(source, as_of=ASOF)
    assert not p.check_provenance(
        provenance(verification_status=V.OFFICIAL_REFERENCE_VERIFIED), as_of=ASOF
    )
    with pytest.raises(UnconfirmedCalendarError, match="mandatory"):
        p.check_provenance(None, policies=p.RESEARCH)
    assert p.check_provenance(None, policies=p.LEGACY)[0].code == "provenance_missing"
    with pytest.raises(TypeError):
        p.check_provenance("false attribution")
    with pytest.raises(HistoricalDataUnavailableError):
        p.check_provenance(provenance(published_at=None), as_of=ASOF)
    assert (
        p.check_provenance(
            provenance(published_at=None), policies=p.RESEARCH, as_of=ASOF
        )[0].code
        == "publication_unknown"
    )
    with pytest.raises(HistoricalDataUnavailableError):
        p.check_provenance(
            provenance(), policies=p.RESEARCH, as_of=datetime(2025, 1, 1, tzinfo=UTC)
        )


def test_explicit_fallback_is_pinned_recorded_and_not_recursive():
    calculator = p.CalendarCalculator(registry(), fallback())
    result = calculator.calculate("BUSINESS.MISSING", D, as_of=ASOF)
    assert result.calendar_id == "BUSINESS.TEST"
    assert result.decisions[0].code == "missing_data_fallback"
    assert "Explicit modelling proxy" in result.decisions[0].reason
    with pytest.warns(RuntimeWarning, match="modelling proxy"):
        historical = calculator.calculate(
            "BUSINESS.TEST", D, version="missing", as_of=ASOF
        )
    assert historical.decisions[0].code == "historical_fallback"
    with pytest.raises(UnknownCalendarError):
        p.CalendarCalculator(registry(), p.RESEARCH).calculate(
            "BUSINESS.MISSING", D, as_of=ASOF
        )
    bad = fallback(
        missing_data=p.MissingDataPolicy(
            "explicitly_permitted_fallback",
            "BUSINESS.ABSENT",
            "1",
            "Explicit absent proxy",
        )
    )
    with pytest.raises(UnknownCalendarError):
        p.CalendarCalculator(registry(), bad).calculate(
            "BUSINESS.MISSING", D, as_of=ASOF
        )
    rejecting_history = fallback(
        historical=p.HistoricalPolicy(require_version=False, on_missing="raise")
    )
    with pytest.raises(UnknownCalendarError):
        p.CalendarCalculator(registry(), rejecting_history).calculate(
            "BUSINESS.TEST", D, version="missing", as_of=ASOF
        )
    legacy = p.policy_profile("legacy", missing_data=fallback().missing_data)
    old = p.CalendarCalculator(registry(), legacy).calculate(
        "BUSINESS.TEST", D, version="missing"
    )
    assert old.decisions[0].code == "historical_fallback" and old.mode == "legacy"


@dataclass(frozen=True)
class MissingCoverage:
    calendar_id: str = "CUSTOM.MISSING"
    version: str = "1"
    provenance: CalendarProvenance = field(default_factory=provenance)

    def is_business_day(self, day):
        raise HolidayDataUnavailableError("Reference year unavailable")


def test_runtime_missing_data_can_fall_back_but_invalid_internal_rules_cannot():
    calendars = registry()
    calendars.register_calendar(MissingCoverage())
    result = p.CalendarCalculator(calendars, fallback()).calculate(
        "CUSTOM.MISSING", D, version="1", as_of=ASOF
    )
    assert result.decisions[0].code == "missing_data_fallback"

    @dataclass(frozen=True)
    class InvalidRule:
        calendar_id: str = "CUSTOM.INVALID"
        version: str = "1"
        provenance: CalendarProvenance = field(default_factory=provenance)

        def is_business_day(self, day):
            raise InvalidDateRuleError("Invalid contractual rule")

    calendars.register_calendar(InvalidRule())
    with pytest.raises(InvalidDateRuleError):
        p.CalendarCalculator(calendars, fallback()).calculate(
            "CUSTOM.INVALID", D, as_of=ASOF
        )


def test_business_counting_zero_offset_month_end_and_adjustment_policies():
    calculator = p.CalendarCalculator(registry())
    args = {"version": "1", "as_of": ASOF}
    assert calculator.calculate(
        "BUSINESS.TEST", D, operation="add_business_days", offset=2, **args
    ).value == date(2027, 1, 6)
    assert (
        calculator.calculate(
            "BUSINESS.TEST",
            D,
            operation="business_days_between",
            end=date(2027, 1, 6),
            **args,
        ).value
        == 2
    )
    assert calculator.calculate(
        "BUSINESS.TEST", date(2027, 1, 30), operation="adjust_business_day", **args
    ).value == date(2027, 2, 1)
    month = p.policy_profile(
        month_end=p.MonthEndPolicy("preserve"),
        business_day=p.BusinessDayPolicy(adjustment="unadjusted"),
    )
    assert p.CalendarCalculator(registry(), month).calculate(
        "BUSINESS.TEST",
        date(2027, 2, 28),
        operation="add_calendar_months",
        offset=1,
        **args,
    ).value == date(2027, 3, 31)
    with pytest.raises(ValueError):
        calculator.calculate(
            "BUSINESS.TEST",
            date(2027, 1, 9),
            operation="add_business_days",
            offset=0,
            **args,
        )
    with pytest.raises(TypeError):
        calculator.calculate("BUSINESS.TEST", datetime(2027, 1, 4), **args)
    with pytest.raises(InvalidConfigurationError):
        calculator.calculate("BUSINESS.TEST", D, operation="__getattribute__", **args)


def trading_registry():
    calendars = registry()
    templates = (
        SessionTemplate("pre", time(8), time(9), state="pre_open"),
        SessionTemplate("normal", time(9), time(12)),
        SessionTemplate("break", time(12), time(13), state="break"),
        SessionTemplate("afternoon", time(13), time(17)),
    )
    session = SessionCalendar(
        "TRADING.TEST", "UTC", [SessionSchedule(templates, provenance=provenance())]
    )
    calendars.register_calendar(session, version="1", published_at=PUB)
    return calendars, session


def test_session_permissions_duration_mapping_and_actual_provenance():
    calendars, session = trading_registry()
    calculator = p.CalendarCalculator(calendars)
    args = {"version": "1", "as_of": ASOF}
    result = calculator.calculate(
        "TRADING.TEST", D, operation="session_duration", **args
    )
    assert result.value == timedelta(hours=7) and result.provenance == (provenance(),)
    assert (
        calculator.calculate(
            "TRADING.TEST", D, operation="session_for_date", **args
        ).value.calendar_id
        == "TRADING.TEST"
    )
    assert (
        calculator.calculate(
            "TRADING.TEST", date(2027, 1, 9), operation="session_duration", **args
        ).value
        == timedelta()
    )
    entries = p.policy_profile(
        session=p.SessionPolicy(
            permission="order_entry", states=[SessionState.PRE_OPEN]
        )
    )
    assert p.CalendarCalculator(calendars, entries).calculate(
        "TRADING.TEST", D, operation="session_duration", **args
    ).value == timedelta(hours=1)
    lunch = datetime(2027, 1, 4, 12, 30, tzinfo=UTC)
    assert p.session_trade_date(session, lunch) == D
    segments = p.policy_profile(session=p.SessionPolicy(trade_date_mapping="segments"))
    assert p.session_trade_date(session, lunch, policies=segments) is None
    assert p.session_trade_date(session, lunch.replace(hour=10), policies=segments) == D
    assert (
        p.session_trade_date(session, lunch.replace(hour=18), policies=segments) is None
    )
    research_calendars = CalendarRegistry()
    projected_session = replace(
        session,
        schedules=[
            replace(session.schedules[0], provenance=provenance(status=S.PROJECTED))
        ],
    )
    research_calendars.register_calendar(
        projected_session, version="1", published_at=PUB
    )
    assert (
        p.CalendarCalculator(research_calendars, p.RESEARCH)
        .calculate("TRADING.TEST", D, operation="session_duration", as_of=ASOF)
        .decisions[0]
        .code
        == "projection_used"
    )


def test_nested_calendar_provenance_and_no_schedule_metadata():
    calendars = registry()
    a = definition()
    composite = CompositeCalendar(
        "COMPOSITE.TEST",
        [CalendarComponent("BUSINESS.TEST", "1", a)],
        CalendarDateBasis("UTC"),
    )
    calendars.register_calendar(composite, published_at=PUB)
    assert (
        p.CalendarCalculator(calendars)
        .calculate("COMPOSITE.TEST", D, version="1", as_of=ASOF)
        .value
    )
    empty = SessionCalendar("TRADING.EMPTY", "UTC", ())
    calendars.register_calendar(empty, version="1", published_at=PUB)
    with pytest.raises(UnconfirmedCalendarError, match="mandatory"):
        p.CalendarCalculator(calendars).calculate(
            "TRADING.EMPTY", D, version="1", as_of=ASOF
        )


def test_timezone_modes_reject_or_explicitly_resolve_dst():
    repeated = datetime(2027, 10, 31, 1, 30)
    skipped = datetime(2027, 3, 28, 1, 30)
    with pytest.raises(AmbiguousLocalTimeError):
        p.localise_timestamp(repeated, "Europe/London")
    with pytest.raises(NonexistentLocalTimeError):
        p.localise_timestamp(skipped, "Europe/London")
    later = p.policy_profile(
        "research", timezone=p.TimezonePolicy("later", "shift_forward")
    )
    assert (
        p.localise_timestamp(repeated, "Europe/London", policies=later).value.hour == 1
    )
    assert (
        p.localise_timestamp(repeated, "Europe/London", policies=p.LEGACY).value.hour
        == 0
    )
    assert p.localise_timestamp(skipped, "Europe/London", policies=p.LEGACY)


def test_contexts_are_nested_exception_safe_and_async_thread_local():
    with p.using_policies("research"):
        assert p.current_policies() is not p.STRICT
        with pytest.raises(RuntimeError), p.using_policies(p.LEGACY):
            raise RuntimeError("cleanup")
        assert p.current_policies().mode == "research"
    assert p.current_policies() is p.STRICT

    async def check(mode):
        with p.using_policies(mode):
            await asyncio.sleep(0)
            return p.current_policies().mode

    async def run():
        return await asyncio.gather(check("research"), check("legacy"))

    assert asyncio.run(run()) == ["research", "legacy"]
    with p.using_policies("research"), ThreadPoolExecutor(max_workers=1) as pool:
        assert pool.submit(p.current_policies).result().mode == "strict"
    with p.using_policies(p.RESEARCH):
        assert (
            p.CalendarCalculator(registry())
            .calculate("BUSINESS.TEST", D, as_of=ASOF)
            .mode
            == "research"
        )
    with pytest.raises(InvalidConfigurationError), p.using_policies({}):
        pass


def test_overflow_recurrence_and_invalid_rule_rejection_in_all_modes():
    assert p.shift_date(D, 1).value == date(2027, 1, 5)
    with pytest.raises(OverflowError):
        p.shift_date(date.max, 1)
    clamp = p.policy_profile(date_overflow=p.DateOverflowPolicy("clamp"))
    assert (
        p.shift_date(date.max, 1, policies=clamp).decisions[0].code
        == "date_overflow_clamped"
    )
    assert p.shift_date(date.min, -1, policies=clamp).value == date.min
    with pytest.raises(TypeError):
        p.shift_date(D, True)
    assert p.recurring_date(2028, 2, 29).value == date(2028, 2, 29)
    with pytest.raises(ValueError):
        p.recurring_date(2027, 2, 29)
    for mode in ("strict", "research", "legacy"):
        skip = p.policy_profile(mode, recurrence=p.RecurrencePolicy("skip"))
        with pytest.raises(InvalidDateRuleError):
            p.recurring_date(2027, 2, 30, policies=skip)
        assert p.recurring_date(2027, 2, 29, policies=skip).value is None
    clipped = p.recurring_date(
        2027, 2, 29, policies=p.policy_profile(recurrence=p.RecurrencePolicy("clamp"))
    )
    assert (
        clipped.value == date(2027, 2, 28)
        and clipped.decisions[0].code == "recurrence_clamp"
    )


def test_holiday_collision_and_override_precedence_are_explicit():
    holidays = [
        Holiday(date(2021, 12, 25), "Christmas", calendar_id="BUSINESS.TEST"),
        Holiday(date(2021, 12, 26), "Boxing", calendar_id="BUSINESS.TEST"),
    ]
    assert [
        h.date
        for h in p.resolve_holidays(
            holidays,
            policies=p.policy_profile(holiday=p.HolidayPolicy("monday_if_weekend")),
        )
    ] == [date(2021, 12, 27), date(2021, 12, 28)]
    coincident = [Holiday(D, "A"), Holiday(D, "B")]
    with pytest.raises(HolidayCollisionError):
        p.resolve_holidays(
            coincident,
            policies=p.policy_profile(holiday=p.HolidayPolicy(collisions="raise")),
        )
    base, desk = (
        p.OverrideCandidate("base", 100, "base"),
        p.OverrideCandidate("desk", 0, "desk"),
    )
    assert p.resolve_override([base, desk]) == "desk"
    assert p.resolve_override([base, base]) == "base"
    for mode in ("strict", "research", "legacy"):
        with pytest.raises(ConflictingOverrideError):
            p.resolve_override(
                [desk, p.OverrideCandidate("desk", 0, "conflict")],
                policies=p.policy_profile(mode),
            )
    with pytest.raises(InvalidConfigurationError):
        p.resolve_override([])
    with pytest.raises(InvalidConfigurationError):
        p.resolve_override(["not scoped"])


def test_cache_size_lru_invalidation_and_disabled_caching():
    calendars = CalendarRegistry(**p.CachePolicy(max_entries=2).registry_options())
    for suffix in ("A", "B", "C"):
        calendars.register_calendar(definition("BUSINESS." + suffix))
    a = calendars.get_calendar("BUSINESS.A")
    b = calendars.get_calendar("BUSINESS.B")
    assert calendars.get_calendar("BUSINESS.A") is a
    calendars.get_calendar("BUSINESS.C")
    assert len(calendars._cache) == 2
    assert calendars.get_calendar("BUSINESS.B") is not b
    calendars.register_alias("A", "BUSINESS.A")
    assert not calendars._cache
    disabled = calendars.clone(
        **p.CachePolicy(enabled=False, max_entries=0).registry_options()
    )
    assert disabled.get_calendar("BUSINESS.A") is not disabled.get_calendar(
        "BUSINESS.A"
    )
    with pytest.raises(ValueError):
        CalendarRegistry(cache_max_entries=True)


def test_configuration_integrates_policy_profiles_and_strict_calculation_entry_point():
    data = {
        "schema_version": "1.0",
        "calendar": {
            "id": "CUSTOM.POLICY",
            "timezone": "UTC",
            "provenance": {"published_at": PUB.value.isoformat()},
            "policies": {"mode": "research", "timezone": {"ambiguous": "later"}},
        },
    }
    configured = config.compile_configuration(data)[0]
    assert configured.calculation_policies.mode == "research"
    assert configured.session_calendar.ambiguous == "later"
    assert configured.calculate(D, as_of=ASOF).value
    calendars = CalendarRegistry()
    config.load_configuration(data, registry=calendars)
    assert configured.calculate(D, registry=calendars, as_of=ASOF).mode == "research"
    strict_data = {
        "schema_version": "1.0",
        "calendar": {
            "id": "CUSTOM.STRICT",
            "timezone": "UTC",
            "provenance": {"published_at": PUB.value.isoformat()},
        },
    }
    strict = config.compile_configuration(strict_data)[0]
    assert strict.calculation_policies == p.STRICT
    with pytest.raises(UnconfirmedCalendarError):
        strict.calculate(D, as_of=ASOF)
    assert strict.calculate(D, as_of=ASOF, policies=p.RESEARCH).value
    with pytest.raises(ValueError):
        config.compile_configuration(
            {
                "schema_version": "1.0",
                "calendar": dict(
                    strict_data["calendar"],
                    policies={"timezone": {"ambiguous": "later"}},
                ),
            }
        )


@pytest.mark.parametrize("mode", ["strict", "research", "legacy"])
def test_policy_serialisation_hashes_compatibility_and_safe_schema(mode):
    profile = p.policy_profile(mode)
    wire = p.policies_to_dict(profile)
    restored = p.policies_from_json(json.dumps(wire))
    assert profile == restored and p.policy_hash(profile) == p.policy_hash(restored)
    assert (
        p.policies_from_dict(
            {
                "mode": mode,
                "ambiguous_time": profile.timezone.ambiguous.value,
                "nonexistent_time": profile.timezone.nonexistent.value,
            }
        ).timezone
        == profile.timezone
    )
    with pytest.raises(InvalidConfigurationError):
        p.policies_from_dict({"mode": mode, "unknown": True})
    ignored = p.policies_from_dict(
        {"mode": mode, "unknown": True, "session": {"unknown": True}},
        serialisation=p.SerialisationPolicy(unknown_fields="ignore"),
    )
    assert ignored == profile
    assert (
        p.policies_from_dict(
            {"schema_version": "0.9", "mode": mode},
            serialisation=p.SerialisationPolicy(compatible_versions=["0.9", "1.0"]),
        )
        == profile
    )


def test_batch_errors_raise_collect_or_mask_without_fallback_results():
    calculator = p.CalendarCalculator(registry())
    valid = {"calendar_id": "BUSINESS.TEST", "day": D, "version": "1", "as_of": ASOF}
    invalid = dict(valid, operation="invalid")
    with pytest.raises(InvalidConfigurationError):
        p.calculate_batch(calculator, [valid, invalid])
    for action in ("collect", "mask"):
        profile = p.policy_profile(batch_error=p.BatchErrorPolicy(action))
        result = p.calculate_batch(
            calculator, [valid, invalid, "bad"], policies=profile
        )
        assert result.values[0].value and result.values[1:] == (None, None)
        assert [e.index for e in result.failures] == [1, 2]
        assert result.failures[1].error_type == "TypeError"
    assert p.calculate_batch(calculator, []).values == ()
    with pytest.raises(InvalidConfigurationError):
        p.calculate_batch(None, [])


@pytest.mark.parametrize(
    "factory",
    [
        lambda: p.BusinessDayPolicy(include_start=1),
        lambda: p.BusinessDayPolicy(max_search_days=True),
        lambda: p.BusinessDayPolicy(zero_offset="guess"),
        lambda: p.TimezonePolicy("guess"),
        lambda: p.TimezonePolicy(1),
        lambda: p.HolidayPolicy("custom"),
        lambda: p.SessionPolicy(states="trading"),
        lambda: p.SessionPolicy(states=["trading", "trading"]),
        lambda: p.MissingDataPolicy("mask"),
        lambda: p.MissingDataPolicy(fallback_id="undeclared"),
        lambda: p.MissingDataPolicy("explicitly_permitted_fallback", "A", "1", ""),
        lambda: p.ProjectionPolicy(False, "invalid"),
        lambda: p.ProjectionPolicy(True, ""),
        lambda: p.OverridePolicy(precedence=["base", "desk"]),
        lambda: p.OverridePolicy(reject_unresolved=False),
        lambda: p.CachePolicy(invalidate_on_change=False),
        lambda: p.CachePolicy(max_entries=0),
        lambda: p.SerialisationPolicy(compatible_versions=[]),
        lambda: p.SerialisationPolicy(compatible_versions=["99"]),
        lambda: p.VerificationPolicy("synthetic"),
        lambda: p.CalculationPolicies(session={}),
        lambda: p.policy_profile("research", require_provenance=False),
        lambda: p.policy_profile("legacy", compatibility_notes=()),
        lambda: p.policy_profile(missing_data=fallback().missing_data),
        lambda: p.policy_profile(timezone=p.TimezonePolicy("earlier")),
        lambda: p.policy_profile(projection=p.ProjectionPolicy(True)),
        lambda: p.policy_profile(
            "research", historical=p.HistoricalPolicy(on_missing="compatibility")
        ),
        lambda: p.CalendarCalculator(None),
        lambda: p.CalendarCalculator(registry(), {}),
    ],
)
def test_invalid_or_unsafe_policy_combinations(factory):
    with pytest.raises(InvalidConfigurationError):
        factory()


@pytest.mark.parametrize(
    "payload",
    [
        {"schema_version": "99"},
        {"timezone": "bad"},
        {"timezone": {"ambiguous": "raise"}, "ambiguous_time": "raise"},
        {"session": "bad"},
        {"session": {"unknown": True}},
    ],
)
def test_invalid_policy_documents(payload):
    with pytest.raises(InvalidConfigurationError):
        p.policies_from_dict(payload)


def test_json_duplicates_limits_and_partial_configuration_patches():
    for text in (
        '{"mode":"strict","mode":"legacy"}',
        "{",
        "[" * 1100 + "]" * 1100,
        "x" * 262_145,
        b"{}",
    ):
        with pytest.raises(InvalidConfigurationError):
            p.policies_from_json(text)
    with pytest.raises(InvalidConfigurationError):
        p.policies_from_dict([])
    with pytest.raises(InvalidConfigurationError):
        p.policies_from_dict({}, serialisation={})
    with pytest.raises(InvalidConfigurationError):
        p.policies_to_dict({})
    for payload in ([], {"unknown": True}, {"session": {"unknown": True}}):
        with pytest.raises(InvalidConfigurationError):
            p.validate_policy_patch(payload)
    assert p.validate_policy_patch(
        {"session": {"unknown": True}, "unknown": True}, strict=False
    ) == {"session": {}}


def test_selected_timezone_policy_binds_schedule_and_preserves_registered_definition():
    from commodex.core.calendar.types import WeekMask

    calendars = registry()
    schedule = SessionSchedule(
        (
            SessionTemplate(
                "DST", time(1), time(4), applicable_weekdays=WeekMask.ALL_DAYS
            ),
        ),
        provenance=provenance(),
    )
    session = SessionCalendar(
        "TRADING.DST",
        "Europe/London",
        [schedule],
        business_calendar=BusinessDayCalendar(weekmask=WeekMask.ALL_DAYS),
        ambiguous="earlier",
        nonexistent="shift_forward",
    )
    calendars.register_calendar(session, version="1", published_at=PUB)
    with pytest.raises(NonexistentLocalTimeError):
        p.CalendarCalculator(calendars).calculate(
            "TRADING.DST",
            date(2027, 3, 28),
            version="1",
            as_of=ASOF,
            operation="session_for_date",
        )
    assert (
        p.CalendarCalculator(calendars, p.LEGACY)
        .calculate(
            "TRADING.DST", date(2027, 3, 28), as_of=ASOF, operation="session_for_date"
        )
        .value
    )
    assert (
        calendars.get_calendar("TRADING.DST").definition.nonexistent == "shift_forward"
    )


def test_mixed_timezone_provenance_uses_the_mapped_component_date():
    calendars = registry()
    old = SessionSchedule(
        (SessionTemplate("old", time(9), time(17)),),
        effective_to=D,
        provenance=provenance(status=S.PROJECTED),
    )
    modern = replace(old, effective_from=D, effective_to=None, provenance=provenance())
    sessions = SessionCalendar("TRADING.WEST", "America/Los_Angeles", [old, modern])
    calendars.register_calendar(sessions, version="1", published_at=PUB)
    component = CalendarComponent(
        "TRADING.WEST", "1", sessions, business_method="is_trading_day"
    )
    root = CompositeCalendar(
        "COMPOSITE.MAPPED",
        [component],
        CalendarDateBasis("Pacific/Kiritimati", "anchor_instant", time(1)),
    )
    calendars.register_calendar(root, published_at=PUB)
    with pytest.raises(UnconfirmedCalendarError):
        p.CalendarCalculator(calendars).calculate(
            "COMPOSITE.MAPPED", D, version="1", as_of=ASOF
        )
    assert (
        p.CalendarCalculator(calendars, p.RESEARCH)
        .calculate("COMPOSITE.MAPPED", D, as_of=ASOF)
        .decisions[0]
        .code
        == "projection_used"
    )


def test_shared_dependency_policy_binding_preserves_a_single_snapshot_node():
    calendars = registry()
    shared = CompositeCalendar(
        "COMPOSITE.SHARED",
        [CalendarComponent("BUSINESS.TEST", "1", definition())],
        CalendarDateBasis("UTC"),
    )
    calendars.register_calendar(shared, published_at=PUB)
    child = CalendarComponent("COMPOSITE.SHARED", "1", shared)
    left = CompositeCalendar("COMPOSITE.LEFT", [child], CalendarDateBasis("UTC"))
    right = replace(left, calendar_id="COMPOSITE.RIGHT")
    calendars.register_calendar(left, published_at=PUB)
    calendars.register_calendar(right, published_at=PUB)
    root = CompositeCalendar(
        "COMPOSITE.ROOT",
        [
            CalendarComponent("COMPOSITE.LEFT", "1", left),
            CalendarComponent("COMPOSITE.RIGHT", "1", right),
        ],
        CalendarDateBasis("UTC"),
    )
    calendars.register_calendar(root, published_at=PUB)
    assert (
        p.CalendarCalculator(calendars)
        .calculate("COMPOSITE.ROOT", D, version="1", as_of=ASOF)
        .value
    )


def test_instant_projection_requires_timezone_metadata_before_audited_evaluation():
    calendars = CalendarRegistry()
    business = BusinessDayCalendar()
    calendars.register_calendar(
        business, calendar_id="BUSINESS.UNKNOWN_ZONE", version="1", published_at=PUB
    )
    root = CompositeCalendar(
        "COMPOSITE.UNKNOWN_ZONE",
        [CalendarComponent("BUSINESS.UNKNOWN_ZONE", "1", business)],
        CalendarDateBasis("UTC", "anchor_instant"),
    )
    calendars.register_calendar(root, published_at=PUB)
    with pytest.raises(InvalidConfigurationError, match="component timezones"):
        p.CalendarCalculator(calendars).calculate(
            "COMPOSITE.UNKNOWN_ZONE", D, version="1", as_of=ASOF
        )


def test_four_mode_verification_policy_freshness_and_lifecycle_statuses():
    from commodex.core.calendar.enums import CalendarVerificationPolicy as VP
    from commodex.core.calendar.exceptions import (
        CalendarCoverageError,
        CommodityCalendarError,
    )
    from commodex.core.calendar.exchanges.registry import (
        MissingMarketCalendarError,
        require_reference,
    )
    from commodex.core.calendar.exchanges.types import ReferenceMetadata
    from commodex.core.calendar.reference import (
        ReferenceLedger,
        ReferenceRecord,
        ReferenceSource,
    )

    for mode in (VP.STRICT, VP.PERMISSIVE, VP.RESEARCH, VP.SYNTHETIC):
        vp = p.verification_policy_defaults(mode)
        assert isinstance(vp, p.VerificationPolicy)

    with pytest.raises(InvalidConfigurationError):
        p.VerificationPolicy("conflicting")

    official_prov = provenance(verification_status=V.OFFICIALLY_VERIFIED)
    assert not p.evaluate_verification_policy(
        official_prov, policy=VP.STRICT, as_of=ASOF
    )

    for bad_status, exc_cls in (
        (V.CONFLICTING, ConflictingOverrideError),
        (V.UNSUPPORTED, CalendarCoverageError),
        (V.STALE, UnconfirmedCalendarError),
        (V.SUPERSEDED, UnconfirmedCalendarError),
        (V.SOURCE_CHECKED, UnconfirmedCalendarError),
        (V.SYNTHETIC, UnconfirmedCalendarError),
    ):
        with pytest.raises(exc_cls):
            p.evaluate_verification_policy(
                provenance(verification_status=bad_status), policy=VP.STRICT, as_of=ASOF
            )

    with pytest.warns(RuntimeWarning, match="permissive"):
        decisions = p.evaluate_verification_policy(
            provenance(verification_status=V.SOURCE_CHECKED),
            policy=VP.PERMISSIVE,
            as_of=ASOF,
        )
    assert decisions[0].code == "permissive_verification"

    with pytest.warns(RuntimeWarning, match="Stale"):
        stale_age = p.evaluate_verification_policy(
            provenance(verification_status=V.INDEPENDENTLY_VERIFIED, published_at=PUB),
            policy=VP.PERMISSIVE,
            as_of=ASOF,
            max_age=timedelta(days=30),
        )
    assert stale_age[0].code == "stale_reference_permitted"

    with pytest.raises(UnconfirmedCalendarError, match="stale"):
        p.evaluate_verification_policy(
            provenance(verification_status=V.INDEPENDENTLY_VERIFIED, published_at=PUB),
            policy=VP.STRICT,
            as_of=ASOF,
            max_age=timedelta(days=30),
        )

    assert (
        p.evaluate_verification_policy(
            provenance(verification_status=V.SYNTHETIC), policy=VP.SYNTHETIC, as_of=ASOF
        )[0].code
        == "synthetic_verification"
    )
    assert (
        p.evaluate_verification_policy(
            provenance(verification_status=V.UNVERIFIED), policy=VP.RESEARCH, as_of=ASOF
        )[0].code
        == "research_verification"
    )

    # ReferenceLedger supports verification_policy enforcement cleanly
    rec = ReferenceRecord(
        "REC.SRC.1",
        "ENT.TEST",
        "operational_market",
        "1",
        "calendar_date",
        date(2026, 1, 1),
        None,
        PUB,
        PUB,
        ReferenceSource("SRC.1", "Example", "Notice"),
        {"val": 1},
        "confirmed",
        "source_checked",
    )
    ledger = ReferenceLedger((rec,))
    with pytest.raises(UnconfirmedCalendarError):
        ledger.lookup(
            "ENT.TEST",
            applicability={"calendar_date": D},
            as_of=ASOF,
            verification_policy="strict",
        )
    with pytest.warns(RuntimeWarning):
        resolved = ledger.lookup(
            "ENT.TEST",
            applicability={"calendar_date": D},
            as_of=ASOF,
            verification_policy="permissive",
        )
    assert resolved.warnings

    # Exchange market exceptions inherit from CommodityCalendarError and preserve coverage metadata
    meta = ReferenceMetadata(
        "EX.SRC",
        published_at=PUB,
        recorded_at=PUB,
        verification_status=V.INDEPENDENTLY_VERIFIED,
        projection_status=S.CONFIRMED,
        source_url="https://example.invalid/spec",
        source_content_hash="a" * 64,
        coverage_start=date(2026, 1, 1),
        coverage_end=date(2028, 12, 31),
        calendar_version="1.2.0",
    )
    with pytest.raises(MissingMarketCalendarError) as exc_info:
        require_reference(meta, date(2035, 1, 1), ASOF, strict=True)
    err = exc_info.value
    assert isinstance(err, CommodityCalendarError)
    assert isinstance(err, ValueError)
    assert err.requested_date == date(2035, 1, 1)
    assert err.version == "1.2.0"
    assert err.details["coverage_end"] == "2028-12-31"
    assert err.details["verification_policy"] == "strict"

"""Declarative date primitives, set composition and public execution contracts."""

from dataclasses import replace
from datetime import date, time

import pytest

from commodex.core.calendar import date_rules as r
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.enums import CalendarStatus
from commodex.core.calendar.exceptions import (
    CircularDateRuleError,
    DateRuleEvaluationError,
    InvalidDateRuleError,
)
from commodex.core.calendar.sessions import (
    SessionCalendar,
    SessionOverride,
    SessionSchedule,
    SessionTemplate,
)
from commodex.core.calendar.trading_days import TradingDayPolicy
from commodex.core.calendar.types import (
    CalendarProvenance,
    UTCTimestamp,
    YearMonth,
)

ANCHOR = date(2027, 3, 1)
OLD = UTCTimestamp.from_iso("2026-01-01T00:00:00Z")
NEW = UTCTimestamp.from_iso("2026-06-01T00:00:00Z")


def operational_rule():
    return r.SequenceRule(
        (
            r.MonthOffsetRule(-1),
            r.MonthEndRule(),
            r.NthLastBusinessDayRule(2),
            r.BusinessDayOffsetRule(-2),
        )
    )


def test_requested_second_last_business_day_with_operational_buffer():
    rule = operational_rule()
    result = r.explain_rule(rule, YearMonth(2027, 3))
    assert result.value == date(2027, 2, 23)
    assert [step.output for step in result.trace[:-1]] == [
        date(2027, 2, 1),
        date(2027, 2, 28),
        date(2027, 2, 25),
        date(2027, 2, 23),
    ]
    assert r.evaluate_rule(rule, YearMonth(2027, 3)) == result.value
    assert r.trace_rule_evaluation(rule, YearMonth(2027, 3)) == result.trace
    assert r.compile_rule(rule)(YearMonth(2027, 3)) == result.value


@pytest.mark.parametrize(
    "rule,expected",
    [
        (r.HalfYearStartRule(), date(2027, 1, 1)),
        (r.HalfYearEndRule(), date(2027, 6, 30)),
        (r.FixedWeekdayRule(4), date(2027, 3, 5)),
        (r.FixedWeekdayRule(0, include_start=False), date(2027, 3, 8)),
        (r.FixedWeekdayRule(4, direction="preceding"), date(2027, 2, 26)),
        (r.FixedWeekdayRule(4, direction="nearest"), date(2027, 2, 26)),
        (r.WeekOffsetRule(-1), date(2027, 2, 22)),
        (r.NthLastWeekdayRule(4, 2), date(2027, 3, 19)),
        (r.NthLastBusinessDayRule(2), date(2027, 3, 30)),
        (r.NthWeekdayRule(0, 6, period="quarter"), date(2027, 2, 8)),
        (r.NthBusinessDayRule(1, period="half_year"), date(2027, 1, 1)),
    ],
)
def test_primitive_scalar_values_and_persistence(rule, expected):
    assert r.evaluate_rule(rule, ANCHOR) == expected
    assert r.deserialise_rule(r.serialise_rule(rule)).evaluate(ANCHOR) == expected
    assert (
        r.deserialise_rule(r.serialise_rule(rule, format="dict")).evaluate(ANCHOR)
        == expected
    )


def test_half_year_boundaries_and_explicit_missing_ordinal_policies():
    assert r.HalfYearStartRule().evaluate(date(2027, 12, 1)) == date(2027, 7, 1)
    assert r.HalfYearEndRule().evaluate(date(9999, 12, 1)) == date.max
    assert r.NthWeekdayRule(0, 5, invalid="skip").evaluate(date(2027, 2, 1)) is None
    assert r.NthWeekdayRule(0, 5, invalid="clamp").evaluate(date(2027, 2, 1)) == date(
        2027, 2, 22
    )
    assert (
        r.NthWeekdayRule(0, 5, invalid="roll_forward").evaluate(date(2027, 2, 1))
        == ANCHOR
    )
    with pytest.raises(InvalidDateRuleError):
        r.NthLastBusinessDayRule(-1)
    with pytest.raises(InvalidDateRuleError):
        r.NthLastWeekdayRule(0, 0)


def test_set_compositions_evaluate_independent_branches_and_preserve_gaps():
    a, b = r.FixedDateRule(ANCHOR), r.FixedDateRule(date(2027, 3, 5))
    union = r.UnionRule((a, b, a))
    assert union.evaluate(ANCHOR) == (ANCHOR, date(2027, 3, 5))
    assert r.IntersectionRule((union, a)).evaluate(ANCHOR) == (ANCHOR,)
    assert r.DifferenceRule((union, a)).evaluate(ANCHOR) == (date(2027, 3, 5),)
    assert r.IntersectionRule((a, b)).evaluate(ANCHOR) == ()
    assert r.deserialise_rule(union.to_json()).evaluate(ANCHOR) == union.evaluate(
        ANCHOR
    )
    with pytest.raises(InvalidDateRuleError):
        r.DifferenceRule((a,))
    mixed = r.UnionRule((a, r.CutoffTimeRule(time(12))))
    with pytest.raises(InvalidDateRuleError):
        mixed.evaluate(ANCHOR)


def test_eligible_selection_constraints_and_cross_calendar_scope():
    candidates = (
        r.FixedDateRule(date(2027, 3, 6)),
        r.FixedDateRule(ANCHOR),
        r.FixedDateRule(date(2027, 3, 5)),
    )
    assert r.EarliestEligibleRule(candidates).evaluate(ANCHOR) == ANCHOR
    assert r.LatestEligibleRule(candidates).evaluate(ANCHOR) == date(2027, 3, 5)
    other = BusinessDayCalendar(holidays=frozenset({date(2027, 3, 2)}))
    scoped = r.CrossCalendarRule(r.BusinessDayOffsetRule(1), "OTHER")
    context = r.RuleContext(calendars={"OTHER": other})
    assert scoped.evaluate(ANCHOR, context=context) == date(2027, 3, 3)
    assert r.rule_from_json(scoped.to_json()).evaluate(ANCHOR, context=context) == date(
        2027, 3, 3
    )
    constrained = r.ConstraintRule(
        r.MonthStartRule(),
        earliest=r.FixedDateRule(date(2027, 3, 4)),
        violation="clamp",
    )
    assert constrained.evaluate(ANCHOR) == date(2027, 3, 4)
    with pytest.raises(InvalidDateRuleError):
        replace(constrained, violation="raise").evaluate(ANCHOR)
    with pytest.raises(InvalidDateRuleError):
        r.EarliestEligibleRule((candidates[0],)).evaluate(ANCHOR)


def product(*, projected=False, overrides=()):
    source = CalendarProvenance(
        "Synthetic product schedule",
        published_at=OLD,
        status=CalendarStatus.PROJECTED if projected else CalendarStatus.CONFIRMED,
    )
    return SessionCalendar(
        "TRADING.RULES",
        "UTC",
        (
            SessionSchedule(
                (SessionTemplate("day", time(9), time(17)),), provenance=source
            ),
        ),
        overrides=overrides,
    )


def test_trading_ordinals_use_product_sessions_and_retain_projection():
    closed = SessionOverride(
        "TRADING.RULES",
        ANCHOR,
        closed=True,
        provenance=CalendarProvenance(
            "Synthetic closure", published_at=OLD, status=CalendarStatus.CONFIRMED
        ),
    )
    cal = product(overrides=(closed,))
    assert r.NthTradingDayRule(1).evaluate(ANCHOR, cal) == date(2027, 3, 2)
    assert r.NthLastTradingDayRule(2).evaluate(ANCHOR, cal) == date(2027, 3, 30)
    assert r.TradingDayOffsetRule(1).evaluate(ANCHOR, cal) == date(2027, 3, 2)
    branch = r.ConditionalRule(
        r.RuleCondition("is_trading_day"), r.MonthStartRule(), r.MonthEndRule()
    )
    assert branch.evaluate(ANCHOR, cal) == date(2027, 3, 31)
    with pytest.raises(DateRuleEvaluationError):
        r.NthTradingDayRule(1).evaluate(ANCHOR, product(projected=True))
    research = r.RuleContext(
        calendar=product(projected=True),
        trading_policy=TradingDayPolicy(allow_projected=True),
    )
    result = r.evaluate_rule(r.NthTradingDayRule(1), ANCHOR, context=research)
    assert (
        isinstance(result, r.RuleResult)
        and result.value == ANCHOR
        and result.context["is_projected"]
    )


@pytest.mark.parametrize(
    "algorithm,expected",
    [
        ("unadjusted", date(2027, 1, 31)),
        ("following", date(2027, 2, 1)),
        ("modified_following", date(2027, 1, 29)),
        ("preceding", date(2027, 1, 29)),
        ("modified_preceding", date(2027, 1, 29)),
        ("nearest", date(2027, 2, 1)),
        ("half_month_modified_following", date(2027, 1, 29)),
        ("strict_following", date(2027, 2, 1)),
        ("strict_preceding", date(2027, 1, 29)),
        ("first_business_day", date(2027, 1, 1)),
        ("last_business_day", date(2027, 1, 29)),
        ("calendar_month_end", date(2027, 1, 31)),
        ("business_month_end", date(2027, 1, 29)),
    ],
)
def test_adjustment_rule_delegates_every_builtin_algorithm(algorithm, expected):
    assert r.AdjustmentRule(algorithm).evaluate(date(2027, 1, 31)) == expected


def test_custom_adjustment_requires_pinned_registration():
    registry = r.RuleRegistry()
    registry.register(
        "buffer",
        lambda day, context, params: day.replace(day=params["day"]),
        version="2",
    )
    custom = r.AdjustmentRule(
        "custom", custom_name="buffer", custom_version="2", parameters={"day": 3}
    )
    context = r.RuleContext(extensions=registry)
    assert custom.evaluate(ANCHOR, context=context) == date(2027, 3, 3)
    assert r.deserialise_rule(custom.to_json()).evaluate(
        ANCHOR, context=context
    ) == date(2027, 3, 3)
    with pytest.raises(InvalidDateRuleError):
        custom.evaluate(ANCHOR)
    with pytest.raises(InvalidDateRuleError):
        replace(custom, custom_version="3").evaluate(ANCHOR, context=context)


def test_graph_public_api_dependencies_cycles_and_named_anchors():
    events = {
        "delivery": r.FixedDateRule(ANCHOR),
        "expiry": r.BusinessDayOffsetRule(-2, source=r.NamedAnchorRule("delivery")),
    }
    assert r.validate_rule_graph(events)
    assert r.resolve_rule_dependencies(events) == ("delivery", "expiry")
    assert not r.detect_rule_cycles(events)
    assert r.evaluate_rules(events, ANCHOR)["expiry"] == date(2027, 2, 25)
    cyclic = {"a": r.NamedAnchorRule("b"), "b": r.NamedAnchorRule("a")}
    assert r.detect_rule_cycles(cyclic)
    with pytest.raises(CircularDateRuleError):
        r.validate_rule_graph(cyclic)
    with pytest.raises(InvalidDateRuleError):
        r.resolve_rule_dependencies({"a": r.NamedAnchorRule("missing")})


def test_historical_evaluation_excludes_later_announcements():
    notice = SessionOverride(
        "TRADING.RULES",
        ANCHOR,
        closed=True,
        provenance=CalendarProvenance(
            "Later closure", published_at=NEW, status=CalendarStatus.CONFIRMED
        ),
    )
    cal = product(overrides=(notice,))
    rule = r.NthTradingDayRule(1)
    assert r.evaluate_rule_as_of(rule, ANCHOR, OLD, cal).value == ANCHOR
    assert r.evaluate_rule_as_of(rule, ANCHOR, NEW, cal).value == date(2027, 3, 2)
    with pytest.raises(InvalidDateRuleError):
        r.evaluate_rule_as_of(
            rule, ANCHOR, NEW, context=r.RuleContext(calendar=cal, as_of=OLD)
        )


def test_compilation_and_batch_are_deterministic_scalar_equivalents():
    rule = operational_rule()
    inputs = (YearMonth(2027, 3), YearMonth(2027, 4))
    assert r.evaluate_rule_batch(rule, iter(inputs)) == tuple(
        rule.evaluate(value) for value in inputs
    )
    assert r.evaluate_rule_batch(rule, ()) == ()
    with pytest.raises(ValueError):
        r.evaluate_rule_batch(rule, inputs, max_items=1)
    plan = r.compile_rule(rule)
    assert plan == r.compile_rule(r.deserialise_rule(rule.to_json()))
    with pytest.raises(InvalidDateRuleError):
        replace(plan, definition_hash="0" * 64)
    with pytest.raises(InvalidDateRuleError):
        r.deserialise_rule('{"schema_version":1,"type":"eval","parameters":{}}')
    with pytest.raises(InvalidDateRuleError):
        r.validate_rule(r.SequenceRule((r.SequenceRule((rule,)),)), max_depth=2)

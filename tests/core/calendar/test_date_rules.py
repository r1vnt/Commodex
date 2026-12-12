"""Contractual rule composition, graph dependencies, history and safe persistence."""

import json
from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from commodex.core.calendar import date_rules as r
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.exceptions import (
    CircularDateRuleError,
    DateRuleEvaluationError,
    InvalidDateRuleError,
)
from commodex.core.calendar.protocols import DateRuleProtocol
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarOverride,
    CalendarProvenance,
    DateRange,
    UTCTimestamp,
    WeekMask,
    YearMonth,
    YearQuarter,
)

ANCHOR = date(2027, 3, 1)


def expiry():
    return r.SequenceRule(
        [
            r.MonthOffsetRule(-1),
            r.FixedDayOfMonthRule(25),
            r.AdjustmentRule("preceding"),
            r.BusinessDayOffsetRule(-3),
            r.CutoffTimeRule(time(14, 30), timezone="Europe/London"),
        ]
    )


def test_hypothetical_expiry_composition_has_a_complete_reproducible_explanation():
    rule = expiry()
    result = rule.explain(YearMonth(2027, 3))
    assert result.value == UTCTimestamp.from_iso("2027-02-22T14:30:00Z")
    assert [step.rule_type for step in result.trace] == [
        "MonthOffsetRule",
        "FixedDayOfMonthRule",
        "AdjustmentRule",
        "BusinessDayOffsetRule",
        "CutoffTimeRule",
        "SequenceRule",
    ]
    assert [step.output for step in result.trace[:4]] == [
        date(2027, 2, 1),
        date(2027, 2, 25),
        date(2027, 2, 25),
        date(2027, 2, 22),
    ]
    assert result.trace[4].details["timezone"] == "Europe/London"
    assert result.trace[4].details["local_cutoff"] == "14:30:00"
    assert result.trace[3].calendar["working_week_rules"]["weekmask"] == "1111100"
    assert len(result.definition_hash) == 64
    assert result.definition_hash == rule.explain(YearMonth(2027, 3)).definition_hash
    assert r.rule_from_json(rule.to_json()).evaluate(YearMonth(2027, 3)) == result.value
    assert json.loads(json.dumps(result.to_dict()))["schema_version"] == 1
    assert isinstance(rule, DateRuleProtocol)
    with pytest.raises(FrozenInstanceError):
        rule.rules = ()
    with pytest.raises(TypeError):
        result.trace[0].details["offset"] = 3


@pytest.mark.parametrize(
    "rule,expected",
    [
        (r.FixedDateRule(date(2024, 2, 29)), date(2024, 2, 29)),
        (r.FixedDayOfMonthRule(25), date(2027, 3, 25)),
        (r.MonthStartRule(), date(2027, 3, 1)),
        (r.MonthEndRule(), date(2027, 3, 31)),
        (r.QuarterStartRule(), date(2027, 1, 1)),
        (r.QuarterEndRule(), date(2027, 3, 31)),
        (r.YearStartRule(), date(2027, 1, 1)),
        (r.YearEndRule(), date(2027, 12, 31)),
        (r.NthWeekdayRule(0, 3), date(2027, 3, 15)),
        (r.LastWeekdayRule(4), date(2027, 3, 26)),
        (r.NthWeekdayRule(0, -2), date(2027, 3, 22)),
        (r.NthBusinessDayRule(3), date(2027, 3, 3)),
        (r.FirstBusinessDayRule(), date(2027, 3, 1)),
        (r.LastBusinessDayRule(), date(2027, 3, 31)),
        (r.NthBusinessDayRule(-1, period="quarter"), date(2027, 3, 31)),
        (r.NthBusinessDayRule(-1, period="year"), date(2027, 12, 31)),
        (r.CalendarDayOffsetRule(-1), date(2027, 2, 28)),
        (r.BusinessDayOffsetRule(-1), date(2027, 2, 26)),
        (r.MonthOffsetRule(-1), date(2027, 2, 1)),
        (r.QuarterOffsetRule(1), date(2027, 6, 1)),
        (r.YearOffsetRule(-1), date(2026, 3, 1)),
        (r.AdjustmentRule("following"), date(2027, 3, 1)),
        (
            r.MinimumDateRule(
                [r.CalendarDayOffsetRule(3), r.CalendarDayOffsetRule(-1)]
            ),
            date(2027, 2, 28),
        ),
        (
            r.MaximumDateRule(
                [r.CalendarDayOffsetRule(3), r.CalendarDayOffsetRule(-1)]
            ),
            date(2027, 3, 4),
        ),
    ],
)
def test_leaf_and_composite_rules_round_trip_as_declarative_data(rule, expected):
    assert rule.evaluate(ANCHOR) == expected
    assert r.rule_from_dict(rule.to_dict()).evaluate(ANCHOR) == expected
    assert r.inspect_rule(rule)["type"] == type(rule).__name__


def test_nested_rules_period_anchors_and_nonexistent_days_have_explicit_policies():
    assert r.BusinessDayOffsetRule(
        -3, source=r.FixedDayOfMonthRule(25, source=r.MonthOffsetRule(-1))
    ).evaluate(YearMonth(2027, 3)) == date(2027, 2, 22)
    assert r.MonthStartRule().evaluate(YearQuarter(2027, 2)) == date(2027, 4, 1)
    span = DateRange(date(2027, 3, 10), date(2027, 3, 15))
    assert r.NthBusinessDayRule(-1, period="range").evaluate(span) == date(2027, 3, 12)
    with pytest.raises(InvalidDateRuleError, match="DateRange"):
        r.NthBusinessDayRule(1, period="range").evaluate(ANCHOR)
    assert r.FixedDayOfMonthRule(31, invalid_date="clamp").evaluate(
        YearMonth(2027, 2)
    ) == date(2027, 2, 28)
    assert (
        r.FixedDayOfMonthRule(31, invalid_date="skip").evaluate(YearMonth(2027, 2))
        is None
    )
    with pytest.raises(r.InvalidRuleDateError):
        r.FixedDayOfMonthRule(31).evaluate(YearMonth(2027, 2))
    with pytest.raises(r.InvalidRuleDateError):
        r.NthWeekdayRule(0, 5).evaluate(YearMonth(2027, 2))


def test_graph_evaluation_is_topological_deterministic_and_supports_target_closure():
    definitions = {
        "expiry": r.BusinessDayOffsetRule(-3, source=r.EventRelativeRule("reference")),
        "reference": r.AdjustmentRule(
            "preceding", source=r.EventRelativeRule("prior25")
        ),
        "prior25": r.FixedDayOfMonthRule(25, source=r.MonthOffsetRule(-1)),
        "independent": r.MonthEndRule(),
    }
    graph = r.RuleGraph(definitions)
    order = graph.topological_order()
    assert order.index("prior25") < order.index("reference") < order.index("expiry")
    reversed_graph = r.RuleGraph(dict(reversed(list(definitions.items()))))
    assert order == reversed_graph.topological_order()
    result = graph.evaluate(YearMonth(2027, 3))
    assert result.events["expiry"] == date(2027, 2, 22)
    assert result.event_order == order
    assert graph.to_json() == reversed_graph.to_json()
    assert graph.evaluate(YearMonth(2027, 3), targets="expiry").event_order == (
        "prior25",
        "reference",
        "expiry",
    )
    assert graph.evaluate(ANCHOR, targets=[]).value == {}
    assert (
        r.graph_from_json(graph.to_json()).evaluate(YearMonth(2027, 3)).events
        == result.events
    )
    assert graph.inspect()["dependencies"]["expiry"] == ("reference",)
    assert r.EventRelativeRule("expiry").evaluate(
        YearMonth(2027, 3), context=r.RuleContext(events=definitions)
    ) == date(2027, 2, 22)
    assert r.EventRelativeRule("expiry", days=-1, business=True).evaluate(
        YearMonth(2027, 3), context=r.RuleContext(events=definitions)
    ) == date(2027, 2, 19)
    assert r.EventRelativeRule("expiry", days=-1).evaluate(
        YearMonth(2027, 3), context=r.RuleContext(events=definitions)
    ) == date(2027, 2, 21)


@pytest.mark.parametrize(
    "definitions",
    [
        {"a": r.EventRelativeRule("a")},
        {
            "a": r.EventRelativeRule("b"),
            "b": r.EventRelativeRule("c"),
            "c": r.EventRelativeRule("a"),
        },
        {
            "a": r.ConditionalRule(
                r.RuleCondition("weekday", 0),
                r.FixedDateRule(ANCHOR),
                r.EventRelativeRule("a"),
            )
        },
    ],
)
def test_cycles_are_rejected_even_in_conditional_branches(definitions):
    with pytest.raises(CircularDateRuleError):
        r.RuleGraph(definitions)


def test_unknown_dependencies_depth_limits_and_tampered_object_cycles_fail_boundedly():
    with pytest.raises(InvalidDateRuleError, match="Unknown event"):
        r.RuleGraph({"a": r.EventRelativeRule("missing")})
    rule = r.FixedDayOfMonthRule(25)
    for _ in range(5):
        rule = r.CalendarDayOffsetRule(0, source=rule)
    with pytest.raises(InvalidDateRuleError, match="depth"):
        rule.evaluate(ANCHOR, context=r.RuleContext(max_depth=3))
    graph = r.RuleGraph(
        {
            str(n): r.FixedDateRule(ANCHOR)
            if n == 0
            else r.EventRelativeRule(str(n - 1))
            for n in range(5)
        }
    )
    with pytest.raises(InvalidDateRuleError, match="depth"):
        graph.evaluate(ANCHOR, context=r.RuleContext(max_depth=3))
    broken = r.CalendarDayOffsetRule(0)
    object.__setattr__(broken, "source", broken)
    with pytest.raises(CircularDateRuleError):
        broken.dependencies()


def test_cross_calendar_scopes_are_inherited_and_explicit_child_selectors_override_them():
    a = BusinessDayCalendar(holidays=[date(2027, 3, 2)])
    b = BusinessDayCalendar(holidays=[date(2027, 3, 3)])
    context = r.RuleContext(calendars={"A": a, "B": b})
    rule = r.SequenceRule(
        [r.BusinessDayOffsetRule(1), r.BusinessDayOffsetRule(1, calendar_id="B")],
        calendar_id="A",
    )
    result = rule.explain(ANCHOR, context=context)
    assert result.value == date(2027, 3, 4)
    assert [step.calendar["id"] for step in result.trace] == ["A", "B", "A"]
    with pytest.raises(InvalidDateRuleError, match="Unknown calendar"):
        r.BusinessDayOffsetRule(1, calendar_id="unknown").evaluate(ANCHOR)
    from commodex.core.calendar.enums import CalendarStatus
    from commodex.core.calendar.sessions import (
        SessionCalendar,
        SessionSchedule,
        SessionTemplate,
    )

    trading = SessionCalendar(
        "TRADING.EXCHANGE",
        "UTC",
        (
            SessionSchedule(
                (
                    SessionTemplate(
                        "regular",
                        time(9),
                        time(17),
                        applicable_weekdays=WeekMask(
                            (True, False, True, False, True, False, False)
                        ),
                    ),
                ),
                provenance=CalendarProvenance(
                    "Synthetic confirmed schedule", status=CalendarStatus.CONFIRMED
                ),
            ),
        ),
    )
    assert r.TradingDayOffsetRule(2).evaluate(ANCHOR, trading) == date(2027, 3, 5)
    with pytest.raises(InvalidDateRuleError, match="is_trading_day"):
        r.TradingDayOffsetRule(1).evaluate(ANCHOR)


@pytest.mark.parametrize(
    "kind,value,name,expected",
    [
        ("is_business_day", None, None, True),
        ("is_holiday", None, None, False),
        ("is_weekend", None, None, False),
        ("weekday", 0, None, True),
        ("parameter_equals", "power", "product", True),
        ("event_before", None, "future", True),
        ("event_after", None, "future", False),
    ],
)
def test_conditions_are_serialisable_and_only_selected_branches_execute(
    kind, value, name, expected
):
    context = r.RuleContext(
        parameters={"product": "power"}, events={"future": r.CalendarDayOffsetRule(1)}
    )
    rule = r.ConditionalRule(
        r.RuleCondition(kind, value, name),
        r.CalendarDayOffsetRule(2),
        r.CalendarDayOffsetRule(-2),
    )
    result = rule.explain(ANCHOR, context=context)
    assert result.value == ANCHOR + timedelta(days=2 if expected else -2)
    assert result.trace[-1].details["selected_branch"] == (
        "if_true" if expected else "if_false"
    )
    assert (
        r.rule_from_json(rule.to_json()).evaluate(ANCHOR, context=context)
        == result.value
    )
    assert len(
        [step for step in result.trace if step.rule_type == "CalendarDayOffsetRule"]
    ) == (2 if kind.startswith("event_") else 1)


def test_conditions_and_applicability_do_not_silently_fill_missing_contract_metadata():
    with pytest.raises(InvalidDateRuleError, match="Missing condition parameter"):
        r.ConditionalRule(
            r.RuleCondition("parameter_equals", "power", "product"),
            r.MonthStartRule(),
            r.MonthEndRule(),
        ).evaluate(ANCHOR)
    applicability = r.RuleApplicability(
        date(2027, 1, 1),
        date(2028, 1, 1),
        months=(3,),
        weekdays=(0,),
        parameters={"product": "power"},
    )
    rule = r.MonthOffsetRule(-1, applicability=applicability)
    assert rule.evaluate(
        ANCHOR, context=r.RuleContext(parameters={"product": "power"})
    ) == date(2027, 2, 1)
    for anchor, context in [
        (date(2026, 3, 1), r.RuleContext()),
        (date(2027, 4, 1), r.RuleContext()),
        (date(2027, 3, 2), r.RuleContext()),
        (ANCHOR, r.RuleContext()),
    ]:
        with pytest.raises(InvalidDateRuleError, match="not applicable"):
            rule.evaluate(anchor, context=context)
    assert r.rule_from_json(rule.to_json()).evaluate(
        ANCHOR, context=r.RuleContext(parameters={"product": "power"})
    ) == date(2027, 2, 1)


def amendments():
    return (
        r.RuleAmendment(
            "v1",
            r.FixedDayOfMonthRule(20),
            date(2027, 1, 1),
            UTCTimestamp.from_iso("2026-01-01T00:00:00Z"),
            "synthetic bulletin 1",
        ),
        r.RuleAmendment(
            "v2",
            r.FixedDayOfMonthRule(22),
            date(2027, 1, 1),
            UTCTimestamp.from_iso("2026-06-01T00:00:00Z"),
            "synthetic bulletin 2",
            date(2028, 1, 1),
        ),
    )


def test_published_amendments_are_effective_dated_and_historical_views_are_reproducible():
    rule = r.OverrideRule(r.FixedDayOfMonthRule(10), amendments())
    old = r.RuleContext(as_of=UTCTimestamp.from_iso("2026-03-01T00:00:00Z"))
    new = r.RuleContext(as_of=UTCTimestamp.from_iso("2026-06-01T00:00:00Z"))
    assert rule.evaluate(ANCHOR, context=old) == date(2027, 3, 20)
    result = rule.explain(ANCHOR, context=new)
    assert result.value == date(2027, 3, 22)
    assert result.trace[-1].details["version"] == "v2"
    assert result.trace[-1].details["source"] == "synthetic bulletin 2"
    assert rule.evaluate(date(2026, 12, 1), context=new) == date(2026, 12, 10)
    assert rule.evaluate(date(2028, 1, 1), context=new) == date(2028, 1, 20)
    assert rule.evaluate(ANCHOR) == date(
        2027, 3, 22
    )  # Latest declared, not wall-clock now.
    assert rule.evaluate(
        date(2026, 12, 1), context=r.RuleContext(effective_date=ANCHOR)
    ) == date(2026, 12, 22)
    assert r.rule_from_json(rule.to_json()).evaluate(ANCHOR, context=old) == date(
        2027, 3, 20
    )
    effective = r.EffectiveDatedRule(amendments())
    assert effective.evaluate(ANCHOR, context=old) == date(2027, 3, 20)
    with pytest.raises(InvalidDateRuleError, match="No published"):
        effective.evaluate(date(2026, 1, 1), context=old)
    a = amendments()[0]
    conflict = r.RuleAmendment(
        "conflict",
        r.MonthEndRule(),
        a.effective_from,
        a.published_at,
        "conflicting synthetic source",
    )
    with pytest.raises(InvalidDateRuleError, match="Conflicting amendments"):
        r.OverrideRule(r.MonthStartRule(), [a, conflict]).evaluate(ANCHOR)


def test_calendar_recurrences_retain_contract_invalid_date_and_adjustment_policies():
    span = DateRange(date(2027, 1, 1), date(2027, 5, 1))
    rule = r.RecurrenceRule(r.FixedDayOfMonthRule(31), invalid_date="skip")
    result = rule.explain(span)
    assert result.value == (date(2027, 1, 31), date(2027, 3, 31))
    assert any(step.status == "skipped" for step in result.trace)
    assert (
        r.RecurrenceRule(r.FixedDayOfMonthRule(31, invalid_date="skip")).evaluate(span)
        == result.value
    )
    assert r.RecurrenceRule(r.FixedDayOfMonthRule(31, invalid_date="clamp")).evaluate(
        span
    ) == (date(2027, 1, 31), date(2027, 2, 28), date(2027, 3, 31), date(2027, 4, 30))
    with pytest.raises(r.InvalidRuleDateError):
        r.RecurrenceRule(r.FixedDayOfMonthRule(31)).evaluate(span)
    assert r.RecurrenceRule(frequency="daily", interval=2, count=3).evaluate(span) == (
        date(2027, 1, 1),
        date(2027, 1, 3),
        date(2027, 1, 5),
    )
    assert r.RecurrenceRule(frequency="weekly", interval=2, count=2).evaluate(span) == (
        date(2027, 1, 1),
        date(2027, 1, 15),
    )
    assert r.RecurrenceRule(frequency="quarterly").evaluate(
        DateRange(date(2027, 1, 1), date(2028, 1, 1))
    ) == tuple(date(2027, month, 1) for month in (1, 4, 7, 10))
    assert r.RecurrenceRule(frequency="yearly").evaluate(
        DateRange(date(2026, 1, 1), date(2029, 1, 1))
    ) == tuple(date(year, 1, 1) for year in (2026, 2027, 2028))
    assert r.RecurrenceRule().evaluate(YearQuarter(2027, 1)) == (
        date(2027, 1, 1),
        date(2027, 2, 1),
        date(2027, 3, 1),
    )
    assert (
        r.RecurrenceRule(start=date(2027, 3, 1), end=date(2027, 3, 1)).evaluate(ANCHOR)
        == ()
    )
    assert r.RecurrenceRule().evaluate(ANCHOR) == (ANCHOR,)
    assert r.RecurrenceRule(
        r.FixedDateRule(ANCHOR),
        start=ANCHOR,
        end=date(2027, 3, 5),
        frequency="daily",
        count=2,
    ).evaluate(ANCHOR) == (ANCHOR,)
    with pytest.raises(InvalidDateRuleError, match="candidate bound"):
        r.RecurrenceRule(frequency="daily", max_occurrences=2).evaluate(span)
    assert r.rule_from_json(rule.to_json()).evaluate(span) == result.value


def test_cutoffs_preserve_local_time_and_require_explicit_dst_resolution():
    value = r.CutoffTimeRule(time(14, 30), timezone="Europe/London").evaluate(
        date(2027, 7, 1)
    )
    assert value == UTCTimestamp.from_iso("2027-07-01T13:30:00Z")
    with pytest.raises(DateRuleEvaluationError) as caught:
        r.CutoffTimeRule(time(1, 30), timezone="Europe/London").evaluate(
            date(2026, 10, 25)
        )
    assert caught.value.__cause__ is not None
    early = r.CutoffTimeRule(
        time(1, 30), timezone="Europe/London", ambiguous="earlier"
    ).evaluate(date(2026, 10, 25))
    late = r.CutoffTimeRule(
        time(1, 30), timezone="Europe/London", ambiguous="later"
    ).evaluate(date(2026, 10, 25))
    assert late - early == timedelta(hours=1)
    with pytest.raises(DateRuleEvaluationError):
        r.CutoffTimeRule(time(1, 30), timezone="Europe/London").evaluate(
            date(2026, 3, 29)
        )
    assert isinstance(
        r.CutoffTimeRule(
            time(1, 30), timezone="Europe/London", nonexistent="shift_forward"
        ).evaluate(date(2026, 3, 29)),
        UTCTimestamp,
    )
    series = r.CutoffTimeRule(
        time(14, 30), source=r.RecurrenceRule(frequency="daily", count=2)
    )
    assert series.evaluate(ANCHOR) == (
        UTCTimestamp.from_iso("2027-03-01T14:30:00Z"),
        UTCTimestamp.from_iso("2027-03-02T14:30:00Z"),
    )


def test_registered_extensions_are_pinned_serialisable_and_have_explicit_dependencies():
    registry = r.RuleRegistry()
    registry.register(
        "offset",
        lambda anchor, context, parameters: (
            context.event_values["base"] + timedelta(days=parameters["days"])
        ),
        version="v1",
    )
    rule = r.CustomDateRule(
        "offset",
        {"days": 2, "rate": Decimal("1.5"), "$rule": "literal user data"},
        version="v1",
        event_dependencies=["base"],
    )
    context = r.RuleContext(
        extensions=registry, events={"base": r.FixedDateRule(ANCHOR)}
    )
    result = rule.explain(ANCHOR, context=context)
    assert result.value == date(2027, 3, 3)
    assert result.trace[-1].details["extension_version"] == "v1"
    assert (
        r.rule_from_json(rule.to_json()).evaluate(ANCHOR, context=context)
        == result.value
    )
    with pytest.raises(InvalidDateRuleError, match="not registered"):
        r.CustomDateRule("missing").evaluate(ANCHOR)
    with pytest.raises(InvalidDateRuleError, match="version"):
        r.CustomDateRule("offset", version="wrong").evaluate(ANCHOR, context=context)
    with pytest.raises(InvalidDateRuleError, match="already registered"):
        registry.register("offset", lambda a, c, p: a)
    registry.register("datetime", lambda a, c, p: datetime(2027, 3, 1, tzinfo=UTC))
    assert r.CustomDateRule("datetime").evaluate(
        ANCHOR, context=r.RuleContext(extensions=registry)
    ) == UTCTimestamp.from_iso("2027-03-01T00:00:00Z")
    with pytest.raises(TypeError):
        registry.register("bad", object())


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {"schema_version": 2, "type": "FixedDateRule", "parameters": {}},
        {"schema_version": True, "type": "FixedDateRule", "parameters": {}},
        {"schema_version": 1, "type": "os.system", "parameters": {}},
        {
            "schema_version": 1,
            "type": "FixedDateRule",
            "parameters": {"unexpected": "x"},
        },
        {
            "schema_version": 1,
            "type": "FixedDateRule",
            "parameters": {"value": {"$type": "pickle", "value": "x"}},
        },
    ],
)
def test_unknown_or_corrupt_schemas_do_not_load_executable_payloads(payload):
    with pytest.raises(InvalidDateRuleError):
        r.rule_from_dict(payload)


def test_malformed_json_duplicate_keys_and_excessive_depth_are_rejected():
    for reader in (r.rule_from_json, r.graph_from_json):
        for payload in (
            "{broken",
            '{"schema_version":1,"schema_version":1}',
            "x" * 1_000_001,
            None,
        ):
            with pytest.raises(InvalidDateRuleError):
                reader(payload)
    rule = r.CalendarDayOffsetRule(
        1, source=r.CalendarDayOffsetRule(1, source=r.MonthStartRule())
    )
    with pytest.raises(InvalidDateRuleError, match="depth"):
        r.rule_from_dict(rule.to_dict(), max_depth=2)
    for payload in ({}, {"schema_version": 1, "events": []}):
        with pytest.raises(InvalidDateRuleError):
            r.graph_from_dict(payload)


@pytest.mark.parametrize(
    "factory",
    [
        lambda: r.FixedDateRule(datetime(2027, 1, 1)),
        lambda: r.FixedDayOfMonthRule(0),
        lambda: r.NthWeekdayRule(7),
        lambda: r.NthWeekdayRule(0, 0),
        lambda: r.NthBusinessDayRule(0),
        lambda: r.CalendarDayOffsetRule(True),
        lambda: r.MonthOffsetRule(True),
        lambda: r.CutoffTimeRule(time(1, tzinfo=UTC)),
        lambda: r.SequenceRule([]),
        lambda: r.SequenceRule([object()]),
        lambda: r.RuleCondition("unknown"),
        lambda: r.RuleCondition("weekday", 7),
        lambda: r.RuleApplicability(date(2028, 1, 1), date(2027, 1, 1)),
        lambda: r.RuleApplicability(months=(13,)),
        lambda: r.RecurrenceRule(interval=0),
        lambda: r.RecurrenceRule(frequency="rfc-string"),
        lambda: r.RecurrenceRule(start=date(2028, 1, 1), end=ANCHOR),
        lambda: r.CustomDateRule(""),
        lambda: r.CustomDateRule("x", {"bad": float("nan")}),
        lambda: r.CustomDateRule("x", {"object": object()}),
        lambda: r.CustomDateRule("x", {1: "not a string key"}),
        lambda: r.CustomDateRule("x", "not a mapping"),
        lambda: r.RuleContext(max_depth=0),
        lambda: r.RuleContext(max_depth=129),
        lambda: r.RuleContext(max_search_days=0),
        lambda: r.RuleContext(as_of=datetime(2027, 1, 1)),
        lambda: r.RuleContext(extensions=object()),
        lambda: r.RuleContext(events={"a": object()}),
        lambda: r.RuleContext(parameters=[]),
        lambda: r.RuleContext(calendars={"a": None, " a": None}),
        lambda: r.RuleContext(events={"a": r.MonthStartRule(), " a": r.MonthEndRule()}),
        lambda: r.RuleGraph({"a": object()}),
        lambda: r.RuleGraph({"a": r.MonthStartRule(), " a": r.MonthEndRule()}),
        lambda: r.MonthStartRule(source=object()),
        lambda: r.MonthStartRule(applicability="x"),
        lambda: r.ConditionalRule(object(), r.MonthStartRule(), r.MonthEndRule()),
        lambda: r.RuleAmendment(
            "a", object(), ANCHOR, UTCTimestamp.from_iso("2026-01-01T00:00:00Z"), "test"
        ),
        lambda: r.EffectiveDatedRule([]),
        lambda: r.EffectiveDatedRule([amendments()[0], amendments()[0]]),
    ],
)
def test_rule_construction_validates_configuration_before_evaluation(factory):
    with pytest.raises((TypeError, ValueError)):
        factory()


def test_definition_snapshots_apply_the_same_as_of_to_holidays_and_rule_amendments():
    old = UTCTimestamp.from_iso("2026-03-01T00:00:00Z")
    new = UTCTimestamp.from_iso("2026-07-01T00:00:00Z")
    closure = CalendarOverride(
        date(2027, 3, 2),
        "synthetic future closure",
        published_at=UTCTimestamp.from_iso("2026-06-01T00:00:00Z"),
    )
    calendar = CalendarDefinition(
        "SYNTHETIC_NY",
        "Synthetic calendar",
        "business",
        "America/New_York",
        WeekMask.MON_FRI,
        (),
        (),
        (closure,),
        date(2027, 1, 1),
        None,
        "test-1",
        CalendarProvenance("synthetic rule tests"),
    )
    rule = r.BusinessDayOffsetRule(1)
    assert rule.evaluate(
        ANCHOR, context=r.RuleContext(calendar=calendar, as_of=old)
    ) == date(2027, 3, 2)
    assert rule.evaluate(
        ANCHOR, context=r.RuleContext(calendar=calendar, as_of=new)
    ) == date(2027, 3, 3)
    assert (
        rule.explain(ANCHOR, calendar).trace[-1].calendar["definition_hash"]
        == calendar.definition_hash()
    )
    snapshot = calendar.snapshot(old)
    result = rule.explain(ANCHOR, context=r.RuleContext(calendar=snapshot, as_of=old))
    assert result.trace[-1].calendar["snapshot_hash"] == snapshot.snapshot_hash
    assert r.CutoffTimeRule(time(14, 30)).evaluate(
        ANCHOR, context=r.RuleContext(calendar=calendar, as_of=old)
    ) == UTCTimestamp.from_iso("2027-03-01T19:30:00Z")
    with pytest.raises(InvalidDateRuleError, match="snapshot as_of conflicts"):
        rule.evaluate(ANCHOR, context=r.RuleContext(calendar=snapshot, as_of=new))


def test_timestamp_date_projection_uses_the_selected_calendar_zone():
    calendar = SimpleNamespace(timezone="America/New_York", version="test")
    utc = UTCTimestamp.from_iso("2027-03-01T01:00:00Z")  # Sunday in New York.
    rule = r.ConditionalRule(
        r.RuleCondition("weekday", 6, calendar_id="NY"),
        r.FixedDateRule(date(2027, 2, 28)),
        r.FixedDateRule(ANCHOR),
    )
    assert rule.evaluate(
        utc, context=r.RuleContext(calendars={"NY": calendar})
    ) == date(2027, 2, 28)
    context = r.RuleContext(calendar=calendar)
    next_date = r.CalendarDayOffsetRule(1, source=r.CutoffTimeRule(time(23)))
    assert next_date.evaluate(ANCHOR, context=context) == date(2027, 3, 2)
    assert r.MonthStartRule().evaluate(utc, context=context) == date(2027, 2, 1)
    assert r.RuleCondition("is_business_day", calendar_id="A").calendar_id == "A"


def test_diamond_graph_waits_for_every_dependency_and_contexts_cannot_override_graph_definitions():
    graph = r.RuleGraph(
        {
            "root": r.FixedDateRule(ANCHOR),
            "left": r.EventRelativeRule("root", 1),
            "right": r.EventRelativeRule("root", 2),
            "finish": r.MaximumDateRule(
                [r.EventRelativeRule("left"), r.EventRelativeRule("right")]
            ),
        }
    )
    assert graph.topological_order() == ("root", "left", "right", "finish")
    assert graph.evaluate(ANCHOR).value["finish"] == date(2027, 3, 3)
    with pytest.raises(InvalidDateRuleError, match="own event definitions"):
        graph.evaluate(
            ANCHOR, context=r.RuleContext(events={"extra": r.MonthStartRule()})
        )
    for context, calendar in [
        ("bad-context", None),
        (r.RuleContext(), BusinessDayCalendar()),
    ]:
        with pytest.raises(TypeError):
            r.MonthStartRule().evaluate(ANCHOR, calendar, context=context)


def test_recurrence_bounds_and_unrelated_errors_are_never_silently_skipped():
    span = DateRange(ANCHOR, date(2029, 1, 1))
    assert r.RecurrenceRule(frequency="yearly", interval=5).evaluate(span) == ()
    assert r.RecurrenceRule(
        frequency="yearly", interval=5, start=date(2027, 1, 1)
    ).evaluate(span) == (date(2027, 1, 1),)
    with pytest.raises(InvalidDateRuleError, match="scalar dates"):
        r.RecurrenceRule(r.CutoffTimeRule(time(12))).evaluate(YearMonth(2027, 3))
    registry = r.RuleRegistry()

    def fail(anchor, context, parameters):
        raise RuntimeError("synthetic provider failure")

    registry.register("fail", fail)
    with pytest.raises(DateRuleEvaluationError) as caught:
        r.RecurrenceRule(r.CustomDateRule("fail"), invalid_date="skip").evaluate(
            span, context=r.RuleContext(extensions=registry)
        )
    assert isinstance(caught.value.__cause__, RuntimeError)
    assert caught.value.details["trace"][-1]["status"] == "error"


@pytest.mark.parametrize(
    "rule",
    [
        r.MinimumDateRule([r.MonthStartRule(), r.CutoffTimeRule(time(12))]),
        r.MaximumDateRule(
            [r.FixedDayOfMonthRule(31, invalid_date="skip"), r.MonthStartRule()]
        ),
    ],
)
def test_extrema_reject_incompatible_or_missing_dates(rule):
    with pytest.raises(InvalidDateRuleError, match="homogeneous scalar"):
        rule.evaluate(YearMonth(2027, 2))


def test_custom_results_are_typed_and_scoped_and_non_serialisable_code_is_rejected():
    registry = r.RuleRegistry()
    calendar = BusinessDayCalendar(holidays=[date(2027, 3, 2)])
    registry.register(
        "scoped", lambda anchor, context, p: context.calendar.adjust(date(2027, 3, 2))
    )
    assert r.CustomDateRule("scoped", calendar_id="C").evaluate(
        ANCHOR, context=r.RuleContext(calendars={"C": calendar}, extensions=registry)
    ) == date(2027, 3, 3)
    for name, value in [
        ("number", 1),
        ("mixed", (ANCHOR, UTCTimestamp.from_iso("2027-03-01T00:00:00Z"))),
        ("nested", ((ANCHOR,),)),
        ("none-in-series", (None,)),
    ]:
        registry.register(name, lambda a, c, p, output=value: output)
        with pytest.raises(InvalidDateRuleError):
            r.CustomDateRule(name).evaluate(
                ANCHOR, context=r.RuleContext(extensions=registry)
            )
    registry.register("list", lambda a, c, p: [ANCHOR, date(2027, 3, 2)])
    assert r.CustomDateRule("list").evaluate(
        ANCHOR, context=r.RuleContext(extensions=registry)
    ) == (ANCHOR, date(2027, 3, 2))
    with pytest.raises(InvalidDateRuleError):
        r._encode(object())
    with pytest.raises(InvalidDateRuleError):
        r._encode(float("nan"))
    with pytest.raises(TypeError):
        r.inspect_rule(object())
    with pytest.raises(InvalidDateRuleError):
        r.SequenceRule(
            [r.FixedDayOfMonthRule(31, invalid_date="skip"), r.CalendarDayOffsetRule(1)]
        ).evaluate(YearMonth(2027, 2))


def test_temporal_parameter_tags_round_trip_and_parameter_nesting_is_bounded():
    payload = {
        "range": DateRange(ANCHOR, date(2027, 4, 1)),
        "quarter": YearQuarter(2027, 1),
        "month": YearMonth(2027, 3),
        "days": [1, 2],
        "$map": {"literal": True},
    }
    rule = r.CustomDateRule("placeholder", payload)
    restored = r.rule_from_json(rule.to_json())
    assert restored.parameters == rule.parameters
    nested = {"$map": {"child": {"$map": {"child": {"$map": {"child": 1}}}}}}
    malformed = r.CustomDateRule("placeholder").to_dict()
    malformed["parameters"]["parameters"] = nested
    with pytest.raises(InvalidDateRuleError, match="nesting depth"):
        r.rule_from_dict(malformed, max_depth=1)
    deep = r.MonthStartRule()
    for _ in range(35):
        deep = r.CalendarDayOffsetRule(0, source=deep)
    assert r.rule_from_json(deep.to_json(), max_depth=64).evaluate(ANCHOR) == ANCHOR


def test_runtime_extension_guards_cover_dynamic_recursion_and_faulty_engine_calls():
    class Dynamic(r.Rule):
        def _apply(self, e, anchor, depth, details):
            return e.run(Dynamic(), anchor, depth + 1)

    class Cyclic(r.Rule):
        def _apply(self, e, anchor, depth, details):
            return e.run(self, anchor, depth + 1)

    class BadChild(r.Rule):
        def _apply(self, e, anchor, depth, details):
            return e.run(object(), anchor, depth + 1)

    with pytest.raises(InvalidDateRuleError, match="maximum recursion depth"):
        Dynamic().evaluate(ANCHOR, context=r.RuleContext(max_depth=3))
    with pytest.raises(CircularDateRuleError):
        Cyclic().evaluate(ANCHOR)
    with pytest.raises(DateRuleEvaluationError) as caught:
        BadChild().evaluate(ANCHOR)
    assert isinstance(caught.value.__cause__, TypeError)
    with pytest.raises(DateRuleEvaluationError) as caught:
        r.Rule().evaluate(ANCHOR)
    assert isinstance(caught.value.__cause__, NotImplementedError)
    evaluator = r._Evaluation(r.RuleContext())
    assert evaluator.run(r.FixedDateRule(ANCHOR), ANCHOR, 1) == ANCHOR
    broken = r.MonthStartRule()
    object.__setattr__(broken, "source", broken)
    with pytest.raises(CircularDateRuleError):
        broken.to_dict()


@pytest.mark.parametrize(
    "factory",
    [
        lambda: r.RuleApplicability(parameters=[]),
        lambda: r.EventRelativeRule("a", business="yes"),
        lambda: r.RuleContext(events=[]),
        lambda: r.RuleContext(calendars=[]),
        lambda: r.RuleGraph([]),
    ],
)
def test_context_and_flag_types_are_explicit(factory):
    with pytest.raises((ValueError, TypeError)):
        factory()

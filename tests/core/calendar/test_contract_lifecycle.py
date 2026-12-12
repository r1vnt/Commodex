"""Synthetic contract fixtures test semantics; they do not certify exchange rules."""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime, time, timedelta

import pytest

from commodex.core.calendar import contract_dates as cd
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.date_rules import (
    AdjustmentRule,
    BusinessDayOffsetRule,
    CalendarDayOffsetRule,
    EventRelativeRule,
    FixedDayOfMonthRule,
    MonthOffsetRule,
    SequenceRule,
)
from commodex.core.calendar.expiry.product_rules import (
    build_product_rule_template,
    product_rule_context,
)
from commodex.core.calendar.expiry.rule_registry import ExpiryRuleRegistry
from commodex.core.calendar.types import UTCTimestamp, YearMonth


def utc(year=2026, month=12, day=5, hour=12):
    return UTCTimestamp(datetime(year, month, day, hour, tzinfo=UTC))


def rule(kind="LTD", **kwargs):
    return cd.ContractDateRule("r." + kind, "TEST", kind, **kwargs)


def setup_registry(
    *rules, windows=(), constraints=(), settlement_method="unknown", contracts=()
):
    contract = cd.ContractReference("TEST.2027-03", "TEST", YearMonth(2027, 3))
    registry = ExpiryRuleRegistry()
    definition = cd.LifecycleDefinition(
        "TEST",
        tuple(r.rule_id for r in rules),
        windows=windows,
        constraints=constraints,
        settlement_method=settlement_method,
        published_at=utc(day=1),
        recorded_at=utc(day=1),
    )
    registry.register_many(
        rules=rules, definitions=(definition,), contracts=(contract, *contracts)
    )
    return contract, registry


def calculate(contract, registry, **kwargs):
    return cd.get_contract_lifecycle(
        contract, registry=registry, strict=False, **kwargs
    )


def fixed(kind, value, **kwargs):
    return rule(kind, anchor=cd.ContractAnchor("explicit_date", value=value), **kwargs)


def test_composition_has_hand_calculated_date_and_trace():
    calculation = SequenceRule(
        (
            MonthOffsetRule(-1),
            FixedDayOfMonthRule(25),
            AdjustmentRule("preceding"),
            BusinessDayOffsetRule(-3),
        )
    )
    contract, registry = setup_registry(
        rule(calculation=calculation, calendar_id="WEEKDAYS")
    )
    result = calculate(
        contract,
        registry,
        context=cd.LifecycleContext(calendars={"WEEKDAYS": BusinessDayCalendar()}),
    )
    assert cd.get_last_trade_date(result) == date(2027, 2, 22)
    assert cd.get_contract_event(result, "LTD").precision == cd.TemporalPrecision.DATE
    assert cd.get_contract_event(result, "LTD").trace
    assert cd.validate_contract_lifecycle(result)
    with pytest.raises(cd.MissingLifecycleInput):
        cd.event_value(result, "LTD", precision="timestamp")


def test_date_only_cannot_become_an_elapsed_expiry():
    contract, registry = setup_registry(fixed("EXP", date(2027, 2, 22)))
    result = calculate(contract, registry)
    with pytest.raises(cd.MissingLifecycleInput):
        cd.time_to_expiry(result, utc())
    assert cd.calendar_days_to_event(result, "EXP", date(2027, 2, 20)) == 2
    assert cd.LifecycleState.UNKNOWN in cd.get_lifecycle_state(result, utc())


@pytest.mark.parametrize(
    ("zone", "month", "expected_hour"),
    [("Europe/London", 1, 17), ("Europe/London", 7, 16), ("America/New_York", 7, 21)],
)
def test_explicit_local_cutoff_preserves_absolute_instant(zone, month, expected_hour):
    contract, registry = setup_registry(
        fixed(
            "EXP",
            date(2027, month, 15),
            cutoff=cd.CutoffRule(
                "fixed_local_time", local_time=time(17), timezone=zone
            ),
        )
    )
    result = calculate(contract, registry)
    event = cd.get_contract_event(result, "EXP")
    assert event.value == utc(2027, month, 15, expected_hour)
    assert event.timezone == zone and event.timezone_version
    assert cd.time_to_expiry(
        result, event.value - timedelta(microseconds=1)
    ) == timedelta(microseconds=1)


def test_fixed_offset_and_utc_cutoffs_are_explicit():
    contract, registry = setup_registry(
        fixed(
            "EXP",
            date(2027, 3, 1),
            cutoff=cd.CutoffRule(
                "fixed_offset_time", local_time=time(17), offset=timedelta(hours=2)
            ),
        )
    )
    assert cd.get_expiration(calculate(contract, registry)) == utc(2027, 3, 1, 15)
    with pytest.raises(cd.LifecycleError):
        cd.CutoffRule("fixed_offset_time", local_time=time(17))
    with pytest.raises(cd.LifecycleError):
        cd.CutoffRule("fixed_local_time", local_time=time(17))


@pytest.mark.parametrize(
    ("day", "clock"),
    [(date(2027, 3, 28), time(1, 30)), (date(2027, 10, 31), time(1, 30))],
)
def test_dst_gaps_and_folds_are_not_silently_resolved(day, clock):
    contract, registry = setup_registry(
        fixed(
            "EXP",
            day,
            cutoff=cd.CutoffRule(
                "fixed_local_time", local_time=clock, timezone="Europe/London"
            ),
        )
    )
    with pytest.raises(ValueError):
        calculate(contract, registry)


def test_external_input_stays_partial_until_published_and_recorded():
    external = cd.ContractAnchor("external_event", key="invoice")
    contract, registry = setup_registry(
        rule("PAY", anchor=external, calculation=CalendarDayOffsetRule(10))
    )
    record = cd.ExternalEventRecord(
        "invoice", date(2026, 12, 1), utc(day=10), utc(day=12)
    )
    context = cd.LifecycleContext(external_events=(record,))
    before = calculate(contract, registry, context=context, as_of=utc(day=11))
    # Unknown rule publication must also remain unavailable historically.
    assert cd.get_contract_event(before, "PAY").value is None
    published_rule = replace(
        registry.snapshot().rules[0], published_at=utc(day=1), recorded_at=utc(day=1)
    )
    contract, registry = setup_registry(published_rule)
    before = calculate(contract, registry, context=context, as_of=utc(day=11))
    after = calculate(contract, registry, context=context, as_of=utc(day=12))
    assert before.completeness == cd.LifecycleCompleteness.UNRESOLVED
    assert cd.get_payment_date(after) == date(2026, 12, 11)


def test_partial_graph_recalculates_external_dependants():
    contract, registry = setup_registry(
        rule("INVOICE", anchor=cd.ContractAnchor("external_event", key="invoice")),
        rule(
            "PAY",
            anchor=cd.ContractAnchor(
                "contract_event", event=cd.EventReference("INVOICE")
            ),
            calculation=CalendarDayOffsetRule(10),
        ),
    )
    graph = cd.build_lifecycle_graph(contract, registry=registry, strict=False)
    assert graph.evaluate().completeness == cd.LifecycleCompleteness.UNRESOLVED
    record = cd.ExternalEventRecord("invoice", date(2027, 2, 1), utc(), utc())
    result = cd.recalculate_affected_events(
        graph,
        [("external", "invoice", 0)],
        context=cd.LifecycleContext(external_events=(record,)),
    )
    assert cd.get_payment_date(result) == date(2027, 2, 11)
    assert result.completeness == cd.LifecycleCompleteness.COMPLETE


def test_cross_contract_dependencies_and_cycles():
    parent = cd.ContractReference("PARENT", "OTHER", YearMonth(2027, 3))
    contract, registry = setup_registry(
        rule(
            "EXP",
            anchor=cd.ContractAnchor(
                "underlying_event", event=cd.EventReference("LTD")
            ),
        )
    )
    contract = replace(contract, underlying_contract_ids=("PARENT",))
    # A fresh registry avoids changing previously published identities.
    registry = ExpiryRuleRegistry()
    option_rule = rule(
        "EXP",
        anchor=cd.ContractAnchor("underlying_event", event=cd.EventReference("LTD")),
    )
    parent_rule = cd.ContractDateRule(
        "parent",
        "OTHER",
        "LTD",
        anchor=cd.ContractAnchor("explicit_date", value=date(2027, 2, 10)),
    )
    registry.register_many(
        rules=(option_rule, parent_rule),
        contracts=(contract, parent),
        definitions=(
            cd.LifecycleDefinition("TEST", ("r.EXP",)),
            cd.LifecycleDefinition("OTHER", ("parent",)),
        ),
    )
    assert cd.get_expiration(calculate(contract, registry)) == date(2027, 2, 10)
    cyclic = replace(
        parent_rule,
        anchor=cd.ContractAnchor(
            "contract_event",
            event=cd.EventReference("EXP", contract_id=contract.contract_id),
        ),
    )
    cycle_registry = ExpiryRuleRegistry()
    cycle_registry.register_many(
        rules=(option_rule, cyclic),
        contracts=(contract, parent),
        definitions=registry.snapshot().definitions,
    )
    with pytest.raises(cd.LifecycleError, match="Circular"):
        calculate(contract, cycle_registry)


def test_named_dependencies_use_existing_declarative_engine():
    contract, registry = setup_registry(
        fixed("FND", date(2027, 2, 10)),
        rule(
            "EXP",
            calculation=EventRelativeRule("notice", days=-2),
            named_dependencies=(("notice", cd.EventReference("FND")),),
        ),
    )
    assert cd.get_expiration(calculate(contract, registry)) == date(2027, 2, 8)


def test_historical_rule_selection_excludes_future_amendments():
    original = fixed(
        "LTD",
        date(2027, 2, 22),
        version="1",
        published_at=utc(day=1),
        recorded_at=utc(day=1),
    )
    amended = replace(
        original,
        version="2",
        anchor=cd.ContractAnchor("explicit_date", value=date(2027, 2, 19)),
        published_at=utc(day=10),
        recorded_at=utc(day=12),
    )
    contract, registry = setup_registry(original)
    registry.register_rule(amended)
    assert cd.get_last_trade_date(
        calculate(contract, registry, as_of=utc(day=5))
    ) == date(2027, 2, 22)
    assert cd.get_last_trade_date(
        calculate(contract, registry, as_of=utc(day=11))
    ) == date(2027, 2, 22)
    assert cd.get_last_trade_date(
        calculate(contract, registry, as_of=utc(day=12))
    ) == date(2027, 2, 19)
    assert cd.get_last_trade_date(
        calculate(contract, registry, as_of=utc(day=12), recorded_as_of=utc(day=11))
    ) == date(2027, 2, 22)


@pytest.mark.parametrize(
    "policy",
    ["freeze_at_listing", "freeze_unless_official_override", "freeze_unless_invalid"],
)
def test_listing_snapshots_preserve_original_dates_and_versions(policy):
    contract, registry = setup_registry(fixed("LTD", date(2027, 2, 19)))
    original = cd.get_contract_event(calculate(contract, registry), "LTD")
    original = replace(
        original, rule_version="original", calendar_versions=(("CAL", "old"),)
    )
    contract, registry = setup_registry(
        fixed("LTD", date(2027, 2, 22), amendment_policy=policy)
    )
    registry.register_listing(
        cd.ListingSnapshot(contract.contract_id, "listing-1", utc(), (original,))
    )
    context = cd.LifecycleContext(listed_event_is_valid=lambda *args: True)
    event = cd.get_contract_event(calculate(contract, registry, context=context), "LTD")
    assert event.value == date(2027, 2, 19)
    assert event.rule_version == "original" and event.calendar_versions == (
        ("CAL", "old"),
    )


def test_frozen_invalid_requires_explicit_validity_and_can_recalculate():
    contract, registry = setup_registry(fixed("LTD", date(2027, 2, 19)))
    original = cd.get_contract_event(calculate(contract, registry), "LTD")
    contract, registry = setup_registry(
        fixed("LTD", date(2027, 2, 22), amendment_policy="freeze_unless_invalid")
    )
    registry.register_listing(
        cd.ListingSnapshot(contract.contract_id, "v1", utc(), (original,))
    )
    assert cd.get_contract_event(calculate(contract, registry), "LTD").value is None
    assert cd.get_last_trade_date(
        calculate(
            contract,
            registry,
            context=cd.LifecycleContext(listed_event_is_valid=lambda *args: False),
        )
    ) == date(2027, 2, 22)


def test_override_conflicts_supersession_and_original_value_checks():
    contract, registry = setup_registry(fixed("LTD", date(2027, 2, 22)))
    first = cd.ContractOverride(
        "o1",
        contract.contract_id,
        "LTD",
        date(2027, 2, 19),
        "synthetic amendment",
        utc(),
        utc(),
        utc(),
        original_value=date(2027, 2, 22),
    )
    registry.register_override(first)
    result = calculate(contract, registry)
    assert cd.get_last_trade_date(result) == date(2027, 2, 19)
    assert result.applied_overrides == ("o1",)
    second = replace(
        first,
        override_id="o2",
        replacement_value=date(2027, 2, 18),
        original_value=None,
    )
    registry.register_override(second)
    with pytest.raises(cd.LifecycleError, match="conflict"):
        calculate(contract, registry)
    fresh = ExpiryRuleRegistry()
    fresh.register_many(
        rules=registry.snapshot().rules,
        definitions=registry.snapshot().definitions,
        contracts=(contract,),
        overrides=(first, replace(second, supersedes=("o1",))),
    )
    assert cd.get_last_trade_date(calculate(contract, fresh)) == date(2027, 2, 18)


def test_no_global_first_notice_vs_last_trade_order_is_assumed():
    contract, registry = setup_registry(
        fixed("FND", date(2027, 2, 1)), fixed("LTD", date(2027, 2, 22))
    )
    assert (
        calculate(contract, registry).completeness == cd.LifecycleCompleteness.COMPLETE
    )
    constraint = cd.EventConstraint(
        cd.EventReference("LTD"), "<", cd.EventReference("FND")
    )
    contract, registry = setup_registry(
        fixed("FND", date(2027, 2, 1)),
        fixed("LTD", date(2027, 2, 22)),
        constraints=(constraint,),
    )
    with pytest.raises(cd.LifecycleError, match="constraint"):
        calculate(contract, registry)


def test_disjoint_windows_do_not_fill_gap_and_states_can_coexist():
    rules = (
        fixed("FTD", date(2027, 2, 1)),
        fixed("LTD", date(2027, 2, 5)),
        fixed("FND", date(2027, 2, 3)),
        fixed("LND", date(2027, 2, 4)),
        fixed("FDD", date(2027, 2, 8)),
        fixed("LDD", date(2027, 2, 10)),
    )
    windows = (
        cd.LifecycleWindowRule(
            "trading", cd.EventReference("FTD"), cd.EventReference("LTD")
        ),
        cd.LifecycleWindowRule(
            "notice", cd.EventReference("FND"), cd.EventReference("LND")
        ),
        cd.LifecycleWindowRule(
            "trading", cd.EventReference("FDD"), cd.EventReference("LDD")
        ),
    )
    contract, registry = setup_registry(*rules, windows=windows)
    lifecycle = calculate(contract, registry)
    intervals = cd.get_contract_window_set(lifecycle, "trading")
    assert len(intervals.intervals) == 2 and not intervals.contains(date(2027, 2, 6))
    assert {
        cd.LifecycleState.TRADING,
        cd.LifecycleState.NOTICE_ELIGIBLE,
    } <= cd.get_lifecycle_state(lifecycle, date(2027, 2, 3))


def test_cash_contract_has_no_implicit_notice_risk():
    contract, registry = setup_registry(
        fixed("EXP", date(2027, 2, 1)), settlement_method="cash"
    )
    assert (
        cd.notice_risk(
            calculate(contract, registry), date(2027, 1, 1), position_side="long"
        )["eligible"]
        is False
    )


def test_atomic_registration_freeze_snapshot_and_hash():
    contract, registry = setup_registry(rule())
    snapshot, digest = registry.snapshot(), registry.registry_hash()
    with pytest.raises(cd.LifecycleError):
        registry.register_many(
            rules=(rule(),), contracts=(replace(contract, contract_id="NEW"),)
        )
    assert registry.snapshot() is snapshot and registry.registry_hash() == digest
    registry.freeze()
    with pytest.raises(cd.LifecycleError):
        registry.register_contract(replace(contract, contract_id="NEW"))
    clone = registry.clone()
    clone.register_contract(replace(contract, contract_id="NEW"))
    assert clone.registry_hash() != digest and registry.registry_hash() == digest
    with pytest.raises(FrozenInstanceError):
        snapshot.rules = ()


def test_strict_rejects_unverified_rules_and_missing_as_of():
    contract, registry = setup_registry(rule())
    with pytest.raises(cd.MissingLifecycleInput):
        cd.get_contract_lifecycle(contract, registry=registry)
    with pytest.raises(cd.MissingLifecycleInput):
        cd.get_contract_lifecycle(contract, registry=registry, as_of=utc())


@pytest.mark.parametrize(
    ("family", "expected"),
    [
        ("nymex_wti", date(2027, 2, 22)),
        ("ice_wti", date(2027, 2, 19)),
        ("ice_brent", date(2027, 1, 29)),
        ("corn", date(2027, 3, 12)),
        ("gold", date(2027, 3, 29)),
        ("nbp", date(2027, 2, 25)),
    ],
)
def test_research_templates_on_synthetic_weekdays(family, expected):
    template = build_product_rule_template(
        family, product_id="TEST", calendar_id="WEEKDAYS"
    )
    contract = cd.ContractReference("TEST.2027-03", "TEST", YearMonth(2027, 3))
    registry = ExpiryRuleRegistry()
    registry.register_many(
        rules=template.rules, definitions=(template.definition,), contracts=(contract,)
    )
    context = cd.LifecycleContext(
        calendars={"WEEKDAYS": BusinessDayCalendar()},
        rule_context=product_rule_context(),
    )
    assert (
        cd.get_last_trade_date(calculate(contract, registry, context=context))
        == expected
    )
    assert all(r.verification_status == "unverified" for r in template.rules)


def test_safe_serialisation_round_trip_preserves_precision_hash_and_tenor():
    from commodex.core.calendar.serialisation import dumps, loads

    contract, registry = setup_registry(
        fixed(
            "EXP",
            date(2027, 2, 1),
            cutoff=cd.CutoffRule("fixed_utc_time", local_time=time(17)),
        )
    )
    lifecycle = calculate(contract, registry)
    restored = loads(dumps(lifecycle))
    assert restored == lifecycle and restored.content_hash == lifecycle.content_hash
    assert isinstance(restored.events[0].value, UTCTimestamp)
    assert loads(dumps(registry.snapshot())) == registry.snapshot()


def test_batch_uses_scalar_engine_and_returns_individual_failures():
    from commodex.core.calendar.lifecycle.batch import (
        get_contract_events_batch,
        get_contract_lifecycles_batch,
    )

    contract, registry = setup_registry(fixed("LTD", date(2027, 2, 22)))
    batch = get_contract_lifecycles_batch(
        [contract, contract],
        calculation_options={"registry": registry, "strict": False},
    )
    assert batch[0] == batch[1] == calculate(contract, registry)
    events = get_contract_events_batch(batch, ["LTD", "LTD"])
    assert [e.value for e in events] == [date(2027, 2, 22)] * 2

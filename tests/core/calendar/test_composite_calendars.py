"""Calendar algebra, date-basis projection, dependency and absolute-time tests."""

from dataclasses import FrozenInstanceError, dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from itertools import product

import pytest

from commodex.core.calendar import composite_calendars as c
from commodex.core.calendar.business_days import BusinessDayCalendar, add_business_days
from commodex.core.calendar.enums import CalendarStatus, SessionState
from commodex.core.calendar.exceptions import InvalidCalendarError
from commodex.core.calendar.sessions import (
    SessionCalendar,
    SessionOverride,
    SessionSchedule,
    SessionTemplate,
)
from commodex.core.calendar.types import (
    CalendarProvenance,
    DateRange,
    IntervalSet,
    TimeInterval,
    UTCTimestamp,
)

D = date(2027, 1, 4)
BASIS = c.CalendarDateBasis("UTC")
PUB = datetime(2026, 1, 1, tzinfo=UTC)


def at(hour, day=D):
    return datetime.combine(day, time(hour), UTC)


def window(a, b):
    return TimeInterval(UTCTimestamp(at(a)), UTCTimestamp(at(b)))


@dataclass(frozen=True)
class Flags:
    calendar_id: str
    flag: bool
    version: str = "v1"
    timezone: str = "UTC"

    def is_business_day(self, day):
        return self.flag

    def is_settlement_day(self, day):
        return self.flag

    def is_trading_day(self, day):
        return self.flag

    def is_holiday(self, day):
        return not self.flag


def component(identifier, flag=True, **kwargs):
    return c.CalendarComponent(identifier, "v1", Flags(identifier, flag), **kwargs)


def composite(flags=(True, False), **kwargs):
    values = {
        "calendar_id": "joint",
        "components": tuple(component(str(i), flag) for i, flag in enumerate(flags)),
        "date_basis": BASIS,
    }
    values.update(kwargs)
    return c.CompositeCalendar(**values)


@pytest.mark.parametrize("flags", list(product((False, True), repeat=3)))
def test_n_calendar_boolean_identities(flags):
    joint = composite(flags)
    either = replace(joint, operation="union")
    assert joint.is_business_day(D) == all(flags)
    assert either.is_business_day(D) == any(flags)
    assert joint.is_holiday(D) == (not all(flags))
    assert either.is_holiday(D) == (not any(flags))
    for k in (1, 2, 3):
        threshold = replace(joint, operation="k_of_n", k=k)
        assert threshold.is_business_day(D) == (sum(flags) >= k)
    assert replace(joint, operation="k_of_n", k=1).is_business_day(
        D
    ) == either.is_business_day(D)
    assert replace(joint, operation="k_of_n", k=3).is_business_day(
        D
    ) == joint.is_business_day(D)


@pytest.mark.parametrize("flags", list(product((False, True), repeat=2)))
def test_binary_difference_xor_and_custom(flags):
    difference = composite(flags, operation="difference")
    xor = replace(difference, operation="symmetric_difference")
    assert difference.is_business_day(D) == (flags[0] and not flags[1])
    assert xor.is_business_day(D) == (flags[0] != flags[1])
    custom = composite(
        flags,
        operation="custom",
        predicate=lambda values: values[0] or not values[1],
        predicate_id="explicit",
        predicate_version="2",
    )
    assert custom.is_business_day(D) == (flags[0] or not flags[1])
    assert custom.is_holiday(D) == (not (flags[0] or not flags[1]))


def test_joint_settlement_and_holiday_exclusion_are_explicit():
    parts = (component("A"), component("B", False))
    settlement = c.combine_settlement_calendars("settlement", parts, date_basis=BASIS)
    holidays = c.combine_holiday_calendars("holidays", parts, date_basis=BASIS)
    assert not settlement.is_settlement_day(D)
    assert not settlement.is_trading_day(D)
    assert holidays.is_holiday(D)
    assert c.combine_calendars(
        "any", parts, date_basis=BASIS, operation="union"
    ).is_business_day(D)
    business = BusinessDayCalendar(holidays=frozenset({D}))
    explicit = c.CalendarComponent(
        "cash", "2027", business, settlement_method="is_business_day"
    )
    joint = c.combine_settlement_calendars("cash-joint", [explicit], date_basis=BASIS)
    assert not joint.is_settlement_day(D) and joint.is_settlement_day(
        D + timedelta(days=1)
    )
    missing = c.CalendarComponent("cash", "2027", business)
    with pytest.raises(InvalidCalendarError, match="explicit is_settlement_day"):
        replace(joint, components=[missing]).is_settlement_day(D)
    assert add_business_days(D, 1, joint) == D + timedelta(days=1)


def test_nested_composites_shared_dependencies_and_auditable_versions():
    shared = component("shared")
    left = c.CompositeCalendar(
        "left", [shared, component("L", False)], BASIS, operation="union", version="L2"
    )
    right = c.CompositeCalendar("right", [shared, component("R")], BASIS, version="R3")
    root = c.CompositeCalendar(
        "root",
        [
            c.CalendarComponent("left", "L2", left),
            c.CalendarComponent("right", "R3", right),
        ],
        BASIS,
    )
    result = c.evaluate_date(root, D)
    assert result.eligible and result.version == "1"
    assert result.components[0].components[0].calendar_id == "shared"
    graph = c.dependency_graph(root)
    assert graph[("root", "1")] == (("left", "L2"), ("right", "R3"))
    assert graph[("shared", "v1")] == ()
    assert len(c.component_versions(root)) == 6
    fingerprint = c.calendar_fingerprint(root)
    assert len(fingerprint) == 64 and fingerprint == c.calendar_fingerprint(root)
    assert fingerprint != c.calendar_fingerprint(replace(root, version="2"))
    assert fingerprint != c.calendar_fingerprint(
        replace(root, date_basis=c.CalendarDateBasis("Europe/London"))
    )
    with pytest.raises(FrozenInstanceError):
        root.version = "changed"


def test_cycles_depth_conflicting_snapshots_and_version_drift():
    leaf = component("leaf")
    child = c.CompositeCalendar("child", [leaf], BASIS)
    descriptor = c.CalendarComponent("child", "1", child)
    with pytest.raises(InvalidCalendarError, match="depth"):
        c.CompositeCalendar("shallow", [descriptor], BASIS, max_depth=1)
    root = c.CompositeCalendar("root", [descriptor], BASIS)
    cyclic = c.CalendarComponent("root", "1", object())
    object.__setattr__(cyclic, "calendar", root)
    object.__setattr__(child, "components", (cyclic,))
    with pytest.raises(InvalidCalendarError, match="Circular"):
        root.is_business_day(D)
    conflicting = c.CompositeCalendar("other", [component("leaf", False)], BASIS)
    clean = c.CompositeCalendar("child", [leaf], BASIS)
    with pytest.raises(InvalidCalendarError, match="Conflicting definitions"):
        c.CompositeCalendar(
            "root",
            [
                c.CalendarComponent("child", "1", clean),
                c.CalendarComponent("other", "1", conflicting),
            ],
            BASIS,
        )
    parts = [component("mutable")]
    calendar = c.CompositeCalendar("root", parts, BASIS)
    object.__setattr__(parts[0].calendar, "version", "v2")
    with pytest.raises(InvalidCalendarError, match="pinned"):
        calendar.is_business_day(D)


def test_shared_date_labels_vs_shared_instants_and_nested_anchor_preservation():
    class DateFlag:
        def is_business_day(self, day):
            return day == D

    east = c.CalendarComponent("east", "1", DateFlag(), timezone="Pacific/Kiritimati")
    west = c.CalendarComponent("west", "1", DateFlag(), timezone="America/Los_Angeles")
    civil = c.CompositeCalendar(
        "civil", [east, west], c.CalendarDateBasis("Pacific/Kiritimati")
    )
    assert civil.is_business_day(D)
    anchored = replace(
        civil,
        date_basis=c.CalendarDateBasis("Pacific/Kiritimati", "anchor_instant", time(1)),
    )
    result = c.evaluate_date(anchored, D)
    assert not result.eligible
    assert [r.date for r in result.components] == [D, D - timedelta(days=1)]
    nested = c.CompositeCalendar(
        "nested",
        [east],
        c.CalendarDateBasis("America/Los_Angeles", "anchor_instant", time(1)),
    )
    root = replace(anchored, components=[c.CalendarComponent("nested", "1", nested)])
    # The original eastern 01:00 anchor survives; the western local date is NOT
    # re-anchored at 01:00, which would incorrectly move the eastern leaf back a day.
    assert root.is_business_day(D)
    assert c.evaluate_date(root, D).components[0].date == D - timedelta(days=1)
    same_child = replace(nested, date_basis=c.CalendarDateBasis("America/Los_Angeles"))
    assert not replace(
        root, components=[c.CalendarComponent("nested", "1", same_child)]
    ).is_business_day(D)
    no_timezone = c.CalendarComponent("unknown", "1", DateFlag())
    with pytest.raises(InvalidCalendarError, match="every component timezone"):
        replace(anchored, components=[no_timezone]).is_business_day(D)


def test_as_of_propagation_static_snapshots_and_internal_exception_propagation():
    class Published:
        def is_business_day(self, day, *, as_of=None):
            return as_of == UTCTimestamp(PUB)

    provider = c.CalendarComponent("published", "1", Published())
    calendar = c.CompositeCalendar("root", [provider, component("static")], BASIS)
    assert calendar.is_business_day(D, as_of=PUB)
    assert not calendar.is_business_day(D)

    class KeywordProvider:
        def is_business_day(self, day, **kwargs):
            return kwargs["as_of"] == UTCTimestamp(PUB)

    assert replace(
        calendar, components=[c.CalendarComponent("kw", "1", KeywordProvider())]
    ).is_business_day(D, as_of=PUB)

    class Broken:
        def is_business_day(self, day, *, as_of=None):
            raise TypeError("provider defect")

    broken = c.CalendarComponent("broken", "1", Broken())
    with pytest.raises(TypeError, match="provider defect"):
        replace(
            calendar, components=[component("yes"), broken], operation="union"
        ).is_business_day(D, as_of=PUB)

    class InvalidBool:
        def is_business_day(self, day):
            return 1

    with pytest.raises(TypeError, match="must return bool"):
        replace(
            calendar, components=[c.CalendarComponent("bad", "1", InvalidBool())]
        ).is_business_day(D)
    with pytest.raises(TypeError, match="must return bool"):
        composite(
            operation="custom",
            predicate=lambda flags: 1,
            predicate_id="bad",
            predicate_version="1",
        ).is_business_day(D)


def trading_component(identifier, a, b, *, timezone_name="UTC", interruption=False):
    source = CalendarProvenance(
        "Synthetic",
        source_version="1",
        published_at=UTCTimestamp(PUB),
        status=CalendarStatus.CONFIRMED,
    )
    templates = (
        SessionTemplate("pre-open", time(a - 1), time(a), state=SessionState.PRE_OPEN),
        SessionTemplate("continuous", time(a), time(b)),
    )
    overrides = (
        (
            SessionOverride(
                identifier, D, interruptions=[window(14, 15)], provenance=source
            ),
        )
        if interruption
        else ()
    )
    calendar = SessionCalendar(
        identifier,
        timezone_name,
        [SessionSchedule(templates, provenance=source)],
        overrides=overrides,
    )
    return c.CalendarComponent(identifier, "schedule-v1", calendar)


def test_mixed_timezone_absolute_session_intersection_and_union():
    london = trading_component("London", 9, 17, timezone_name="Europe/London")
    new_york = trading_component(
        "NewYork", 9, 17, timezone_name="America/New_York", interruption=True
    )
    calendar = c.CompositeCalendar("overlap", [london, new_york], BASIS)
    result = c.combine_sessions(calendar, at(0), at(23), as_of=PUB)
    assert result.intervals == (window(15, 17),)
    assert c.session_union(calendar, at(0), at(23)).intervals == (window(9, 22),)
    assert (
        c.session_intersection(
            replace(calendar, operation="union"), at(0), at(23)
        ).intervals
        == result.intervals
    )
    assert calendar.session_intervals(
        at(0), at(23), permission="order_entry"
    ).intervals == (window(13, 14), window(15, 17))
    assert not calendar.session_intervals(at(14), at(14)).intervals
    assert not calendar.session_intervals(at(0), at(8)).intervals
    # The civil basis changes date projection only; UTC session windows are unchanged.
    assert (
        replace(
            calendar, date_basis=c.CalendarDateBasis("Asia/Tokyo", "anchor_instant")
        ).session_intervals(at(0), at(23))
        == result
    )
    with pytest.raises(ValueError, match="permission"):
        c.combine_sessions(calendar, at(0), at(23), permission=None)
    with pytest.raises(ValueError, match="permission"):
        london.calendar.session_intervals(at(0), at(23), permission="bad")


def test_nested_session_combinations_thresholds_and_custom_complements():
    a, b, third = (
        trading_component("A", 9, 13),
        trading_component("B", 11, 15),
        trading_component("C", 12, 17),
    )
    base = c.CompositeCalendar("base", [a, b], BASIS)
    child = c.CalendarComponent("base", "1", base)
    nested = c.CompositeCalendar("nested", [child, third], BASIS, operation="union")
    assert nested.session_intervals(at(0), at(23)).intervals == (window(11, 17),)
    threshold = c.CompositeCalendar(
        "threshold", [a, b, third], BASIS, operation="k_of_n", k=2
    )
    assert threshold.session_intervals(at(0), at(23)).intervals == (window(11, 15),)
    assert replace(base, operation="difference").session_intervals(
        at(0), at(23)
    ).intervals == (window(9, 11),)
    assert replace(base, operation="symmetric_difference").session_intervals(
        at(0), at(23)
    ).intervals == (window(9, 11), window(13, 15))
    custom = replace(
        base,
        operation="custom",
        predicate=lambda flags: not any(flags),
        predicate_id="outside",
        predicate_version="1",
    )
    assert custom.session_intervals(at(0), at(23)).intervals == (
        window(0, 9),
        window(15, 23),
    )
    assert c.session_union(custom, at(0), at(23)).intervals == (window(9, 15),)
    assert c.session_intersection(threshold, at(0), at(23)).intervals == (
        window(12, 13),
    )


def test_raw_session_providers_are_clipped_normalised_and_type_checked():
    class Raw:
        def session_intervals(self, start, end, *, permission):
            return (window(8, 12), window(10, 14))

    descriptor = c.CalendarComponent("raw", "1", Raw())
    calendar = c.CompositeCalendar("raw-joint", [descriptor], BASIS)
    assert calendar.session_intervals(at(9), at(13)).intervals == (window(9, 13),)

    class Bad:
        def session_intervals(self, start, end, *, permission):
            return IntervalSet((DateRange(D, D + timedelta(days=1)),))

    with pytest.raises(TypeError, match="absolute"):
        replace(
            calendar, components=[c.CalendarComponent("bad", "1", Bad())]
        ).session_intervals(at(9), at(13))
    with pytest.raises(InvalidCalendarError, match="session_intervals"):
        composite().session_intervals(at(9), at(13))


@pytest.mark.parametrize(
    "factory,error",
    [
        (lambda: c.CalendarDateBasis("UTC", "implicit"), ValueError),
        (lambda: c.CalendarDateBasis("UTC", anchor_time="12:00"), TypeError),
        (
            lambda: c.CalendarDateBasis("UTC", anchor_time=time(12, tzinfo=UTC)),
            TypeError,
        ),
        (lambda: c.CalendarComponent("", "1", object()), ValueError),
        (lambda: c.CalendarComponent("x", "", object()), ValueError),
        (
            lambda: c.CalendarComponent("x", "1", object(), business_method="_private"),
            ValueError,
        ),
        (
            lambda: c.CalendarComponent("different", "v1", Flags("original", True)),
            InvalidCalendarError,
        ),
        (
            lambda: c.CalendarComponent("x", "v2", Flags("x", True)),
            InvalidCalendarError,
        ),
        (lambda: component("x", timezone="Asia/Tokyo"), InvalidCalendarError),
        (lambda: composite(date_basis=None), TypeError),
        (lambda: composite(max_depth=True), ValueError),
        (lambda: composite(components=[]), InvalidCalendarError),
        (lambda: composite(components=[None]), InvalidCalendarError),
        (
            lambda: composite(components=[component("dup"), component("dup")]),
            InvalidCalendarError,
        ),
        (
            lambda: composite([True, True, False], operation="difference"),
            InvalidCalendarError,
        ),
        (lambda: composite(operation="k_of_n", k=0), ValueError),
        (lambda: composite(operation="k_of_n", k=True), ValueError),
        (lambda: composite(operation="k_of_n", k=3), ValueError),
        (lambda: composite(k=1), ValueError),
        (lambda: composite(operation="custom"), TypeError),
        (
            lambda: composite(operation="custom", predicate=lambda flags: True),
            ValueError,
        ),
        (lambda: composite(predicate_id="unused"), ValueError),
        (lambda: composite().is_business_day(datetime(2027, 1, 4)), TypeError),
        (lambda: c.evaluate_date(composite(), D, kind="delivery"), ValueError),
    ],
)
def test_configuration_and_query_validation(factory, error):
    with pytest.raises(error):
        factory()


def test_nested_interface_mappings_and_duplicate_alias_votes():
    leaf = component("cash", settlement_method="is_holiday")
    child = c.CompositeCalendar("child", [leaf], BASIS)
    assert not child.is_settlement_day(D) and child.is_business_day(D)
    descriptor = c.CalendarComponent(
        "child", "1", child, settlement_method="is_business_day"
    )
    root = c.CompositeCalendar("root", [descriptor], BASIS)
    assert root.is_settlement_day(D)
    assert c.evaluate_date(root, D, kind="settlement").components[0].kind == "business"
    with pytest.raises(InvalidCalendarError, match="canonical"):
        replace(descriptor, session_method="is_business_day")
    with pytest.raises(InvalidCalendarError, match="canonical"):
        replace(descriptor, business_method="custom_method")
    shared = BusinessDayCalendar()
    with pytest.raises(InvalidCalendarError, match="multiple votes"):
        c.CompositeCalendar(
            "aliases",
            [
                c.CalendarComponent("a", "1", shared),
                c.CalendarComponent("b", "1", shared),
            ],
            BASIS,
        )


def test_shared_subgraphs_are_evaluated_once_per_query():
    class Counter:
        def __init__(self):
            self.dates = self.sessions = 0

        def is_business_day(self, day):
            self.dates += 1
            return True

        def session_intervals(self, start, end, *, permission):
            self.sessions += 1
            return [window(9, 17)]

    provider = Counter()
    shared = c.CompositeCalendar(
        "shared-node", [c.CalendarComponent("counter", "1", provider)], BASIS
    )
    shared_descriptor = c.CalendarComponent("shared-node", "1", shared)
    left = c.CompositeCalendar("L", [shared_descriptor], BASIS)
    right = c.CompositeCalendar("R", [shared_descriptor], BASIS)
    root = c.CompositeCalendar(
        "root",
        [c.CalendarComponent("L", "1", left), c.CalendarComponent("R", "1", right)],
        BASIS,
    )
    assert root.is_business_day(D) and provider.dates == 1
    assert root.session_intervals(at(0), at(23)).intervals == (window(9, 17),)
    assert provider.sessions == 1
    # No global memo: a subsequent query re-reads the selected provider snapshot.
    assert root.is_business_day(D) and provider.dates == 2

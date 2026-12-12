"""Contract lifecycle facade. Contractual deadlines are separate from roll decisions."""

from .lifecycle.enums import *
from .lifecycle.event_graphs import (
    LifecycleGraph,
    build_lifecycle_graph,
    detect_circular_dependencies,
    evaluate_contract_event,
    evaluate_lifecycle_graph,
    explain_event_dependency,
    get_event_dependants,
    get_event_dependencies,
    invalidate_dependent_events,
    recalculate_affected_events,
    resolve_event_dependencies,
    resolve_external_dependencies,
    topological_sort_events,
    trace_lifecycle_evaluation,
    validate_lifecycle_graph,
)
from .lifecycle.queries import (
    business_days_to_event,
    calendar_days_to_event,
    event_value,
    get_contract_event,
    get_contract_event_window,
    get_contract_events,
    get_contract_window_set,
    get_elapsed_lifecycle_duration,
    get_lifecycle_coverage,
    get_lifecycle_state,
    get_next_lifecycle_event,
    notice_risk,
    remaining_event_window,
    time_to_event,
    trading_days_to_event,
    trading_hours_to_event,
    validate_contract_lifecycle,
)
from .lifecycle.types import (
    ContractAnchor,
    ContractDateRule,
    ContractEvent,
    ContractLifecycle,
    ContractOverride,
    ContractReference,
    CutoffRule,
    EventConstraint,
    EventReference,
    ExternalEventRecord,
    LifecycleContext,
    LifecycleDefinition,
    LifecycleError,
    LifecycleWindow,
    LifecycleWindowRule,
    ListingSnapshot,
    MissingLifecycleInput,
)


def get_contract_lifecycle(contract, **kwargs):
    return LifecycleGraph(contract, **kwargs).evaluate()


def get_contract_lifecycle_as_of(contract, as_of, **kwargs):
    return get_contract_lifecycle(contract, as_of=as_of, **kwargs)


def _getter(event_type, precision=None):
    def get(lifecycle, **kwargs):
        return event_value(lifecycle, event_type, precision=precision, **kwargs)

    return get


get_first_trade_date = _getter("FTD", "date")
get_last_trade_date = _getter("LTD", "date")
get_last_trade_timestamp = _getter("LTT", "timestamp")
get_first_notice_date = _getter("FND", "date")
get_last_notice_date = _getter("LND", "date")
get_first_position_date = _getter("FPD", "date")
get_last_position_date = _getter("LPD", "date")
get_first_delivery_date = _getter("FDD", "date")
get_last_delivery_date = _getter("LDD", "date")
get_expiration = _getter("EXP")
get_assignment_date = _getter("ASSIGN", "date")
get_final_settlement_date = _getter("FSD", "date")
get_payment_date = _getter("PAY", "date")


def get_exercise_schedule(lifecycle):
    return get_contract_event_window(lifecycle, LifecycleWindowType.EXERCISE)


def get_fixing_schedule(lifecycle):
    return get_contract_events(lifecycle, ("FIX", "FIX_START", "FIX_END"))


def get_nomination_schedule(lifecycle):
    return get_contract_events(lifecycle, ("NOM", "RENOM", "NOM_OPEN", "NOM_CONFIRM"))


def _timer(event_type):
    def duration(lifecycle, at, **kwargs):
        return time_to_event(lifecycle, event_type, at, **kwargs)

    return duration


time_to_expiry = _timer("EXP")
time_to_last_trade = _timer("LTT")
time_to_first_notice = _timer("FND")
time_to_last_notice = _timer("LND")
time_to_first_delivery = _timer("FDD")
time_to_last_delivery = _timer("LDD")
time_to_exercise_cutoff = _timer("EX_CUTOFF")
time_to_assignment = _timer("ASSIGN")
time_to_final_fixing = _timer("FIX_END")
time_to_final_settlement = _timer("FSD")
time_to_payment = _timer("PAY")


# Preserve the facade namespace as explicit public reexports.
__all__ = (
    "AmendmentPolicy",
    "AnchorType",
    "BoundaryPolicy",
    "CalendarEnum",
    "ContractAnchor",
    "ContractDateRule",
    "ContractEvent",
    "ContractEventType",
    "ContractLifecycle",
    "ContractOverride",
    "ContractReference",
    "CutoffRule",
    "CutoffType",
    "EventApplicability",
    "EventConstraint",
    "EventReference",
    "EventRelationship",
    "EventResolutionStatus",
    "ExternalEventRecord",
    "InstrumentType",
    "LifecycleCompleteness",
    "LifecycleContext",
    "LifecycleDefinition",
    "LifecycleError",
    "LifecycleGraph",
    "LifecycleState",
    "LifecycleWindow",
    "LifecycleWindowRule",
    "LifecycleWindowType",
    "ListingSnapshot",
    "MissingLifecycleInput",
    "PositionSide",
    "SettlementMethod",
    "TemporalPrecision",
    "build_lifecycle_graph",
    "business_days_to_event",
    "calendar_days_to_event",
    "detect_circular_dependencies",
    "evaluate_contract_event",
    "evaluate_lifecycle_graph",
    "event_value",
    "explain_event_dependency",
    "get_assignment_date",
    "get_contract_event",
    "get_contract_event_window",
    "get_contract_events",
    "get_contract_lifecycle",
    "get_contract_lifecycle_as_of",
    "get_contract_window_set",
    "get_elapsed_lifecycle_duration",
    "get_event_dependants",
    "get_event_dependencies",
    "get_exercise_schedule",
    "get_expiration",
    "get_final_settlement_date",
    "get_first_delivery_date",
    "get_first_notice_date",
    "get_first_position_date",
    "get_first_trade_date",
    "get_fixing_schedule",
    "get_last_delivery_date",
    "get_last_notice_date",
    "get_last_position_date",
    "get_last_trade_date",
    "get_last_trade_timestamp",
    "get_lifecycle_coverage",
    "get_lifecycle_state",
    "get_next_lifecycle_event",
    "get_nomination_schedule",
    "get_payment_date",
    "invalidate_dependent_events",
    "notice_risk",
    "recalculate_affected_events",
    "remaining_event_window",
    "resolve_event_dependencies",
    "resolve_external_dependencies",
    "time_to_assignment",
    "time_to_event",
    "time_to_exercise_cutoff",
    "time_to_expiry",
    "time_to_final_fixing",
    "time_to_final_settlement",
    "time_to_first_delivery",
    "time_to_first_notice",
    "time_to_last_delivery",
    "time_to_last_notice",
    "time_to_last_trade",
    "time_to_payment",
    "topological_sort_events",
    "trace_lifecycle_evaluation",
    "trading_days_to_event",
    "trading_hours_to_event",
    "validate_contract_lifecycle",
    "validate_lifecycle_graph",
)

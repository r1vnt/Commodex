"""Public API for Commodex instrument lifecycle events infrastructure (Section 4)."""

from .base import (
    assert_event_occurred,
    get_event_class,
    has_event_occurred,
    is_derived_event,
    is_observed_event,
    is_scheduled_event,
    to_canonical_event,
)
from .conditions import (
    ConditionEvaluationResult,
    ConditionsSummary,
    evaluate_condition,
    evaluate_conditions,
)
from .corrections import (
    EventCorrectionResult,
    get_correction_chain,
    resolve_latest_event,
    supersede_event,
)
from .correlation import (
    CorrelationIndex,
    CorrelationKind,
    EventCorrelationLink,
    correlate_scheduled_and_observed,
    find_correlated_events,
    find_unmatched_scheduled_events,
)
from .definitions import (
    DEFAULT_EVENT_DEFINITIONS,
    EventDefinition,
    get_event_definition,
    list_event_definitions,
)
from .dependencies import (
    DependencyGraph,
    add_dependency,
    detect_dependency_cycles,
    get_blocking_dependencies,
    get_dependants,
    get_prerequisites,
    is_dependency_satisfied,
    remove_dependency,
    resolve_dependencies,
    topological_sort,
    validate_dependency_graph,
)
from .factory import (
    create_derived_event,
    create_event_from_definition,
    create_observed_event,
    create_scheduled_event,
)
from .identifiers import (
    EventChainId,
    EventCorrelationId,
    EventSequenceNumber,
    LifecycleEventId,
    make_event_id,
    normalise_event_id,
    parse_event_id,
)
from .ordering import (
    EventOrderingPolicy,
    compare_events,
    event_ordering_key,
    order_events,
    validate_event_ordering,
)
from .priorities import (
    CATEGORY_BASE_PRIORITY,
    DEFAULT_EVENT_PRIORITIES,
    ExchangeOrderingProfile,
    get_event_priority,
)
from .recurrence import (
    RecurrenceFrequency,
    RecurrenceRule,
    expand_recurrence_dates,
    generate_recurring_events,
)
from .serialisation import (
    EVENT_SCHEMA_VERSION,
    event_fingerprint,
    event_from_dict,
    event_from_json,
    event_to_dict,
    event_to_json,
)
from .status import (
    ALLOWED_STATUS_TRANSITIONS,
    OCCURRED_STATUSES,
    SCHEDULED_ONLY_STATUSES,
    TERMINAL_STATUSES,
    can_transition_status,
    is_occurrence_confirmed,
    is_scheduled_only_status,
    is_terminal_status,
    validate_status_transition,
)
from .triggers import TriggerEvaluationResult, evaluate_trigger
from .types import (
    DerivedEvent,
    EventClass,
    ObservedEvent,
    ScheduledEvent,
    TypedLifecycleEvent,
)
from .validation import (
    EventValidationIssue,
    EventValidationResult,
    validate_event,
    validate_events,
)

__all__ = (
    # Types & classification
    "EventClass",
    "ScheduledEvent",
    "ObservedEvent",
    "DerivedEvent",
    "TypedLifecycleEvent",
    "get_event_class",
    "is_scheduled_event",
    "is_observed_event",
    "is_derived_event",
    "has_event_occurred",
    "assert_event_occurred",
    "to_canonical_event",
    # Identifiers & status
    "LifecycleEventId",
    "EventCorrelationId",
    "EventChainId",
    "EventSequenceNumber",
    "make_event_id",
    "normalise_event_id",
    "parse_event_id",
    "ALLOWED_STATUS_TRANSITIONS",
    "OCCURRED_STATUSES",
    "SCHEDULED_ONLY_STATUSES",
    "TERMINAL_STATUSES",
    "can_transition_status",
    "validate_status_transition",
    "is_occurrence_confirmed",
    "is_terminal_status",
    "is_scheduled_only_status",
    # Definitions & priorities
    "EventDefinition",
    "DEFAULT_EVENT_DEFINITIONS",
    "get_event_definition",
    "list_event_definitions",
    "CATEGORY_BASE_PRIORITY",
    "DEFAULT_EVENT_PRIORITIES",
    "ExchangeOrderingProfile",
    "get_event_priority",
    # Triggers & conditions
    "TriggerEvaluationResult",
    "evaluate_trigger",
    "ConditionEvaluationResult",
    "ConditionsSummary",
    "evaluate_condition",
    "evaluate_conditions",
    # Dependencies (DAG)
    "DependencyGraph",
    "add_dependency",
    "remove_dependency",
    "get_prerequisites",
    "get_dependants",
    "resolve_dependencies",
    "validate_dependency_graph",
    "topological_sort",
    "detect_dependency_cycles",
    "is_dependency_satisfied",
    "get_blocking_dependencies",
    # Ordering
    "EventOrderingPolicy",
    "event_ordering_key",
    "order_events",
    "compare_events",
    "validate_event_ordering",
    # Recurrence, correlation, corrections
    "RecurrenceFrequency",
    "RecurrenceRule",
    "expand_recurrence_dates",
    "generate_recurring_events",
    "CorrelationKind",
    "EventCorrelationLink",
    "CorrelationIndex",
    "correlate_scheduled_and_observed",
    "find_correlated_events",
    "find_unmatched_scheduled_events",
    "EventCorrectionResult",
    "supersede_event",
    "get_correction_chain",
    "resolve_latest_event",
    # Factory, validation, serialisation
    "create_scheduled_event",
    "create_observed_event",
    "create_derived_event",
    "create_event_from_definition",
    "EventValidationIssue",
    "EventValidationResult",
    "validate_event",
    "validate_events",
    "EVENT_SCHEMA_VERSION",
    "event_to_dict",
    "event_from_dict",
    "event_to_json",
    "event_from_json",
    "event_fingerprint",
)

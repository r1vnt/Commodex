"""Public API for Commodex instrument lifecycle schedules (Section 5)."""

from .amendments import ScheduleAmendmentResult, regenerate_affected_events
from .anchors import (
    AnchorValues,
    EventAnchorRule,
    OffsetUnit,
    ScheduleAnchorType,
    resolve_anchor_date,
)
from .base import (
    BaseScheduleGenerator,
    LifecycleDeadline,
    LifecycleSchedule,
    LifecycleWindow,
    filter_schedule_by_range,
)
from .batch import (
    BatchScheduleItem,
    BatchScheduleRequest,
    BatchScheduleResult,
    generate_schedules_batch,
)
from .builder import LifecycleScheduleBuilder
from .comparison import (
    ScheduleComparisonResult,
    ScheduleEventDiff,
    compare_schedules,
)
from .composite import merge_schedules
from .conditional import ConditionalBranch, evaluate_conditional_branches
from .deadlines import DeadlineRule, build_schedule_deadlines
from .generator import (
    generate_delivery_schedule,
    generate_event_schedule,
    generate_fixing_schedule,
    generate_lifecycle,
    generate_listing_schedule,
    generate_settlement_schedule,
)
from .recurring import generate_recurring_schedule
from .templates import (
    ScheduleTemplate,
    synthetic_cash_future_template,
    synthetic_commodity_swap_template,
    synthetic_option_template,
    synthetic_physical_cargo_template,
    synthetic_physical_future_template,
)
from .validation import (
    ScheduleValidationIssue,
    ScheduleValidationResult,
    validate_schedule,
)
from .windows import WindowRule, build_schedule_windows

__all__ = (
    # Core generation & lifecycle API (Section 5.2)
    "generate_lifecycle",
    "generate_event_schedule",
    "generate_listing_schedule",
    "generate_delivery_schedule",
    "generate_fixing_schedule",
    "generate_settlement_schedule",
    "generate_recurring_schedule",
    "merge_schedules",
    "compare_schedules",
    "regenerate_affected_events",
    "validate_schedule",
    # Anchors, windows, deadlines, branches, builder, templates, batch
    "ScheduleAnchorType",
    "OffsetUnit",
    "AnchorValues",
    "EventAnchorRule",
    "resolve_anchor_date",
    "BaseScheduleGenerator",
    "LifecycleSchedule",
    "LifecycleWindow",
    "LifecycleDeadline",
    "filter_schedule_by_range",
    "WindowRule",
    "build_schedule_windows",
    "DeadlineRule",
    "build_schedule_deadlines",
    "ConditionalBranch",
    "evaluate_conditional_branches",
    "LifecycleScheduleBuilder",
    "ScheduleTemplate",
    "synthetic_physical_future_template",
    "synthetic_cash_future_template",
    "synthetic_commodity_swap_template",
    "synthetic_option_template",
    "synthetic_physical_cargo_template",
    "ScheduleEventDiff",
    "ScheduleComparisonResult",
    "ScheduleAmendmentResult",
    "ScheduleValidationIssue",
    "ScheduleValidationResult",
    "BatchScheduleRequest",
    "BatchScheduleItem",
    "BatchScheduleResult",
    "generate_schedules_batch",
)

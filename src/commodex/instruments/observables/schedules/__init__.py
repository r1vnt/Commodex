"""Observation schedules package (Section 28).

Binds Core Calendar-generated dates and intervals to explicit instrument observation
requirements while strictly separating continuous monitoring from discrete sampling.
"""

from __future__ import annotations

from .base import (
    BaseObservationSchedule,
    CalendarScheduleSourceProtocol,
    ObservationScheduleRegistry,
)
from .composite import CompositeObservationSchedule, compose_observation_schedules
from .conditional import ConditionalObservationSchedule, create_conditional_schedule
from .continuous import ContinuousObservationSchedule, create_continuous_schedule
from .daily import DailyObservationSchedule, create_daily_schedule
from .delivery_matched import (
    DeliveryMatchedObservationSchedule,
    create_delivery_matched_schedule,
)
from .event_driven import EventDrivenObservationSchedule, create_event_driven_schedule
from .intraday import IntradayObservationSchedule, create_intraday_schedule
from .irregular import IrregularObservationSchedule, create_irregular_schedule
from .periodic import PeriodicObservationSchedule, create_periodic_schedule
from .publication_schedule import (
    PublicationExpectation,
    PublicationObservationSchedule,
    create_publication_schedule,
)
from .schedule_resolution import (
    ResolvedObservationSchedule,
    SchedulePartition,
    partition_schedule_as_of,
    resolve_observation_schedule,
)
from .terminal import TerminalObservationSchedule, create_terminal_schedule
from .types import (
    CompositeCombineMode,
    MonitoringMode,
    PeriodicCadence,
    ScheduledObservationItem,
    ScheduleKind,
)
from .validation import (
    ScheduleValidationIssue,
    ScheduleValidationResult,
    ensure_monitoring_mode_compatibility,
    validate_delivery_matched_alignment,
    validate_observation_schedule,
    validate_publication_expectations,
)
from .window import WindowObservationSchedule, create_window_schedule

__all__ = (
    # types & base
    "ScheduleKind",
    "MonitoringMode",
    "PeriodicCadence",
    "CompositeCombineMode",
    "ScheduledObservationItem",
    "BaseObservationSchedule",
    "CalendarScheduleSourceProtocol",
    "ObservationScheduleRegistry",
    # schedule types
    "TerminalObservationSchedule",
    "create_terminal_schedule",
    "DailyObservationSchedule",
    "create_daily_schedule",
    "PeriodicObservationSchedule",
    "create_periodic_schedule",
    "IntradayObservationSchedule",
    "create_intraday_schedule",
    "WindowObservationSchedule",
    "create_window_schedule",
    "ContinuousObservationSchedule",
    "create_continuous_schedule",
    "IrregularObservationSchedule",
    "create_irregular_schedule",
    "ConditionalObservationSchedule",
    "create_conditional_schedule",
    "EventDrivenObservationSchedule",
    "create_event_driven_schedule",
    "DeliveryMatchedObservationSchedule",
    "create_delivery_matched_schedule",
    "PublicationExpectation",
    "PublicationObservationSchedule",
    "create_publication_schedule",
    "CompositeObservationSchedule",
    "compose_observation_schedules",
    # resolution & validation
    "ResolvedObservationSchedule",
    "SchedulePartition",
    "resolve_observation_schedule",
    "partition_schedule_as_of",
    "ScheduleValidationIssue",
    "ScheduleValidationResult",
    "ensure_monitoring_mode_compatibility",
    "validate_observation_schedule",
    "validate_delivery_matched_alignment",
    "validate_publication_expectations",
)

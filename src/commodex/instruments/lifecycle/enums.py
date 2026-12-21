"""Enumerated vocabularies for Commodex instrument lifecycles.

Defines the independent commodity instrument lifecycle event types across
20 categories, the 14 lifecycle event statuses, and the 10 trigger types, while
mapping cleanly onto Core Calendar's :class:`ContractEventType` codes without
duplicating Calendar date-generation logic.
"""

from __future__ import annotations

from enum import StrEnum
from types import MappingProxyType
from typing import Mapping

from ...core.calendar.lifecycle.enums import (
    AmendmentPolicy,
    BoundaryPolicy,
    ContractEventType,
    CutoffType,
    EventRelationship,
    EventResolutionStatus,
    LifecycleCompleteness,
    LifecycleState as CalendarLifecycleState,
    LifecycleWindowType,
    TemporalPrecision,
)

__all__ = (
    # Core calendar lifecycle enum re-exports
    "AmendmentPolicy",
    "BoundaryPolicy",
    "CalendarLifecycleState",
    "ContractEventType",
    "CutoffType",
    "EventRelationship",
    "EventResolutionStatus",
    "LifecycleCompleteness",
    "LifecycleWindowType",
    "TemporalPrecision",
    # Instrument lifecycle enums
    "LifecycleEventCategory",
    "LifecycleEventType",
    "LifecycleEventStatus",
    "LifecycleTriggerType",
    # Category & Calendar mappings
    "EVENT_TYPE_CATEGORY",
    "CALENDAR_EVENT_TYPE_MAP",
    "events_in_category",
    "to_calendar_event_type",
    "from_calendar_event_type",
)


class LifecycleEventCategory(StrEnum):
    """High-level functional grouping of instrument lifecycle events."""

    CREATION = "creation"
    LISTING = "listing"
    TRADING = "trading"
    POSITION_MANAGEMENT = "position_management"
    NOTICES = "notices"
    EXPIRY = "expiry"
    EXERCISE = "exercise"
    ASSIGNMENT = "assignment"
    DELIVERY = "delivery"
    NOMINATIONS = "nominations"
    PRICING = "pricing"
    FIXING = "fixing"
    PUBLICATION = "publication"
    SETTLEMENT = "settlement"
    INVOICING = "invoicing"
    PAYMENT = "payment"
    RECONCILIATION = "reconciliation"
    AMENDMENTS = "amendments"
    TERMINATION = "termination"
    COMPLETION = "completion"


class LifecycleEventType(StrEnum):
    """Independent contractual and market lifecycle event types across all 20 categories."""

    # Creation
    CREATION = "creation"
    CONTRACT_FORMATION = "contract_formation"
    REGISTRATION = "registration"

    # Listing
    LISTING = "listing"
    FIRST_TRADE = "first_trade"
    SERIES_ACTIVATION = "series_activation"

    # Trading
    TRADING_OPEN = "trading_open"
    TRADING_CLOSE = "trading_close"
    SUSPENSION = "suspension"
    RESUMPTION = "resumption"
    LAST_TRADE = "last_trade"

    # Position management
    FIRST_POSITION = "first_position"
    LAST_POSITION = "last_position"
    FIRST_HOLDING = "first_holding"
    LAST_HOLDING = "last_holding"

    # Notices
    FIRST_NOTICE = "first_notice"
    LAST_NOTICE = "last_notice"
    DELIVERY_NOTICE = "delivery_notice"
    NOTICE_ACCEPTANCE = "notice_acceptance"

    # Expiry
    EXPIRY = "expiry"
    MATURITY = "maturity"
    PROMPT_DATE = "prompt_date"

    # Exercise
    EXERCISE_WINDOW_OPEN = "exercise_window_open"
    EXERCISE = "exercise"
    EXERCISE_DEADLINE = "exercise_deadline"
    LAPSE = "lapse"

    # Assignment
    ASSIGNMENT = "assignment"
    POSITION_CREATION = "position_creation"

    # Delivery
    FIRST_DELIVERY = "first_delivery"
    DELIVERY_START = "delivery_start"
    PARTIAL_DELIVERY = "partial_delivery"
    DELIVERY_END = "delivery_end"
    LAST_DELIVERY = "last_delivery"

    # Nominations
    NOMINATION_OPEN = "nomination_open"
    NOMINATION = "nomination"
    NOMINATION_DEADLINE = "nomination_deadline"
    RENOMINATION = "renomination"

    # Pricing
    PRICING_START = "pricing_start"
    PRICING_END = "pricing_end"
    PRICE_DETERMINATION = "price_determination"

    # Fixing
    FIRST_FIXING = "first_fixing"
    FIXING = "fixing"
    LAST_FIXING = "last_fixing"
    FIXING_CORRECTION = "fixing_correction"

    # Publication
    BENCHMARK_PUBLICATION = "benchmark_publication"
    BENCHMARK_REVISION = "benchmark_revision"

    # Settlement
    DAILY_SETTLEMENT = "daily_settlement"
    FINAL_SETTLEMENT = "final_settlement"
    CASH_SETTLEMENT = "cash_settlement"
    PHYSICAL_SETTLEMENT = "physical_settlement"
    REGISTRY_TRANSFER_INSTRUCTED = "registry_transfer_instructed"
    REGISTRY_TRANSFER_PENDING = "registry_transfer_pending"
    REGISTRY_TRANSFER_CONFIRMED = "registry_transfer_confirmed"
    CERTIFICATE_RETIREMENT = "certificate_retirement"
    CERTIFICATE_CANCELLATION = "certificate_cancellation"
    CERTIFICATE_SURRENDER = "certificate_surrender"

    # Invoicing
    PROVISIONAL_INVOICE = "provisional_invoice"
    FINAL_INVOICE = "final_invoice"
    INVOICE_ADJUSTMENT = "invoice_adjustment"

    # Payment
    PREMIUM_PAYMENT = "premium_payment"
    PAYMENT_DUE = "payment_due"
    PAYMENT_RECEIVED = "payment_received"
    PAYMENT_FAILURE = "payment_failure"

    # Reconciliation
    TRUE_UP = "true_up"
    QUANTITY_RECONCILIATION = "quantity_reconciliation"
    QUALITY_RECONCILIATION = "quality_reconciliation"

    # Amendments
    AMENDMENT = "amendment"
    NOVATION = "novation"
    ROLL_EXTENSION = "roll_extension"
    CORRECTION = "correction"

    # Termination
    EARLY_TERMINATION = "early_termination"
    CANCELLATION = "cancellation"
    DEFAULT = "default"
    NATURAL_TERMINATION = "natural_termination"

    # Completion
    DISCHARGE = "discharge"
    COMPLETION = "completion"
    ARCHIVAL = "archival"

    @property
    def category(self) -> LifecycleEventCategory:
        """Return the :class:`LifecycleEventCategory` for this event type."""
        return EVENT_TYPE_CATEGORY[self]


class LifecycleEventStatus(StrEnum):
    """Operational and contractual status of an individual lifecycle event."""

    PROJECTED = "projected"
    SCHEDULED = "scheduled"
    CONFIRMED = "confirmed"
    PENDING = "pending"
    DUE = "due"
    OCCURRED = "occurred"
    COMPLETED = "completed"
    PARTIALLY_COMPLETED = "partially_completed"
    FAILED = "failed"
    DEFERRED = "deferred"
    CANCELLED = "cancelled"
    SUPERSEDED = "superseded"
    DISPUTED = "disputed"
    NOT_APPLICABLE = "not_applicable"

    @property
    def is_terminal(self) -> bool:
        return self in _TERMINAL_EVENT_STATUSES

    @property
    def is_active(self) -> bool:
        return self not in _TERMINAL_EVENT_STATUSES


_TERMINAL_EVENT_STATUSES: frozenset[LifecycleEventStatus] = frozenset(
    {
        LifecycleEventStatus.COMPLETED,
        LifecycleEventStatus.FAILED,
        LifecycleEventStatus.CANCELLED,
        LifecycleEventStatus.SUPERSEDED,
        LifecycleEventStatus.NOT_APPLICABLE,
    }
)


class LifecycleTriggerType(StrEnum):
    """Mechanism by which a lifecycle event is triggered or confirmed."""

    DATE_BASED = "date_based"
    TIME_BASED = "time_based"
    RELATIVE = "relative"
    CONDITIONAL = "conditional"
    EXTERNAL = "external"
    MANUAL = "manual"
    RECURRING = "recurring"
    THRESHOLD = "threshold"
    OBSERVATION_BASED = "observation_based"
    COMPOSITE = "composite"


EVENT_TYPE_CATEGORY: Mapping[LifecycleEventType, LifecycleEventCategory] = MappingProxyType(
    {
        # Creation
        LifecycleEventType.CREATION: LifecycleEventCategory.CREATION,
        LifecycleEventType.CONTRACT_FORMATION: LifecycleEventCategory.CREATION,
        LifecycleEventType.REGISTRATION: LifecycleEventCategory.CREATION,
        # Listing
        LifecycleEventType.LISTING: LifecycleEventCategory.LISTING,
        LifecycleEventType.FIRST_TRADE: LifecycleEventCategory.LISTING,
        LifecycleEventType.SERIES_ACTIVATION: LifecycleEventCategory.LISTING,
        # Trading
        LifecycleEventType.TRADING_OPEN: LifecycleEventCategory.TRADING,
        LifecycleEventType.TRADING_CLOSE: LifecycleEventCategory.TRADING,
        LifecycleEventType.SUSPENSION: LifecycleEventCategory.TRADING,
        LifecycleEventType.RESUMPTION: LifecycleEventCategory.TRADING,
        LifecycleEventType.LAST_TRADE: LifecycleEventCategory.TRADING,
        # Position management
        LifecycleEventType.FIRST_POSITION: LifecycleEventCategory.POSITION_MANAGEMENT,
        LifecycleEventType.LAST_POSITION: LifecycleEventCategory.POSITION_MANAGEMENT,
        LifecycleEventType.FIRST_HOLDING: LifecycleEventCategory.POSITION_MANAGEMENT,
        LifecycleEventType.LAST_HOLDING: LifecycleEventCategory.POSITION_MANAGEMENT,
        # Notices
        LifecycleEventType.FIRST_NOTICE: LifecycleEventCategory.NOTICES,
        LifecycleEventType.LAST_NOTICE: LifecycleEventCategory.NOTICES,
        LifecycleEventType.DELIVERY_NOTICE: LifecycleEventCategory.NOTICES,
        LifecycleEventType.NOTICE_ACCEPTANCE: LifecycleEventCategory.NOTICES,
        # Expiry
        LifecycleEventType.EXPIRY: LifecycleEventCategory.EXPIRY,
        LifecycleEventType.MATURITY: LifecycleEventCategory.EXPIRY,
        LifecycleEventType.PROMPT_DATE: LifecycleEventCategory.EXPIRY,
        # Exercise
        LifecycleEventType.EXERCISE_WINDOW_OPEN: LifecycleEventCategory.EXERCISE,
        LifecycleEventType.EXERCISE: LifecycleEventCategory.EXERCISE,
        LifecycleEventType.EXERCISE_DEADLINE: LifecycleEventCategory.EXERCISE,
        LifecycleEventType.LAPSE: LifecycleEventCategory.EXERCISE,
        # Assignment
        LifecycleEventType.ASSIGNMENT: LifecycleEventCategory.ASSIGNMENT,
        LifecycleEventType.POSITION_CREATION: LifecycleEventCategory.ASSIGNMENT,
        # Delivery
        LifecycleEventType.FIRST_DELIVERY: LifecycleEventCategory.DELIVERY,
        LifecycleEventType.DELIVERY_START: LifecycleEventCategory.DELIVERY,
        LifecycleEventType.PARTIAL_DELIVERY: LifecycleEventCategory.DELIVERY,
        LifecycleEventType.DELIVERY_END: LifecycleEventCategory.DELIVERY,
        LifecycleEventType.LAST_DELIVERY: LifecycleEventCategory.DELIVERY,
        # Nominations
        LifecycleEventType.NOMINATION_OPEN: LifecycleEventCategory.NOMINATIONS,
        LifecycleEventType.NOMINATION: LifecycleEventCategory.NOMINATIONS,
        LifecycleEventType.NOMINATION_DEADLINE: LifecycleEventCategory.NOMINATIONS,
        LifecycleEventType.RENOMINATION: LifecycleEventCategory.NOMINATIONS,
        # Pricing
        LifecycleEventType.PRICING_START: LifecycleEventCategory.PRICING,
        LifecycleEventType.PRICING_END: LifecycleEventCategory.PRICING,
        LifecycleEventType.PRICE_DETERMINATION: LifecycleEventCategory.PRICING,
        # Fixing
        LifecycleEventType.FIRST_FIXING: LifecycleEventCategory.FIXING,
        LifecycleEventType.FIXING: LifecycleEventCategory.FIXING,
        LifecycleEventType.LAST_FIXING: LifecycleEventCategory.FIXING,
        LifecycleEventType.FIXING_CORRECTION: LifecycleEventCategory.FIXING,
        # Publication
        LifecycleEventType.BENCHMARK_PUBLICATION: LifecycleEventCategory.PUBLICATION,
        LifecycleEventType.BENCHMARK_REVISION: LifecycleEventCategory.PUBLICATION,
        # Settlement
        LifecycleEventType.DAILY_SETTLEMENT: LifecycleEventCategory.SETTLEMENT,
        LifecycleEventType.FINAL_SETTLEMENT: LifecycleEventCategory.SETTLEMENT,
        LifecycleEventType.CASH_SETTLEMENT: LifecycleEventCategory.SETTLEMENT,
        LifecycleEventType.PHYSICAL_SETTLEMENT: LifecycleEventCategory.SETTLEMENT,
        LifecycleEventType.REGISTRY_TRANSFER_INSTRUCTED: LifecycleEventCategory.SETTLEMENT,
        LifecycleEventType.REGISTRY_TRANSFER_PENDING: LifecycleEventCategory.SETTLEMENT,
        LifecycleEventType.REGISTRY_TRANSFER_CONFIRMED: LifecycleEventCategory.SETTLEMENT,
        LifecycleEventType.CERTIFICATE_RETIREMENT: LifecycleEventCategory.SETTLEMENT,
        LifecycleEventType.CERTIFICATE_CANCELLATION: LifecycleEventCategory.SETTLEMENT,
        LifecycleEventType.CERTIFICATE_SURRENDER: LifecycleEventCategory.SETTLEMENT,
        # Invoicing
        LifecycleEventType.PROVISIONAL_INVOICE: LifecycleEventCategory.INVOICING,
        LifecycleEventType.FINAL_INVOICE: LifecycleEventCategory.INVOICING,
        LifecycleEventType.INVOICE_ADJUSTMENT: LifecycleEventCategory.INVOICING,
        # Payment
        LifecycleEventType.PREMIUM_PAYMENT: LifecycleEventCategory.PAYMENT,
        LifecycleEventType.PAYMENT_DUE: LifecycleEventCategory.PAYMENT,
        LifecycleEventType.PAYMENT_RECEIVED: LifecycleEventCategory.PAYMENT,
        LifecycleEventType.PAYMENT_FAILURE: LifecycleEventCategory.PAYMENT,
        # Reconciliation
        LifecycleEventType.TRUE_UP: LifecycleEventCategory.RECONCILIATION,
        LifecycleEventType.QUANTITY_RECONCILIATION: LifecycleEventCategory.RECONCILIATION,
        LifecycleEventType.QUALITY_RECONCILIATION: LifecycleEventCategory.RECONCILIATION,
        # Amendments
        LifecycleEventType.AMENDMENT: LifecycleEventCategory.AMENDMENTS,
        LifecycleEventType.NOVATION: LifecycleEventCategory.AMENDMENTS,
        LifecycleEventType.ROLL_EXTENSION: LifecycleEventCategory.AMENDMENTS,
        LifecycleEventType.CORRECTION: LifecycleEventCategory.AMENDMENTS,
        # Termination
        LifecycleEventType.EARLY_TERMINATION: LifecycleEventCategory.TERMINATION,
        LifecycleEventType.CANCELLATION: LifecycleEventCategory.TERMINATION,
        LifecycleEventType.DEFAULT: LifecycleEventCategory.TERMINATION,
        LifecycleEventType.NATURAL_TERMINATION: LifecycleEventCategory.TERMINATION,
        # Completion
        LifecycleEventType.DISCHARGE: LifecycleEventCategory.COMPLETION,
        LifecycleEventType.COMPLETION: LifecycleEventCategory.COMPLETION,
        LifecycleEventType.ARCHIVAL: LifecycleEventCategory.COMPLETION,
    }
)


CALENDAR_EVENT_TYPE_MAP: Mapping[LifecycleEventType, ContractEventType] = MappingProxyType(
    {
        LifecycleEventType.LISTING: ContractEventType.FLD,
        LifecycleEventType.FIRST_TRADE: ContractEventType.FTD,
        LifecycleEventType.LAST_TRADE: ContractEventType.LTD,
        LifecycleEventType.SUSPENSION: ContractEventType.SUSP,
        LifecycleEventType.RESUMPTION: ContractEventType.RESUME,
        LifecycleEventType.FIRST_POSITION: ContractEventType.FPD,
        LifecycleEventType.LAST_POSITION: ContractEventType.LPD,
        LifecycleEventType.FIRST_NOTICE: ContractEventType.FND,
        LifecycleEventType.LAST_NOTICE: ContractEventType.LND,
        LifecycleEventType.DELIVERY_NOTICE: ContractEventType.DEL_INTENT,
        LifecycleEventType.NOTICE_ACCEPTANCE: ContractEventType.NAC,
        LifecycleEventType.EXPIRY: ContractEventType.EXP,
        LifecycleEventType.MATURITY: ContractEventType.MAT,
        LifecycleEventType.EXERCISE_WINDOW_OPEN: ContractEventType.EX_OPEN,
        LifecycleEventType.EXERCISE: ContractEventType.EXD,
        LifecycleEventType.EXERCISE_DEADLINE: ContractEventType.EX_CUTOFF,
        LifecycleEventType.LAPSE: ContractEventType.ABANDON,
        LifecycleEventType.ASSIGNMENT: ContractEventType.ASSIGN,
        LifecycleEventType.POSITION_CREATION: ContractEventType.UND_CREATE,
        LifecycleEventType.FIRST_DELIVERY: ContractEventType.FDD,
        LifecycleEventType.DELIVERY_START: ContractEventType.DEL_START,
        LifecycleEventType.DELIVERY_END: ContractEventType.DEL_END,
        LifecycleEventType.LAST_DELIVERY: ContractEventType.LDD,
        LifecycleEventType.NOMINATION_OPEN: ContractEventType.NOM_OPEN,
        LifecycleEventType.NOMINATION: ContractEventType.NOM,
        LifecycleEventType.RENOMINATION: ContractEventType.RENOM,
        LifecycleEventType.FIRST_FIXING: ContractEventType.FIX_START,
        LifecycleEventType.FIXING: ContractEventType.FIX,
        LifecycleEventType.LAST_FIXING: ContractEventType.FIX_END,
        LifecycleEventType.FIXING_CORRECTION: ContractEventType.CORR,
        LifecycleEventType.BENCHMARK_PUBLICATION: ContractEventType.PUB,
        LifecycleEventType.BENCHMARK_REVISION: ContractEventType.RE_PUB,
        LifecycleEventType.FINAL_SETTLEMENT: ContractEventType.FSD,
        LifecycleEventType.PROVISIONAL_INVOICE: ContractEventType.PROV_PAY,
        LifecycleEventType.FINAL_INVOICE: ContractEventType.INVOICE,
        LifecycleEventType.INVOICE_ADJUSTMENT: ContractEventType.PRICE_ADJ,
        LifecycleEventType.PAYMENT_DUE: ContractEventType.PAY,
        LifecycleEventType.TRUE_UP: ContractEventType.TRUE_UP,
    }
)

_REVERSE_CALENDAR_EVENT_MAP: Mapping[ContractEventType, LifecycleEventType] = MappingProxyType(
    {cal: lc for lc, cal in CALENDAR_EVENT_TYPE_MAP.items()}
)


def events_in_category(category: LifecycleEventCategory | str) -> tuple[LifecycleEventType, ...]:
    """Return all :class:`LifecycleEventType` values belonging to ``category``."""
    target = LifecycleEventCategory(category)
    return tuple(ev for ev, cat in EVENT_TYPE_CATEGORY.items() if cat is target)


def to_calendar_event_type(event_type: LifecycleEventType | str) -> ContractEventType | None:
    """Map an instrument lifecycle event type to its Core Calendar :class:`ContractEventType`, if one exists."""
    return CALENDAR_EVENT_TYPE_MAP.get(LifecycleEventType(event_type))


def from_calendar_event_type(calendar_event_type: ContractEventType | str) -> LifecycleEventType | None:
    """Map a Core Calendar :class:`ContractEventType` to its corresponding :class:`LifecycleEventType`, if one exists."""
    return _REVERSE_CALENDAR_EVENT_MAP.get(ContractEventType(calendar_event_type))

"""Core immutable types and enums for instrument expiry, maturity, and prompt dates (Section 9)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, SpecificationVersion, _text
from ..types import (
    LifecycleMetadata,
    TemporalPoint,
    _opt_text,
    _temporal_point,
    _utc_instant,
)

__all__ = (
    "ExpirationType",
    "ExpirationOutcomeType",
    "PromptBasis",
    "PostExpiryObligation",
    "ExpiryRecord",
)


class ExpirationType(StrEnum):
    """All 10 supported contractual expiration representations (Section 9.2)."""

    SCHEDULED_EXPIRY = "scheduled_expiry"
    TRADING_EXPIRY = "trading_expiry"
    OPTION_EXPIRY = "option_expiry"
    PROMPT_DATE = "prompt_date"
    MATURITY = "maturity"
    EARLY_EXPIRY = "early_expiry"
    CONDITIONAL_EXPIRY = "conditional_expiry"
    AUTOMATIC_EXPIRY = "automatic_expiry"
    BARRIER_TRIGGERED_EXPIRY = "barrier_triggered_expiry"
    CUSTOM_EXPIRY = "custom_expiry"


class ExpirationOutcomeType(StrEnum):
    """All 8 possible contractual outcomes following expiration (Section 9.3)."""

    NO_FURTHER_OBLIGATION = "no_further_obligation"
    CASH_SETTLEMENT = "cash_settlement"
    PHYSICAL_DELIVERY = "physical_delivery"
    POSITION_CREATION = "position_creation"
    SETTLEMENT_ELECTION = "settlement_election"
    OUTSTANDING_FIXING = "outstanding_fixing"
    OUTSTANDING_PAYMENT = "outstanding_payment"
    PARTIAL_CONTINUATION = "partial_continuation"


class PromptBasis(StrEnum):
    """Prompt-date structure (supports LME daily/3M/3rd-Wednesday as well as monthly/irregular prompts)."""

    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    THIRD_WEDNESDAY = "third_wednesday"
    THREE_MONTH_ROLLING = "three_month_rolling"
    IRREGULAR = "irregular"
    CUSTOM = "custom"


@dataclass(frozen=True, slots=True)
class PostExpiryObligation:
    """Contractual obligation surviving after an instrument has expired."""

    obligation_id: str
    instrument_id: InstrumentId
    obligation_kind: ExpirationOutcomeType | str
    due_at: TemporalPoint | None = None
    status: str = "pending"
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "obligation_id", _text(self.obligation_id, "obligation_id"))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        if not isinstance(self.obligation_kind, ExpirationOutcomeType):
            try:
                object.__setattr__(self, "obligation_kind", ExpirationOutcomeType(str(self.obligation_kind)))
            except ValueError:
                object.__setattr__(self, "obligation_kind", _text(str(self.obligation_kind), "obligation_kind"))
        object.__setattr__(self, "due_at", _temporal_point(self.due_at, "due_at"))
        object.__setattr__(self, "status", _text(self.status, "status").lower())
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

    @property
    def is_discharged(self) -> bool:
        return self.status in {"settled", "discharged", "completed", "cancelled"}


@dataclass(frozen=True, slots=True, kw_only=True)
class ExpiryRecord:
    """Immutable expiry, maturity, and prompt-date record for an instrument.

    Critically distinguishes ``is_expired_confirmed`` / ``is_matured_confirmed``
    from ``is_settled`` and ``is_completed``: expiring an instrument never
    automatically discharges outstanding fixing, delivery, or payment obligations.
    """

    instrument_id: InstrumentId
    expiration_type: ExpirationType = ExpirationType.SCHEDULED_EXPIRY
    expiry_at: TemporalPoint | None = None
    maturity_at: TemporalPoint | None = None
    prompt_date: date | None = None
    original_prompt_date: date | None = None
    prompt_basis: PromptBasis | None = None
    last_trade_at: TemporalPoint | None = None
    outcome_type: ExpirationOutcomeType | None = None
    is_expired_confirmed: bool = False
    is_matured_confirmed: bool = False
    is_settled: bool = False
    is_completed: bool = False
    post_expiry_obligations: tuple[PostExpiryObligation, ...] = ()
    surviving_leg_ids: tuple[InstrumentId, ...] = ()
    elected_settlement_method: str | None = None
    calendar_id: str | None = None
    specification_version: SpecificationVersion | None = None
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    metadata: LifecycleMetadata | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "expiration_type", ExpirationType(self.expiration_type))
        for attr in ("expiry_at", "maturity_at", "last_trade_at"):
            object.__setattr__(self, attr, _temporal_point(getattr(self, attr), attr))
        for attr in ("prompt_date", "original_prompt_date"):
            val = getattr(self, attr)
            if val is not None and type(val) is not date:
                raise TypeError(f"{attr} must be an exact civil date")
        if self.prompt_basis is not None:
            object.__setattr__(self, "prompt_basis", PromptBasis(self.prompt_basis))
        if self.outcome_type is not None:
            object.__setattr__(self, "outcome_type", ExpirationOutcomeType(self.outcome_type))
        for attr in ("is_expired_confirmed", "is_matured_confirmed", "is_settled", "is_completed"):
            if type(getattr(self, attr)) is not bool:
                raise TypeError(f"{attr} must be a bool")
        obs = tuple(self.post_expiry_obligations)
        if any(not isinstance(o, PostExpiryObligation) for o in obs):
            raise TypeError("post_expiry_obligations must contain PostExpiryObligation instances")
        object.__setattr__(self, "post_expiry_obligations", obs)
        legs = tuple(InstrumentId(x) for x in self.surviving_leg_ids)
        object.__setattr__(self, "surviving_leg_ids", legs)
        object.__setattr__(self, "elected_settlement_method", _opt_text(self.elected_settlement_method, "elected_settlement_method"))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        if self.specification_version is not None:
            object.__setattr__(self, "specification_version", SpecificationVersion(self.specification_version))
        object.__setattr__(self, "published_at", _utc_instant(self.published_at, "published_at"))
        object.__setattr__(self, "recorded_at", _utc_instant(self.recorded_at, "recorded_at"))
        if self.metadata is not None and not isinstance(self.metadata, LifecycleMetadata):
            raise TypeError("metadata must be a LifecycleMetadata or None")

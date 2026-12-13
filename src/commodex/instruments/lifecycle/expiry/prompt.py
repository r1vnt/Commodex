"""Prompt-date resolution and official substitute-prompt support (e.g., LME daily/3M prompt dates)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta

from ....core.calendar.business_days import BusinessDayCalendar, adjust_business_day, offset_business_days
from ....core.calendar.enums import BusinessDayConvention
from ....core.calendar.types import CalendarDefinition, UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import LifecycleEvent
from .types import ExpiryRecord, PromptBasis

__all__ = (
    "get_prompt_date",
    "resolve_prompt_date",
    "apply_substitute_prompt",
)


def get_prompt_date(record: ExpiryRecord) -> date | None:
    """Return the active contractual prompt date (accounting for any official substitute prompt)."""
    if not isinstance(record, ExpiryRecord):
        raise TypeError("record must be an ExpiryRecord")
    return record.prompt_date


def resolve_prompt_date(
    anchor_date: date,
    *,
    offset_days: int = 0,
    offset_business_days_count: int = 0,
    calendar: CalendarDefinition | BusinessDayCalendar | None = None,
    business_day_convention: BusinessDayConvention = BusinessDayConvention.MODIFIED_FOLLOWING,
) -> date:
    """Resolve a prompt date relative to ``anchor_date`` delegating all adjustments to Core Calendar."""
    if type(anchor_date) is not date:
        raise TypeError("anchor_date must be an exact civil date")
    target = anchor_date
    if offset_business_days_count != 0:
        if calendar is None:
            raise ValueError("offset_business_days_count requires a Core Calendar instance")
        target = offset_business_days(target, offset_business_days_count, calendar)
    if offset_days != 0:
        target = target + timedelta(days=offset_days)
    if calendar is not None and business_day_convention is not BusinessDayConvention.UNADJUSTED:
        target = adjust_business_day(target, business_day_convention, calendar)
    return target


def apply_substitute_prompt(
    record: ExpiryRecord,
    *,
    substitute_prompt_date: date,
    reason: str,
    source_id: str,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> tuple[ExpiryRecord, LifecycleEvent]:
    """Apply an official substitute prompt date (e.g., LME bank holiday substitution) while preserving original prompt date."""
    if not isinstance(record, ExpiryRecord):
        raise TypeError("record must be an ExpiryRecord")
    if type(substitute_prompt_date) is not date:
        raise TypeError("substitute_prompt_date must be an exact civil date")
    cleaned_reason = _text(reason, "reason")
    src = _text(source_id, "source_id")

    orig_prompt = record.original_prompt_date or record.prompt_date
    updated = replace(
        record,
        prompt_date=substitute_prompt_date,
        original_prompt_date=orig_prompt,
        prompt_basis=record.prompt_basis or PromptBasis.DAILY,
        published_at=published_at if published_at is not None else record.published_at,
        recorded_at=recorded_at if recorded_at is not None else record.recorded_at,
    )
    ev = create_observed_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.PROMPT_DATE,
        occurred_at=substitute_prompt_date,
        source_id=src,
        status=LifecycleEventStatus.CONFIRMED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=record.specification_version,
        metadata=record.metadata,
        payload={
            "action": "substitute_prompt",
            "original_prompt_date": orig_prompt.isoformat() if orig_prompt else None,
            "substitute_prompt_date": substitute_prompt_date.isoformat(),
            "reason": cleaned_reason,
        },
    ).to_lifecycle_event()
    return updated, ev

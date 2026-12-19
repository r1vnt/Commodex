"""Quote condition vocabularies and validation policy modes (Section 8.2)."""

from __future__ import annotations

from enum import StrEnum

__all__ = (
    "QuoteCondition",
    "QuoteValidationPolicy",
    "is_executable_condition",
    "is_indicative_condition",
    "is_crossed_or_locked_condition",
)


class QuoteCondition(StrEnum):
    """Supplied market condition of a quotation record."""

    EXECUTABLE = "executable"
    FIRM = "firm"
    INDICATIVE = "indicative"
    DELAYED = "delayed"
    STALE = "stale"
    LOCKED = "locked"
    CROSSED = "crossed"
    HALTED = "halted"
    SUSPENDED = "suspended"
    AUCTION = "auction"
    CLOSING = "closing"
    UNOFFICIAL = "unofficial"
    UNKNOWN = "unknown"


class QuoteValidationPolicy(StrEnum):
    """Policy governing how crossed, stale, or incomplete quotes are reported (never silently repaired)."""

    STRICT = "strict"
    FLAG = "flag"
    PERMISSIVE = "permissive"


def is_executable_condition(condition: QuoteCondition | str) -> bool:
    cond = QuoteCondition(str(condition).strip().lower())
    return cond in {QuoteCondition.EXECUTABLE, QuoteCondition.FIRM}


def is_indicative_condition(condition: QuoteCondition | str) -> bool:
    cond = QuoteCondition(str(condition).strip().lower())
    return cond in {QuoteCondition.INDICATIVE, QuoteCondition.DELAYED, QuoteCondition.UNOFFICIAL}


def is_crossed_or_locked_condition(condition: QuoteCondition | str) -> bool:
    cond = QuoteCondition(str(condition).strip().lower())
    return cond in {QuoteCondition.CROSSED, QuoteCondition.LOCKED}

"""Policy-driven market quote validation without silent repair (Section 8.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from ....core.calendar.types import UTCTimestamp
from .ohlc import is_ohlc_consistent
from .quote_status import (
    QuoteCondition,
    QuoteValidationPolicy,
    is_executable_condition,
)
from .timestamps import is_stale_quote, quote_age
from .types import MarketQuoteRecord, OHLCQuote

__all__ = (
    "QuoteValidationIssue",
    "QuoteValidationResult",
    "validate_market_quote",
    "validate_ohlc_quote",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class QuoteValidationIssue:
    """Structured diagnostic emitted during market quote validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class QuoteValidationResult:
    """Immutable validation report for market quote records."""

    is_valid: bool
    issues: tuple[QuoteValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def has_warnings(self) -> bool:
        return any(issue.severity == "warning" for issue in self.issues)

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(issue.code for issue in self.issues if issue.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(issue.code for issue in self.issues if issue.severity == "warning")


def _coerce_policy(policy: QuoteValidationPolicy | str) -> QuoteValidationPolicy:
    return QuoteValidationPolicy(str(policy).strip().lower())


def _append_for_policy(
    issues: list[QuoteValidationIssue],
    policy: QuoteValidationPolicy,
    *,
    code: str,
    message: str,
    field_path: str,
) -> None:
    if policy is QuoteValidationPolicy.PERMISSIVE:
        return
    severity = "error" if policy is QuoteValidationPolicy.STRICT else "warning"
    issues.append(
        QuoteValidationIssue(
            code=code,
            message=message,
            severity=severity,
            field_path=field_path,
        )
    )


def validate_market_quote(
    quote: MarketQuoteRecord,
    *,
    as_of: datetime | UTCTimestamp | None = None,
    max_age: timedelta | None = None,
    crossed_policy: QuoteValidationPolicy | str = QuoteValidationPolicy.STRICT,
    locked_policy: QuoteValidationPolicy | str = QuoteValidationPolicy.FLAG,
    stale_policy: QuoteValidationPolicy | str = QuoteValidationPolicy.STRICT,
    incomplete_policy: QuoteValidationPolicy | str = QuoteValidationPolicy.FLAG,
    require_executable: bool = False,
) -> QuoteValidationResult:
    """Validate a :class:`MarketQuoteRecord` according to explicit policies without silently repairing anomalies."""
    if not isinstance(quote, MarketQuoteRecord):
        raise TypeError("quote must be a MarketQuoteRecord")

    crossed_pol = _coerce_policy(crossed_policy)
    locked_pol = _coerce_policy(locked_policy)
    stale_pol = _coerce_policy(stale_policy)
    incomplete_pol = _coerce_policy(incomplete_policy)

    issues: list[QuoteValidationIssue] = []

    # 1. Incomplete or empty quote pair checks (never silently fabricate missing side)
    if quote.bid is None and quote.ask is None:
        _append_for_policy(
            issues,
            incomplete_pol,
            code="EMPTY_QUOTE",
            message="Market quote has neither bid nor ask populated",
            field_path="bid,ask",
        )
    elif not quote.is_complete_pair:
        missing = "ask" if quote.ask is None else "bid"
        _append_for_policy(
            issues,
            incomplete_pol,
            code="INCOMPLETE_QUOTE_PAIR",
            message=f"One-sided market quote is missing {missing}",
            field_path=missing,
        )

    # 2. Crossed and locked market checks (never silently swap bid and ask)
    if quote.is_crossed:
        _append_for_policy(
            issues,
            crossed_pol,
            code="CROSSED_MARKET",
            message=f"Crossed market quote detected: bid ({quote.bid}) > ask ({quote.ask})",
            field_path="bid,ask",
        )
    elif quote.is_locked:
        _append_for_policy(
            issues,
            locked_pol,
            code="LOCKED_MARKET",
            message=f"Locked market quote detected: bid == ask ({quote.bid})",
            field_path="bid,ask",
        )

    # 3. Staleness and timestamp checks (strictly explicit as_of, never system clock)
    if quote.condition is QuoteCondition.STALE:
        _append_for_policy(
            issues,
            stale_pol,
            code="STALE_QUOTE_CONDITION",
            message="Market quote carries explicit STALE condition",
            field_path="condition",
        )
    if as_of is not None and max_age is not None:
        age = quote_age(quote.timestamps, as_of=as_of)
        stale = is_stale_quote(quote.timestamps, as_of=as_of, max_age=max_age)
        if stale is None:
            _append_for_policy(
                issues,
                stale_pol,
                code="MISSING_QUOTE_TIMESTAMP",
                message="Cannot verify quote freshness because no market quote timestamp is recorded",
                field_path="timestamps",
            )
        elif stale:
            _append_for_policy(
                issues,
                stale_pol,
                code="STALE_QUOTE",
                message=f"Market quote age ({age}) exceeds configured max_age ({max_age})",
                field_path="timestamps",
            )
        elif age is not None and age < timedelta(0):
            _append_for_policy(
                issues,
                stale_pol,
                code="FUTURE_QUOTE_TIMESTAMP",
                message=f"Market quote timestamp lies ahead of as_of by {-age}",
                field_path="timestamps",
            )
    elif max_age is not None and as_of is None:
        raise ValueError("as_of must be provided explicitly whenever max_age is specified")

    # 4. Executability check
    if require_executable and not is_executable_condition(quote.condition):
        issues.append(
            QuoteValidationIssue(
                code="NON_EXECUTABLE_QUOTE",
                message=f"Quote condition {quote.condition.value!r} is not executable",
                severity="error",
                field_path="condition",
            )
        )

    return QuoteValidationResult(
        is_valid=not any(issue.severity == "error" for issue in issues),
        issues=tuple(issues),
    )


def validate_ohlc_quote(
    ohlc: OHLCQuote,
    *,
    inconsistent_policy: QuoteValidationPolicy | str = QuoteValidationPolicy.STRICT,
) -> QuoteValidationResult:
    """Validate OHLC price ordering without silently clamping out-of-range values."""
    if not isinstance(ohlc, OHLCQuote):
        raise TypeError("ohlc must be an OHLCQuote")
    policy = _coerce_policy(inconsistent_policy)
    issues: list[QuoteValidationIssue] = []

    if not is_ohlc_consistent(ohlc):
        if ohlc.low > ohlc.high:
            _append_for_policy(
                issues,
                policy,
                code="OHLC_LOW_EXCEEDS_HIGH",
                message=f"OHLC low ({ohlc.low}) exceeds high ({ohlc.high})",
                field_path="low,high",
            )
        if ohlc.open < ohlc.low or ohlc.open > ohlc.high:
            _append_for_policy(
                issues,
                policy,
                code="OHLC_OPEN_OUT_OF_RANGE",
                message=f"OHLC open ({ohlc.open}) lies outside [low={ohlc.low}, high={ohlc.high}]",
                field_path="open",
            )
        if ohlc.close < ohlc.low or ohlc.close > ohlc.high:
            _append_for_policy(
                issues,
                policy,
                code="OHLC_CLOSE_OUT_OF_RANGE",
                message=f"OHLC close ({ohlc.close}) lies outside [low={ohlc.low}, high={ohlc.high}]",
                field_path="close",
            )

    return QuoteValidationResult(
        is_valid=not any(issue.severity == "error" for issue in issues),
        issues=tuple(issues),
    )

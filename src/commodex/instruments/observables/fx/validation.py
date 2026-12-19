"""Validation for FX observations, bid/ask quotes, and triangulation compatibility (Section 13.3)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from .types import (
    ContractualFXRate,
    FXBidAskQuote,
    FXObservation,
    FXOriginKind,
    FXRateType,
)

__all__ = (
    "FXValidationIssue",
    "FXValidationResult",
    "validate_fx_observation",
    "validate_fx_bid_ask",
    "validate_triangulation_compatibility",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class FXValidationIssue:
    """Structured diagnostic emitted during FX observable validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class FXValidationResult:
    """Immutable validation report for FX observations and quotes."""

    is_valid: bool
    issues: tuple[FXValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def validate_fx_observation(
    observation: FXObservation | ContractualFXRate,
    *,
    require_live_market: bool = False,
    require_official_fixing: bool = False,
    require_value_date: bool = False,
) -> FXValidationResult:
    """Validate an :class:`FXObservation` (or reject a :class:`ContractualFXRate` when live market FX is required)."""
    issues: list[FXValidationIssue] = []

    if isinstance(observation, ContractualFXRate):
        if require_live_market or require_official_fixing:
            issues.append(
                FXValidationIssue(
                    code="CONTRACTUAL_FX_NOT_LIVE_OBSERVATION",
                    message=(
                        f"ContractualFXRate ({observation.contract_reference}) cannot satisfy "
                        "a live FX or official fixing requirement"
                    ),
                    field_path="origin_kind",
                )
            )
        return FXValidationResult(
            is_valid=not any(i.severity == "error" for i in issues),
            issues=tuple(issues),
        )

    if not isinstance(observation, FXObservation):
        raise TypeError("observation must be an FXObservation or ContractualFXRate")

    if require_live_market and not observation.is_live_market_observation:
        issues.append(
            FXValidationIssue(
                code="CONTRACTUAL_FX_NOT_LIVE_OBSERVATION",
                message=f"FX observation for {observation.pair} is marked CONTRACTUAL_FIXED",
                field_path="origin_kind",
            )
        )

    if require_official_fixing and (
        observation.origin_kind is not FXOriginKind.OFFICIAL_FIXING
        and observation.rate_type is not FXRateType.FIXING
    ):
        issues.append(
            FXValidationIssue(
                code="NON_OFFICIAL_FX_FOR_FIXING",
                message=(
                    f"FX observation for {observation.pair} (origin_kind={observation.origin_kind.value!r}) "
                    "is not an official fixing"
                ),
                field_path="origin_kind",
            )
        )

    if observation.rate_type is FXRateType.FIXING and observation.fixing_methodology is None:
        issues.append(
            FXValidationIssue(
                code="FIXING_MISSING_METHODOLOGY",
                message=f"Official FX fixing for {observation.pair} is missing fixing_methodology",
                field_path="fixing_methodology",
            )
        )

    if (require_value_date or observation.rate_type is FXRateType.FORWARD) and observation.value_date is None:
        issues.append(
            FXValidationIssue(
                code="MISSING_VALUE_DATE",
                message=f"FX observation for {observation.pair} ({observation.rate_type.value}) requires value_date",
                field_path="value_date",
            )
        )

    return FXValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_fx_bid_ask(
    quote: FXBidAskQuote,
    *,
    allow_crossed: bool = False,
) -> FXValidationResult:
    """Validate a directional two-sided :class:`FXBidAskQuote` without silently repairing crossed sides."""
    if not isinstance(quote, FXBidAskQuote):
        raise TypeError("quote must be an FXBidAskQuote")
    issues: list[FXValidationIssue] = []
    if quote.is_crossed:
        issues.append(
            FXValidationIssue(
                code="CROSSED_FX_QUOTE",
                message=f"FX quote for {quote.pair} is crossed: bid ({quote.bid}) > ask ({quote.ask})",
                severity="warning" if allow_crossed else "error",
                field_path="bid,ask",
            )
        )
    return FXValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_triangulation_compatibility(
    leg1: FXObservation,
    leg2: FXObservation,
    *,
    max_timing_mismatch: timedelta | None = None,
) -> FXValidationResult:
    """Check whether two :class:`FXObservation` legs can be safely triangulated."""
    if not isinstance(leg1, FXObservation) or not isinstance(leg2, FXObservation):
        raise TypeError("leg1 and leg2 must be FXObservation instances")
    issues: list[FXValidationIssue] = []

    shared = {leg1.base_currency, leg1.quote_currency} & {leg2.base_currency, leg2.quote_currency}
    if len(shared) != 1:
        issues.append(
            FXValidationIssue(
                code="NO_UNIQUE_PIVOT_CURRENCY",
                message=f"Pairs {leg1.pair} and {leg2.pair} do not share a unique pivot currency",
                field_path="pair",
            )
        )
    if leg1.tenor.upper() != leg2.tenor.upper():
        issues.append(
            FXValidationIssue(
                code="INCOMPATIBLE_TRIANGULATION_TENORS",
                message=f"Leg tenors differ ({leg1.tenor!r} vs {leg2.tenor!r})",
                field_path="tenor",
            )
        )
    if leg1.value_date != leg2.value_date:
        issues.append(
            FXValidationIssue(
                code="INCOMPATIBLE_TRIANGULATION_VALUE_DATES",
                message=f"Leg value dates differ ({leg1.value_date} vs {leg2.value_date})",
                field_path="value_date",
            )
        )
    if max_timing_mismatch is not None:
        mismatch = abs(leg1.reference_timestamp - leg2.reference_timestamp)
        if mismatch > max_timing_mismatch:
            issues.append(
                FXValidationIssue(
                    code="EXCESSIVE_TRIANGULATION_TIMING_MISMATCH",
                    message=f"Leg timestamp mismatch ({mismatch}) exceeds limit ({max_timing_mismatch})",
                    field_path="reference_timestamp",
                )
            )
    return FXValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )

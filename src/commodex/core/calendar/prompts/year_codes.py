"""Explicit, leak-free contract year encoding and point-in-time resolution."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any

from ..exceptions import (
    AmbiguousContractYearError,
    InvalidYearCodeError,
    MissingResolutionContextError,
)
from ..types import CalendarProvenance, UTCTimestamp
from .enums import YearResolutionPolicy


@dataclass(frozen=True, slots=True)
class YearResolutionContext:
    """Explicit configuration and temporal bounds for resolving 1- and 2-digit contract years."""

    reference_date: date | None = None
    minimum_year: int | None = None
    maximum_year: int | None = None
    decade: int | None = None
    century: int | None = None
    lookback_years: int | None = None
    lookahead_years: int | None = None
    policy: YearResolutionPolicy = YearResolutionPolicy.NEAREST_YEAR
    product_id: str | None = None
    calendar_id: str | None = None
    as_of: datetime | UTCTimestamp | None = None
    listed_years: tuple[int, ...] = ()
    contract_month: int | None = None

    def __post_init__(self) -> None:
        if self.reference_date is not None and type(self.reference_date) is not date:
            raise InvalidYearCodeError(
                "YearResolutionContext.reference_date must be an exact datetime.date or None."
            )
        for label in (
            "minimum_year",
            "maximum_year",
            "decade",
            "century",
            "lookback_years",
            "lookahead_years",
            "contract_month",
        ):
            val = getattr(self, label)
            if val is not None and type(val) is not int:
                raise InvalidYearCodeError(
                    f"YearResolutionContext.{label} must be int or None."
                )
        if self.minimum_year is not None and not (1 <= self.minimum_year <= 9999):
            raise InvalidYearCodeError("minimum_year must lie in 1..9999.")
        if self.maximum_year is not None and not (1 <= self.maximum_year <= 9999):
            raise InvalidYearCodeError("maximum_year must lie in 1..9999.")
        if (
            self.minimum_year is not None
            and self.maximum_year is not None
            and self.minimum_year > self.maximum_year
        ):
            raise InvalidYearCodeError("minimum_year cannot exceed maximum_year.")
        if self.decade is not None and (
            self.decade < 0 or self.decade > 9990 or self.decade % 10 != 0
        ):
            raise InvalidYearCodeError(
                "decade must be a multiple of 10 in 0..9990 (e.g. 2020)."
            )
        if self.century is not None and (
            self.century < 0 or self.century > 9900 or self.century % 100 != 0
        ):
            raise InvalidYearCodeError(
                "century must be a multiple of 100 in 0..9900 (e.g. 2000)."
            )
        if self.lookback_years is not None and self.lookback_years < 0:
            raise InvalidYearCodeError("lookback_years must be non-negative.")
        if self.lookahead_years is not None and self.lookahead_years < 0:
            raise InvalidYearCodeError("lookahead_years must be non-negative.")
        if self.contract_month is not None and not (1 <= self.contract_month <= 12):
            raise InvalidYearCodeError("contract_month must lie in 1..12.")
        object.__setattr__(self, "policy", YearResolutionPolicy.from_wire(self.policy))
        if self.as_of is not None:
            ts = (
                self.as_of
                if isinstance(self.as_of, UTCTimestamp)
                else UTCTimestamp(self.as_of)
            )
            object.__setattr__(self, "as_of", ts)
        years = tuple(sorted({int(y) for y in self.listed_years}))
        for y in years:
            if not (1 <= y <= 9999):
                raise InvalidYearCodeError("listed_years entries must lie in 1..9999.")
        object.__setattr__(self, "listed_years", years)


@dataclass(frozen=True, slots=True)
class YearResolutionExplanation:
    """Audit explanation for how a contract year string was resolved."""

    original_input: str
    digits_length: int
    resolved_year: int | None
    candidates: tuple[int, ...]
    policy: YearResolutionPolicy
    reference_date: date | None
    delivery_year: int | None
    expiry_year: int | None
    reason: str
    as_of: UTCTimestamp | None = None
    provenance: CalendarProvenance | None = None


def validate_year_code(year_code: str | int) -> str:
    """Validate syntactic contract year representation (1-, 2-, or 4-digit digits or integer)."""
    if type(year_code) is int:
        if not (1 <= year_code <= 9999):
            raise InvalidYearCodeError(
                f"Year integer must lie in 1..9999, got {year_code}."
            )
        return f"{year_code:04d}"
    if type(year_code) is not str or not year_code.strip():
        raise InvalidYearCodeError(f"Invalid year code {year_code!r}.")
    cleaned = year_code.strip()
    if not cleaned.isdigit() or len(cleaned) not in (1, 2, 4):
        raise InvalidYearCodeError(
            f"Year code must contain 1, 2, or 4 digits, got {year_code!r}."
        )
    if len(cleaned) == 4 and int(cleaned) == 0:
        raise InvalidYearCodeError("Gregorian year 0000 is invalid.")
    return cleaned


def validate_year_resolution_context(context: Any) -> YearResolutionContext:
    if not isinstance(context, YearResolutionContext):
        raise InvalidYearCodeError(
            f"Expected YearResolutionContext, got {type(context).__name__}."
        )
    return context


def encode_year(year: int, *, digits: int = 2) -> str:
    """Encode an explicit 4-digit year as 1-, 2-, or 4-digit contract code without pivoting."""
    if type(year) is not int or not (1 <= year <= 9999):
        raise InvalidYearCodeError(f"Year must be an int in 1..9999, got {year!r}.")
    if digits == 4:
        return f"{year:04d}"
    if digits == 2:
        return f"{year % 100:02d}"
    if digits == 1:
        return f"{year % 10}"
    raise InvalidYearCodeError("Year encoding digits must be 1, 2, or 4.")


def _default_window(context: YearResolutionContext) -> tuple[int, int]:
    lo = 1900 if context.minimum_year is None else context.minimum_year
    hi = 2199 if context.maximum_year is None else context.maximum_year
    if context.decade is not None:
        lo = max(lo, context.decade)
        hi = min(hi, context.decade + 9)
    if context.century is not None:
        lo = max(lo, context.century)
        hi = min(hi, context.century + 99)
    if context.reference_date is not None:
        if context.lookback_years is not None:
            lo = max(lo, context.reference_date.year - context.lookback_years)
        if context.lookahead_years is not None:
            hi = min(hi, context.reference_date.year + context.lookahead_years)
        if (
            context.policy == YearResolutionPolicy.ROLLING_WINDOW
            and context.lookback_years is None
            and context.lookahead_years is None
        ):
            lo = max(lo, context.reference_date.year - 20)
            hi = min(hi, context.reference_date.year + 20)
    return max(1, lo), min(9999, hi)


def get_candidate_years(
    year_code: str | int,
    context: YearResolutionContext | None = None,
    *,
    reference_date: date | None = None,
    minimum_year: int | None = None,
    maximum_year: int | None = None,
) -> tuple[int, ...]:
    """Return sorted candidate 4-digit years consistent with ``year_code`` and bounds."""
    cleaned = validate_year_code(year_code)
    ctx = context or YearResolutionContext(
        reference_date=reference_date,
        minimum_year=minimum_year,
        maximum_year=maximum_year,
    )
    val = int(cleaned)
    n = len(cleaned)
    if n == 4:
        lo = 1 if ctx.minimum_year is None else ctx.minimum_year
        hi = 9999 if ctx.maximum_year is None else ctx.maximum_year
        return (val,) if lo <= val <= hi else ()

    step = 10 if n == 1 else 100
    lo, hi = _default_window(ctx)
    if ctx.policy == YearResolutionPolicy.EXPLICIT_DECADE:
        if ctx.decade is None:
            raise MissingResolutionContextError(
                "EXPLICIT_DECADE policy requires context.decade."
            )
        candidates = (
            (ctx.decade + val,)
            if n == 1
            else tuple(
                y
                for y in (ctx.decade // 100 * 100 + val,)
                if ctx.decade <= y <= ctx.decade + 9
            )
        )
        candidates = tuple(y for y in candidates if lo <= y <= hi)
    elif ctx.policy == YearResolutionPolicy.EXPLICIT_CENTURY:
        if ctx.century is None:
            raise MissingResolutionContextError(
                "EXPLICIT_CENTURY policy requires context.century."
            )
        if n == 1:
            candidates = tuple(
                y
                for y in range(ctx.century + val, ctx.century + 100, 10)
                if lo <= y <= hi
            )
        else:
            y = ctx.century + val
            candidates = (y,) if lo <= y <= hi else ()
    else:
        first = ((max(lo, 1) - val + step - 1) // step) * step + val
        if first < 1:
            first += step
        candidates = tuple(range(first, hi + 1, step))

    if ctx.listed_years:
        listed = set(ctx.listed_years)
        candidates = tuple(y for y in candidates if y in listed)
    return tuple(sorted(candidates))


def _resolve_with_explanation(
    year_code: str | int,
    *,
    context: YearResolutionContext | None = None,
    reference_date: date | None = None,
    policy: YearResolutionPolicy | str | None = None,
    decade: int | None = None,
    century: int | None = None,
    minimum_year: int | None = None,
    maximum_year: int | None = None,
    contract_month: int | None = None,
    listed_years: tuple[int, ...] | None = None,
    expiry_year_offset: int = 0,
    prefer_future_on_tie: bool = True,
) -> YearResolutionExplanation:
    cleaned = validate_year_code(year_code)
    n = len(cleaned)
    if context is None:
        inferred_policy = (
            YearResolutionPolicy.from_wire(policy)
            if policy is not None
            else YearResolutionPolicy.EXPLICIT_DECADE
            if decade is not None
            else YearResolutionPolicy.EXPLICIT_CENTURY
            if century is not None
            else YearResolutionPolicy.STRICT
            if (n in (1, 2) and reference_date is None and not listed_years)
            else YearResolutionPolicy.NEAREST_YEAR
        )
        ctx = YearResolutionContext(
            reference_date=reference_date,
            minimum_year=minimum_year,
            maximum_year=maximum_year,
            decade=decade,
            century=century,
            policy=inferred_policy,
            listed_years=tuple(listed_years or ()),
            contract_month=contract_month,
        )
    else:
        overrides = {}
        if reference_date is not None:
            overrides["reference_date"] = reference_date
        if policy is not None:
            overrides["policy"] = YearResolutionPolicy.from_wire(policy)
        if decade is not None:
            overrides["decade"] = decade
        if century is not None:
            overrides["century"] = century
        if minimum_year is not None:
            overrides["minimum_year"] = minimum_year
        if maximum_year is not None:
            overrides["maximum_year"] = maximum_year
        if contract_month is not None:
            overrides["contract_month"] = contract_month
        if listed_years is not None:
            overrides["listed_years"] = tuple(listed_years)
        ctx = replace(context, **overrides) if overrides else context

    candidates = get_candidate_years(cleaned, ctx)
    eff_month = ctx.contract_month

    if n == 4:
        if not candidates:
            raise InvalidYearCodeError(
                f"Year {cleaned} falls outside permitted year range."
            )
        y = candidates[0]
        return YearResolutionExplanation(
            original_input=str(year_code),
            digits_length=n,
            resolved_year=y,
            candidates=candidates,
            policy=ctx.policy,
            reference_date=ctx.reference_date,
            delivery_year=y,
            expiry_year=y + expiry_year_offset,
            reason="explicit_four_digit_year",
            as_of=ctx.as_of,
        )

    pol = ctx.policy
    if pol == YearResolutionPolicy.RETURN_CANDIDATES:
        return YearResolutionExplanation(
            original_input=str(year_code),
            digits_length=n,
            resolved_year=candidates[0] if len(candidates) == 1 else None,
            candidates=candidates,
            policy=pol,
            reference_date=ctx.reference_date,
            delivery_year=candidates[0] if len(candidates) == 1 else None,
            expiry_year=(candidates[0] + expiry_year_offset)
            if len(candidates) == 1
            else None,
            reason="return_all_candidates",
            as_of=ctx.as_of,
        )

    if pol == YearResolutionPolicy.STRICT:
        if len(candidates) == 1:
            y = candidates[0]
            return YearResolutionExplanation(
                str(year_code),
                n,
                y,
                candidates,
                pol,
                ctx.reference_date,
                y,
                y + expiry_year_offset,
                "unique_candidate_in_strict_bounds",
                ctx.as_of,
            )
        raise AmbiguousContractYearError(
            f"Abbreviated contract year {year_code!r} is ambiguous under STRICT policy (candidates={candidates}).",
            details={"year_code": str(year_code), "candidates": list(candidates)},
        )

    if not candidates:
        raise InvalidYearCodeError(
            f"No candidate year matches {year_code!r} under {pol.value}."
        )

    if pol == YearResolutionPolicy.EXPLICIT_DECADE:
        if len(candidates) != 1:
            raise AmbiguousContractYearError(
                f"Year {year_code!r} has {len(candidates)} candidates in decade {ctx.decade}."
            )
        y = candidates[0]
        return YearResolutionExplanation(
            str(year_code),
            n,
            y,
            candidates,
            pol,
            ctx.reference_date,
            y,
            y + expiry_year_offset,
            "explicit_decade",
            ctx.as_of,
        )

    if pol == YearResolutionPolicy.EXPLICIT_CENTURY:
        if len(candidates) != 1:
            raise AmbiguousContractYearError(
                f"Year {year_code!r} is still ambiguous within century {ctx.century}."
            )
        y = candidates[0]
        return YearResolutionExplanation(
            str(year_code),
            n,
            y,
            candidates,
            pol,
            ctx.reference_date,
            y,
            y + expiry_year_offset,
            "explicit_century",
            ctx.as_of,
        )

    if pol == YearResolutionPolicy.LISTED_CONTRACT_ONLY:
        if not ctx.listed_years:
            raise MissingResolutionContextError(
                "LISTED_CONTRACT_ONLY requires non-empty listed_years or a cycle inventory."
            )
        if len(candidates) == 1:
            y = candidates[0]
            return YearResolutionExplanation(
                str(year_code),
                n,
                y,
                candidates,
                pol,
                ctx.reference_date,
                y,
                y + expiry_year_offset,
                "unique_listed_contract_year",
                ctx.as_of,
            )
        if ctx.reference_date is None:
            raise AmbiguousContractYearError(
                f"Multiple listed years {candidates} match {year_code!r}; supply reference_date to disambiguate."
            )

    if ctx.reference_date is None:
        if len(candidates) == 1:
            y = candidates[0]
            return YearResolutionExplanation(
                str(year_code),
                n,
                y,
                candidates,
                pol,
                None,
                y,
                y + expiry_year_offset,
                "unique_candidate",
                ctx.as_of,
            )
        raise MissingResolutionContextError(
            f"Resolving abbreviated year {year_code!r} under {pol.value} requires an explicit reference_date."
        )

    ref_y = ctx.reference_date.year
    ref_m = ctx.reference_date.month

    if pol == YearResolutionPolicy.FUTURE_ONLY:
        eligible = [
            y
            for y in candidates
            if (y > ref_y) or (y == ref_y and (eff_month is None or eff_month >= ref_m))
        ]
        if not eligible:
            raise InvalidYearCodeError(
                f"No future candidate year found for {year_code!r} from {ctx.reference_date}."
            )
        y = eligible[0]
        reason = "future_or_current_year"
    elif pol == YearResolutionPolicy.HISTORICAL_ONLY:
        eligible = [
            y
            for y in candidates
            if (y < ref_y) or (y == ref_y and (eff_month is None or eff_month <= ref_m))
        ]
        if not eligible:
            raise InvalidYearCodeError(
                f"No historical candidate year found for {year_code!r} up to {ctx.reference_date}."
            )
        y = eligible[-1]
        reason = "historical_or_current_year"
    else:
        # NEAREST_YEAR, ROLLING_WINDOW, or LISTED_CONTRACT_ONLY with reference_date
        if eff_month is not None:
            ref_idx = ref_y * 12 + (ref_m - 1)

            def score(y: int) -> tuple[int, int]:
                ym_idx = y * 12 + (eff_month - 1)
                dist = abs(ym_idx - ref_idx)
                tie = (
                    0
                    if (
                        (prefer_future_on_tie and ym_idx >= ref_idx)
                        or (not prefer_future_on_tie and ym_idx <= ref_idx)
                    )
                    else 1
                )
                return (dist, tie)
        else:

            def score(y: int) -> tuple[int, int]:
                dist = abs(y - ref_y)
                tie = (
                    0
                    if (
                        (prefer_future_on_tie and y >= ref_y)
                        or (not prefer_future_on_tie and y <= ref_y)
                    )
                    else 1
                )
                return (dist, tie)

        y = min(candidates, key=score)
        reason = f"nearest_year_by_{pol.value}"

    return YearResolutionExplanation(
        original_input=str(year_code),
        digits_length=n,
        resolved_year=y,
        candidates=candidates,
        policy=pol,
        reference_date=ctx.reference_date,
        delivery_year=y,
        expiry_year=y + expiry_year_offset,
        reason=reason,
        as_of=ctx.as_of,
    )


def decode_year(
    year_code: str | int, *, context: YearResolutionContext | None = None, **options
) -> int:
    return resolve_contract_year(year_code, context=context, **options)


def resolve_single_digit_year(
    year_code: str | int, *, context: YearResolutionContext | None = None, **options
) -> int:
    token = str(year_code).strip()
    if len(token) != 1 or not token.isdigit():
        raise InvalidYearCodeError(
            f"Expected a single-digit year code (0..9), got {year_code!r}."
        )
    return resolve_contract_year(token, context=context, **options)


def resolve_two_digit_year(
    year_code: str | int, *, context: YearResolutionContext | None = None, **options
) -> int:
    token = str(year_code).strip()
    if len(token) != 2 or not token.isdigit():
        raise InvalidYearCodeError(
            f"Expected a two-digit year code (00..99), got {year_code!r}."
        )
    return resolve_contract_year(token, context=context, **options)


def resolve_four_digit_year(
    year_code: str | int,
    *,
    minimum_year: int | None = None,
    maximum_year: int | None = None,
) -> int:
    token = validate_year_code(year_code)
    if len(token) != 4:
        raise InvalidYearCodeError(
            f"Expected a four-digit year code, got {year_code!r}."
        )
    y = int(token)
    if (
        minimum_year is not None
        and y < minimum_year
        or maximum_year is not None
        and y > maximum_year
    ):
        raise InvalidYearCodeError(
            f"Year {y} violates bounds [{minimum_year}, {maximum_year}]."
        )
    return y


def resolve_contract_year(
    year_code: str | int,
    *,
    context: YearResolutionContext | None = None,
    reference_date: date | None = None,
    policy: YearResolutionPolicy | str | None = None,
    decade: int | None = None,
    century: int | None = None,
    minimum_year: int | None = None,
    maximum_year: int | None = None,
    contract_month: int | None = None,
    listed_years: tuple[int, ...] | None = None,
) -> int | tuple[int, ...]:
    """Resolve 1-, 2-, or 4-digit contract year under explicit policy and context."""
    explanation = _resolve_with_explanation(
        year_code,
        context=context,
        reference_date=reference_date,
        policy=policy,
        decade=decade,
        century=century,
        minimum_year=minimum_year,
        maximum_year=maximum_year,
        contract_month=contract_month,
        listed_years=listed_years,
    )
    if explanation.policy == YearResolutionPolicy.RETURN_CANDIDATES:
        return explanation.candidates
    assert explanation.resolved_year is not None
    return explanation.resolved_year


def explain_year_resolution(
    year_code: str | int,
    *,
    context: YearResolutionContext | None = None,
    **options,
) -> YearResolutionExplanation:
    return _resolve_with_explanation(year_code, context=context, **options)


__all__ = (
    "YearResolutionContext",
    "YearResolutionExplanation",
    "YearResolutionPolicy",
    "decode_year",
    "encode_year",
    "explain_year_resolution",
    "get_candidate_years",
    "resolve_contract_year",
    "resolve_four_digit_year",
    "resolve_single_digit_year",
    "resolve_two_digit_year",
    "validate_year_code",
    "validate_year_resolution_context",
)

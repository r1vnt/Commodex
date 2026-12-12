"""Validation helpers for prompt codes, month codes, year codes, and profiles."""

from __future__ import annotations

from ..exceptions import InvalidPromptCodeError
from .month_codes import validate_month_code
from .parsing import parse_prompt_code
from .profiles import PromptNotationProfile, get_notation_profile
from .year_codes import (
    YearResolutionContext,
    validate_year_code,
    validate_year_resolution_context,
)


def validate_prompt_code(
    text: str,
    *,
    profile: str | PromptNotationProfile | None = None,
    context: YearResolutionContext | None = None,
    strict_ambiguity: bool = False,
) -> bool:
    """Validate syntactic and profile validity of ``text``; raise :class:`PromptCodeError` on failure."""
    if type(text) is not str or not text.strip():
        raise InvalidPromptCodeError("Prompt code must be a non-empty string.")
    prof = get_notation_profile(profile)
    # If abbreviated year has no context passed for validation only, use a candidate-check
    # or supplied context.
    ctx = context or YearResolutionContext(policy="return_candidates")
    parse_prompt_code(
        text, profile=prof, context=ctx, strict_ambiguity=strict_ambiguity
    )
    return True


__all__ = (
    "validate_month_code",
    "validate_prompt_code",
    "validate_year_code",
    "validate_year_resolution_context",
)

"""Small input checks shared across the forwards package."""

from __future__ import annotations

from datetime import datetime

from .exceptions import ForwardValidationError

__all__ = ["aware"]


def aware(value, name: str) -> datetime:
    """``value`` if it is a timezone-aware datetime; otherwise a validation error naming ``name``."""
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ForwardValidationError(f"{name} must be a timezone-aware datetime")
    return value

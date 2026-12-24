"""The context futures resolution runs in: a knowledge cutoff and external providers.

``as_of`` is when the facts are known: a settlement price, statement or
delivery record published later is invisible, which makes every resolution
reproducible. Providers supply exchange and clearing records; none is
required, and nothing is fetched from a live source.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from .exceptions import FuturesValidationError

__all__ = ["FuturesContext", "MissingDataPolicy"]


class MissingDataPolicy(StrEnum):
    DEFER = "defer"  # missing records leave results unresolved
    FAIL = "fail"  # missing records raise


_PROVIDERS = {
    "settlement_price_provider": "settlement prices and their revisions",
    "statement_provider": "clearing statements (positions, variation, fees)",
    "delivery_record_provider": "notices, tenders, assignments and delivery records",
    "margin_record_provider": "externally calculated margin requirements and calls",
    "calendar_provider": "exchange and settlement calendars",
}


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesContext:
    """Knowledge cutoff, providers and the missing-data policy for one resolution.

    ``effective_at`` (default ``as_of``) is the point in time being
    evaluated; ``as_of`` is what is known about it. Evaluating an earlier
    day with today's knowledge sets ``effective_at`` before ``as_of``.
    """

    as_of: datetime
    effective_at: datetime | None = None
    settlement_price_provider: object | None = None
    statement_provider: object | None = None
    delivery_record_provider: object | None = None
    margin_record_provider: object | None = None
    calendar_provider: object | None = None
    missing_data_policy: MissingDataPolicy = MissingDataPolicy.DEFER

    def __post_init__(self):
        for name in ("as_of", "effective_at"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, datetime) or value.utcoffset() is None):
                raise FuturesValidationError(f"{name} must be a timezone-aware datetime")
        if self.effective_at is None:
            object.__setattr__(self, "effective_at", self.as_of)
        elif self.effective_at > self.as_of:
            raise FuturesValidationError("effective_at cannot be after the knowledge cutoff as_of")
        object.__setattr__(self, "missing_data_policy", MissingDataPolicy(self.missing_data_policy))

    def knows(self, published_at: datetime | None) -> bool:
        """Whether a record published at ``published_at`` is visible at this cutoff."""
        return published_at is not None and published_at <= self.as_of

    @property
    def providers(self) -> dict[str, object]:
        return {name: getattr(self, name) for name in _PROVIDERS if getattr(self, name) is not None}

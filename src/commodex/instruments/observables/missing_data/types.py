"""Core immutable types, strategies, epistemological categories, and errors for missing data (Section 39)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text

__all__ = (
    "MissingDataStrategy",
    "MissingDataContext",
    "ValueResolutionCategory",
    "MissingDataCause",
    "MissingDataError",
    "LookaheadBiasError",
    "ContractualPolicyViolationError",
    "DataSlot",
    "ResolvedDataPoint",
)


class MissingDataStrategy(StrEnum):
    """All nine supported missing-data strategies (Section 39.1)."""

    ERROR = "error"
    DEFER = "defer"
    SKIP = "skip"
    FORWARD_FILL = "forward_fill"
    BACKWARD_FILL = "backward_fill"
    INTERPOLATE = "interpolate"
    SUBSTITUTE = "substitute"
    ESTIMATE = "estimate"
    MANUAL_RESOLUTION = "manual_resolution"


class MissingDataContext(StrEnum):
    """Usage context governing strictness of missing-data handling (Section 39.2)."""

    CONTRACTUAL_FIXING = "contractual_fixing"
    PHYSICAL_SETTLEMENT = "physical_settlement"
    HISTORICAL_BACKTEST = "historical_backtest"
    VALUATION = "valuation"
    ANALYTICAL_RESEARCH = "analytical_research"
    SCENARIO_ANALYSIS = "scenario_analysis"


class ValueResolutionCategory(StrEnum):
    """Epistemological provenance category that MUST remain distinguishable after normalisation (Section 39.2)."""

    OBSERVED_ORIGINAL = "observed_original"
    CONTRACTUAL_FALLBACK = "contractual_fallback"
    ANALYTICAL_IMPUTATION = "analytical_imputation"
    MODEL_PROJECTION = "model_projection"
    SYNTHETIC_SCENARIO = "synthetic_scenario"
    UNRESOLVED_MISSING = "unresolved_missing"


class MissingDataCause(StrEnum):
    """Root cause classification for a missing observation slot."""

    NOT_YET_DUE = "not_yet_due"
    NOT_PUBLISHED = "not_published"
    SOURCE_OUTAGE = "source_outage"
    MARKET_DISRUPTION = "market_disruption"
    WITHHELD = "withheld"
    REJECTED_QUALITY = "rejected_quality"
    STALE = "stale"
    UNKNOWN = "unknown"


class MissingDataError(ValueError):
    """Raised when a strict missing-data policy rejects unresolved missing requirements."""


class LookaheadBiasError(MissingDataError):
    """Raised when backward fill or interpolation is attempted without explicit look-ahead authorisation."""


class ContractualPolicyViolationError(MissingDataError):
    """Raised when an analytical imputation strategy is attempted in a strict contractual context without authorisation."""


def _exact_decimal_opt(value: Decimal | int | str | None, name: str) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float)")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


def _opt_text(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _req_utc(value: datetime | UTCTimestamp, name: str) -> datetime:
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp")


def _opt_utc(value: datetime | UTCTimestamp | None, name: str) -> datetime | None:
    if value is None:
        return None
    return _req_utc(value, name)


def _normalize_currency(code: str | None, name: str = "currency") -> str | None:
    if code is None:
        return None
    txt = _text(code, name).upper()
    if len(txt) != 3 or not txt.isalpha():
        raise ValueError(f"{name} must be a 3-letter ISO currency code (got {code!r})")
    return txt


def _non_negative_timedelta(value: timedelta, name: str) -> timedelta:
    if not isinstance(value, timedelta):
        raise TypeError(f"{name} must be a timedelta")
    if value < timedelta(0):
        raise ValueError(f"{name} must be non-negative")
    return value


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


@dataclass(frozen=True, slots=True, kw_only=True)
class DataSlot:
    """Single expected observation slot entering a missing-data policy pipeline."""

    slot_id: str
    observable_reference: str
    timestamp: datetime
    value: Decimal | None = None
    unit: str | None = None
    currency: str | None = None
    is_stale: bool = False
    is_withheld: bool = False
    cause: MissingDataCause | str | None = None
    due_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "slot_id", _text(self.slot_id, "slot_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        object.__setattr__(self, "timestamp", _req_utc(self.timestamp, "timestamp"))
        object.__setattr__(self, "value", _exact_decimal_opt(self.value, "value"))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        if not isinstance(self.is_stale, bool):
            raise TypeError("is_stale must be a bool")
        if not isinstance(self.is_withheld, bool):
            raise TypeError("is_withheld must be a bool")
        c = (
            None
            if self.cause is None
            else (self.cause if isinstance(self.cause, MissingDataCause) else MissingDataCause(str(self.cause)))
        )
        object.__setattr__(self, "cause", c)
        object.__setattr__(self, "due_at", _opt_utc(self.due_at, "due_at"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def is_missing(self) -> bool:
        return self.value is None or self.is_withheld


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedDataPoint:
    """Normalised output slot preserving full epistemological lineage (Section 39.2).

    Contractual fallbacks, analytical imputations, model projections, synthetic
    scenarios, and unresolved missing observations NEVER become indistinguishable.
    """

    slot_id: str
    observable_reference: str
    timestamp: datetime
    value: Decimal | None
    unit: str | None = None
    currency: str | None = None
    resolution_category: ValueResolutionCategory
    strategy_applied: MissingDataStrategy | None = None
    source_slot_ids: tuple[str, ...] = ()
    is_imputed: bool = False
    introduces_lookahead_bias: bool = False
    is_pending: bool = False
    is_skipped: bool = False
    requires_manual_decision: bool = False
    reason: str = ""
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "slot_id", _text(self.slot_id, "slot_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        object.__setattr__(self, "timestamp", _req_utc(self.timestamp, "timestamp"))
        object.__setattr__(self, "value", _exact_decimal_opt(self.value, "value"))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        cat = (
            self.resolution_category
            if isinstance(self.resolution_category, ValueResolutionCategory)
            else ValueResolutionCategory(str(self.resolution_category))
        )
        object.__setattr__(self, "resolution_category", cat)
        strat = (
            None
            if self.strategy_applied is None
            else (
                self.strategy_applied
                if isinstance(self.strategy_applied, MissingDataStrategy)
                else MissingDataStrategy(str(self.strategy_applied))
            )
        )
        object.__setattr__(self, "strategy_applied", strat)
        object.__setattr__(self, "source_slot_ids", tuple(self.source_slot_ids))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def is_observed_original(self) -> bool:
        return self.resolution_category is ValueResolutionCategory.OBSERVED_ORIGINAL

    @property
    def is_unresolved(self) -> bool:
        return self.resolution_category is ValueResolutionCategory.UNRESOLVED_MISSING


def _observed_point(slot: DataSlot) -> ResolvedDataPoint:
    return ResolvedDataPoint(
        slot_id=slot.slot_id,
        observable_reference=slot.observable_reference,
        timestamp=slot.timestamp,
        value=slot.value,
        unit=slot.unit,
        currency=slot.currency,
        resolution_category=ValueResolutionCategory.OBSERVED_ORIGINAL,
        strategy_applied=None,
        source_slot_ids=(slot.slot_id,),
        is_imputed=False,
        introduces_lookahead_bias=False,
        reason="Original observed value present",
        metadata=slot.metadata,
    )

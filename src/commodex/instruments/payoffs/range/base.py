"""Shared immutable base for range accrual, range occupation, and corridor payoffs (Section 16.4)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ...specifications.identifiers import _text
from ..enums import BoundaryTreatment
from ..primitives.types import _exact_decimal

__all__ = (
    "RangeMonitoringMode",
    "RangeWindowSpec",
    "ContinuousOccupationEvidence",
    "is_in_range",
)


class RangeMonitoringMode(StrEnum):
    """Discrete observation points vs continuous occupation time (Section 16.4)."""

    DISCRETE = "discrete"
    CONTINUOUS = "continuous"


@dataclass(frozen=True, slots=True, kw_only=True)
class RangeWindowSpec:
    """Single range-accrual observation window ``[L_i, U_i]`` with accrual rate ``c_i`` and time weight."""

    window_id: str
    observable_key: str
    lower_bound: Decimal | None = None
    upper_bound: Decimal | None = None
    accrual_rate: Decimal | None = Decimal("1")
    accrual_rate_key: str | None = None
    time_weight: Decimal = Decimal("1")
    lower_boundary: BoundaryTreatment = BoundaryTreatment.INCLUSIVE
    upper_boundary: BoundaryTreatment = BoundaryTreatment.INCLUSIVE
    occupation_evidence_key: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "window_id", _text(self.window_id, "window_id"))
        object.__setattr__(self, "observable_key", _text(self.observable_key, "observable_key"))
        lo = _exact_decimal(self.lower_bound, "lower_bound") if self.lower_bound is not None else None
        hi = _exact_decimal(self.upper_bound, "upper_bound") if self.upper_bound is not None else None
        if lo is None and hi is None:
            raise ValueError(f"RangeWindowSpec {self.window_id!r} requires at least one of lower_bound or upper_bound")
        if lo is not None and hi is not None and lo > hi:
            raise ValueError(f"RangeWindowSpec {self.window_id!r} lower_bound ({lo}) > upper_bound ({hi})")
        object.__setattr__(self, "lower_bound", lo)
        object.__setattr__(self, "upper_bound", hi)

        ar = _exact_decimal(self.accrual_rate, "accrual_rate") if self.accrual_rate is not None else None
        object.__setattr__(self, "accrual_rate", ar)
        if self.accrual_rate_key is not None:
            object.__setattr__(self, "accrual_rate_key", _text(self.accrual_rate_key, "accrual_rate_key"))
        if ar is None and self.accrual_rate_key is None:
            raise ValueError(f"RangeWindowSpec {self.window_id!r} requires accrual_rate or accrual_rate_key")

        tw = _exact_decimal(self.time_weight, "time_weight")
        if tw <= Decimal("0"):
            raise ValueError(f"RangeWindowSpec {self.window_id!r} time_weight must be > 0 (got {tw})")
        object.__setattr__(self, "time_weight", tw)

        lb = (
            self.lower_boundary
            if isinstance(self.lower_boundary, BoundaryTreatment)
            else BoundaryTreatment(str(self.lower_boundary))
        )
        ub = (
            self.upper_boundary
            if isinstance(self.upper_boundary, BoundaryTreatment)
            else BoundaryTreatment(str(self.upper_boundary))
        )
        object.__setattr__(self, "lower_boundary", lb)
        object.__setattr__(self, "upper_boundary", ub)
        if self.occupation_evidence_key is not None:
            object.__setattr__(
                self, "occupation_evidence_key", _text(self.occupation_evidence_key, "occupation_evidence_key")
            )


@dataclass(frozen=True, slots=True, kw_only=True)
class ContinuousOccupationEvidence:
    """Externally supplied or path-verified continuous occupation duration evidence (Section 16.4).

    Sparse discrete observations alone are insufficient to establish exact continuous occupation;
    ``is_complete_coverage`` must be ``True`` for the occupation fraction to be considered final.
    """

    window_id: str
    occupied_duration: Decimal
    total_duration: Decimal
    is_complete_coverage: bool = True
    duration_unit: str = "hours"

    def __post_init__(self) -> None:
        object.__setattr__(self, "window_id", _text(self.window_id, "window_id"))
        occ = _exact_decimal(self.occupied_duration, "occupied_duration")
        tot = _exact_decimal(self.total_duration, "total_duration")
        if tot <= Decimal("0"):
            raise ValueError(f"total_duration must be > 0 (got {tot})")
        if occ < Decimal("0") or occ > tot:
            raise ValueError(f"occupied_duration ({occ}) must be in [0, {tot}]")
        object.__setattr__(self, "occupied_duration", occ)
        object.__setattr__(self, "total_duration", tot)
        if not isinstance(self.is_complete_coverage, bool):
            raise TypeError("is_complete_coverage must be a bool")
        object.__setattr__(self, "duration_unit", _text(self.duration_unit, "duration_unit"))

    @property
    def occupation_fraction(self) -> Decimal:
        return self.occupied_duration / self.total_duration


def is_in_range(
    value: Decimal,
    *,
    lower_bound: Decimal | None = None,
    upper_bound: Decimal | None = None,
    lower_boundary: BoundaryTreatment = BoundaryTreatment.INCLUSIVE,
    upper_boundary: BoundaryTreatment = BoundaryTreatment.INCLUSIVE,
) -> bool:
    """Return whether ``value`` satisfies ``lower_bound <= value <= upper_bound`` under explicit boundaries."""
    v = _exact_decimal(value, "value")
    if lower_bound is not None:
        lo = _exact_decimal(lower_bound, "lower_bound")
        if lower_boundary is BoundaryTreatment.STRICT:
            if not (v > lo):
                return False
        else:
            if not (v >= lo):
                return False
    if upper_bound is not None:
        hi = _exact_decimal(upper_bound, "upper_bound")
        if upper_boundary is BoundaryTreatment.STRICT:
            if not (v < hi):
                return False
        else:
            if not (v <= hi):
                return False
    return True

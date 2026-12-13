"""Contractual treatment of benchmark corrections and restatements."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .enums import CorrectionTreatment

__all__ = [
    "BenchmarkCorrectionPolicy",
]


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, (int, str)):
        result = Decimal(value)
    else:
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


@dataclass(frozen=True, slots=True)
class BenchmarkCorrectionPolicy:
    """Contractual policy governing revisions or corrections to published benchmarks."""

    treatment: CorrectionTreatment = CorrectionTreatment.APPLY_WITHIN_WINDOW
    revision_window_days: int | None = None
    revision_window_is_business_days: bool = False
    materiality_threshold: Decimal | None = None
    preserve_original_observation: bool = True
    generates_true_up: bool = False
    cutoff_event_reference: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        treatment = CorrectionTreatment(self.treatment)
        if self.revision_window_days is not None:
            if isinstance(self.revision_window_days, bool) or not isinstance(
                self.revision_window_days, int
            ):
                raise TypeError("revision_window_days must be an int")
            if self.revision_window_days < 0:
                raise ValueError("revision_window_days must be non-negative")
        if (
            treatment is CorrectionTreatment.APPLY_WITHIN_WINDOW
            and self.revision_window_days is None
            and self.cutoff_event_reference is None
        ):
            raise ValueError(
                "APPLY_WITHIN_WINDOW requires revision_window_days or cutoff_event_reference"
            )
        for flag_name in (
            "revision_window_is_business_days",
            "preserve_original_observation",
            "generates_true_up",
        ):
            if type(getattr(self, flag_name)) is not bool:
                raise TypeError(f"{flag_name} must be bool")
        mat = (
            _decimal(self.materiality_threshold, "materiality_threshold")
            if self.materiality_threshold is not None
            else None
        )
        if mat is not None and mat < 0:
            raise ValueError("materiality_threshold must be non-negative")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "treatment", treatment)
        object.__setattr__(self, "materiality_threshold", mat)
        object.__setattr__(
            self,
            "cutoff_event_reference",
            _opt_text(self.cutoff_event_reference, "cutoff_event_reference"),
        )

    def should_apply_correction(
        self,
        *,
        days_since_publication: int,
        price_delta: Decimal | int | str | None = None,
    ) -> bool:
        """Determine whether a published correction is eligible under this policy."""
        if isinstance(days_since_publication, bool) or not isinstance(days_since_publication, int):
            raise TypeError("days_since_publication must be an int")
        if days_since_publication < 0:
            raise ValueError("days_since_publication must be non-negative")

        if self.treatment is CorrectionTreatment.IGNORE_REVISIONS:
            return False
        if self.treatment is CorrectionTreatment.REQUIRE_BILATERAL_AGREEMENT:
            return False
        if (
            self.revision_window_days is not None
            and days_since_publication > self.revision_window_days
        ):
            return False
        if self.materiality_threshold is not None and price_delta is not None:
            if abs(_decimal(price_delta, "price_delta")) < self.materiality_threshold:
                return False
        return True

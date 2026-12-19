"""External option exercise instruction confirmation observations (Section 27.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import (
    ConfirmationOutcome,
    _freeze_meta,
    _opt_text,
    _opt_utc,
    _positive_decimal,
    _req_utc,
)

__all__ = (
    "ExerciseConfirmationObservation",
    "record_exercise_confirmation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ExerciseConfirmationObservation:
    """Immutable externally supplied confirmation of an option exercise instruction."""

    confirmation_id: str
    option_reference: str
    exercised_quantity: Decimal
    unit: str
    confirmed_at: datetime
    outcome: ConfirmationOutcome | str = ConfirmationOutcome.CONFIRMED
    is_automatic: bool = False
    is_partial: bool = False
    notice_reference: str | None = None
    holder_reference: str | None = None
    clearing_or_venue_reference: str | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "confirmation_id", _text(self.confirmation_id, "confirmation_id"))
        object.__setattr__(self, "option_reference", _text(self.option_reference, "option_reference"))
        object.__setattr__(self, "exercised_quantity", _positive_decimal(self.exercised_quantity, "exercised_quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "confirmed_at", _req_utc(self.confirmed_at, "confirmed_at"))
        object.__setattr__(
            self,
            "outcome",
            self.outcome if isinstance(self.outcome, ConfirmationOutcome) else ConfirmationOutcome(str(self.outcome).strip().lower()),
        )
        if not isinstance(self.is_automatic, bool):
            raise TypeError("is_automatic must be a bool")
        if not isinstance(self.is_partial, bool):
            raise TypeError("is_partial must be a bool")
        object.__setattr__(self, "notice_reference", _opt_text(self.notice_reference, "notice_reference"))
        object.__setattr__(self, "holder_reference", _opt_text(self.holder_reference, "holder_reference"))
        object.__setattr__(self, "clearing_or_venue_reference", _opt_text(self.clearing_or_venue_reference, "clearing_or_venue_reference"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(
            self,
            "origin",
            self.origin if isinstance(self.origin, ObservationOrigin) else ObservationOrigin(str(self.origin)),
        )
        object.__setattr__(
            self,
            "status",
            self.status if isinstance(self.status, ObservationStatus) else ObservationStatus(str(self.status)),
        )
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


def record_exercise_confirmation(
    confirmation_id: str,
    *,
    option_reference: str,
    exercised_quantity: Decimal | int | str,
    unit: str,
    confirmed_at: datetime,
    **kwargs: Any,
) -> ExerciseConfirmationObservation:
    """Create an immutable :class:`ExerciseConfirmationObservation`."""
    return ExerciseConfirmationObservation(
        confirmation_id=confirmation_id,
        option_reference=option_reference,
        exercised_quantity=exercised_quantity,  # type: ignore[arg-type]
        unit=unit,
        confirmed_at=confirmed_at,
        **kwargs,
    )

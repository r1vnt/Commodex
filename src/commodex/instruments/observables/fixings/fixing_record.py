"""Externally supplied fixing record model (Section 30.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from ..types import ObservationKey
from .enums import FixingClassification
from .types import (
    _exact_decimal,
    _freeze_meta,
    _normalize_currency,
    _opt_text,
    _opt_utc,
)

__all__ = (
    "FixingRecord",
    "create_fixing_record",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class FixingRecord:
    """Immutable externally supplied fixing observation record (preliminary, final, corrected, or substituted)."""

    fixing_id: str
    observable_reference: str
    observation_key: ObservationKey
    value: Decimal
    unit: str
    currency: str | None = None
    classification: FixingClassification | str = FixingClassification.FINAL
    source_reference: str | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    available_at: datetime | None = None
    revision: int = 0
    supersedes_fixing_id: str | None = None
    is_substituted: bool = False
    substitution_reason: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "fixing_id", _text(self.fixing_id, "fixing_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        if not isinstance(self.observation_key, ObservationKey):
            raise TypeError("observation_key must be an ObservationKey")
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        object.__setattr__(
            self,
            "classification",
            self.classification
            if isinstance(self.classification, FixingClassification)
            else FixingClassification(str(self.classification).strip().lower()),
        )
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "available_at", _opt_utc(self.available_at, "available_at"))
        if isinstance(self.revision, bool) or not isinstance(self.revision, int) or self.revision < 0:
            raise ValueError("revision must be a non-negative integer")
        object.__setattr__(self, "supersedes_fixing_id", _opt_text(self.supersedes_fixing_id, "supersedes_fixing_id"))
        if not isinstance(self.is_substituted, bool):
            raise TypeError("is_substituted must be a bool")
        object.__setattr__(self, "substitution_reason", _opt_text(self.substitution_reason, "substitution_reason"))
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

    @property
    def is_preliminary(self) -> bool:
        return (
            self.classification is FixingClassification.PRELIMINARY
            or self.status in (ObservationStatus.PRELIMINARY, ObservationStatus.PROVISIONAL)
        )

    @property
    def is_final(self) -> bool:
        return (
            self.classification in (FixingClassification.FINAL, FixingClassification.CORRECTED, FixingClassification.SUBSTITUTED)
            and self.status in (ObservationStatus.FINAL, ObservationStatus.CORRECTED)
        )


def create_fixing_record(
    fixing_id: str,
    *,
    observable_reference: str,
    observation_key: ObservationKey,
    value: Decimal | int | str,
    unit: str,
    **kwargs: Any,
) -> FixingRecord:
    """Create an immutable :class:`FixingRecord`."""
    return FixingRecord(
        fixing_id=fixing_id,
        observable_reference=observable_reference,
        observation_key=observation_key,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        **kwargs,
    )

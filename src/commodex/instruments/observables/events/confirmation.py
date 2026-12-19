"""Generic external confirmation observations distinct from lifecycle transitions (Section 27.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import ConfirmationOutcome, _freeze_meta, _opt_text, _opt_utc, _req_utc

__all__ = (
    "ConfirmationObservation",
    "record_confirmation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ConfirmationObservation:
    """Immutable externally supplied confirmation record (never directly mutates Lifecycle state)."""

    confirmation_id: str
    target_reference: str
    outcome: ConfirmationOutcome | str
    confirmed_at: datetime
    confirming_party_reference: str | None = None
    contract_reference: str | None = None
    external_reference: str | None = None
    notes: str | None = None
    source_reference: str | None = None
    published_at: datetime | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "confirmation_id", _text(self.confirmation_id, "confirmation_id"))
        object.__setattr__(self, "target_reference", _text(self.target_reference, "target_reference"))
        object.__setattr__(
            self,
            "outcome",
            self.outcome if isinstance(self.outcome, ConfirmationOutcome) else ConfirmationOutcome(str(self.outcome).strip().lower()),
        )
        object.__setattr__(self, "confirmed_at", _req_utc(self.confirmed_at, "confirmed_at"))
        object.__setattr__(self, "confirming_party_reference", _opt_text(self.confirming_party_reference, "confirming_party_reference"))
        object.__setattr__(self, "contract_reference", _opt_text(self.contract_reference, "contract_reference"))
        object.__setattr__(self, "external_reference", _opt_text(self.external_reference, "external_reference"))
        object.__setattr__(self, "notes", _opt_text(self.notes, "notes"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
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
    def is_confirmed(self) -> bool:
        """True if external outcome is CONFIRMED (strictly observational)."""
        return self.outcome is ConfirmationOutcome.CONFIRMED


def record_confirmation(
    confirmation_id: str,
    *,
    target_reference: str,
    outcome: ConfirmationOutcome | str,
    confirmed_at: datetime,
    **kwargs: Any,
) -> ConfirmationObservation:
    """Create an immutable :class:`ConfirmationObservation`."""
    return ConfirmationObservation(
        confirmation_id=confirmation_id,
        target_reference=target_reference,
        outcome=outcome,
        confirmed_at=confirmed_at,
        **kwargs,
    )

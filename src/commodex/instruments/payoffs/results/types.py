"""Core component types, categories, and revision provenance for structured payoff results (Section 33)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ...observables.types import ObservationReference
from ...specifications.identifiers import _text
from ..linear.base import _normalize_ccy
from .diagnostics import PayoffDiagnostic

__all__ = (
    "ResultCategory",
    "SignConvention",
    "ConsumedObservationRecord",
    "PayoffComponentResult",
)


class ResultCategory(StrEnum):
    """Canonical payoff result categories (Section 33.3)."""

    SCALAR = "scalar"
    MONETARY = "monetary"
    QUANTITY = "quantity"
    PHYSICAL = "physical"
    ENTITLEMENT = "entitlement"
    POSITION = "position"
    SERVICE = "service"
    CONDITIONAL = "conditional"


class SignConvention(StrEnum):
    """Explicit contractual sign perspective preserved on every result component."""

    HOLDER_PERSPECTIVE = "holder_perspective"
    WRITER_PERSPECTIVE = "writer_perspective"
    RECEIVE_POSITIVE = "receive_positive"
    PAY_NEGATIVE = "pay_negative"
    UNSIGNED_MAGNITUDE = "unsigned_magnitude"


@dataclass(frozen=True, slots=True, kw_only=True)
class ConsumedObservationRecord:
    """Observation reference paired with the exact revision and status used during evaluation (Section 33.4)."""

    observation_reference: ObservationReference
    observation_revision: int | None = None
    observation_status: str | None = None
    source_snapshot_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.observation_reference, ObservationReference):
            raise TypeError("observation_reference must be an ObservationReference")
        if self.observation_revision is not None and (
            isinstance(self.observation_revision, bool)
            or not isinstance(self.observation_revision, int)
            or self.observation_revision < 0
        ):
            raise ValueError("observation_revision must be a non-negative int or None")
        if self.observation_status is not None:
            object.__setattr__(self, "observation_status", _text(self.observation_status, "observation_status"))
        if self.source_snapshot_id is not None:
            object.__setattr__(self, "source_snapshot_id", _text(self.source_snapshot_id, "source_snapshot_id"))


@dataclass(frozen=True, kw_only=True)
class PayoffComponentResult:
    """Base immutable component within a multi-component structured :class:`PayoffResult` (Section 33.2 & 33.4)."""

    component_id: str
    category: ResultCategory
    leg_id: str | None = None
    settlement_event_reference: str | None = None
    sign_convention: SignConvention = SignConvention.RECEIVE_POSITIVE
    currency: str | None = None
    unit: str | None = None
    observation_revisions: tuple[tuple[str, int], ...] = ()
    diagnostics: tuple[PayoffDiagnostic, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "component_id", _text(self.component_id, "component_id"))
        cat = self.category if isinstance(self.category, ResultCategory) else ResultCategory(str(self.category))
        object.__setattr__(self, "category", cat)
        if self.leg_id is not None:
            object.__setattr__(self, "leg_id", _text(self.leg_id, "leg_id"))
        if self.settlement_event_reference is not None:
            object.__setattr__(
                self, "settlement_event_reference", _text(self.settlement_event_reference, "settlement_event_reference")
            )
        sc = (
            self.sign_convention
            if isinstance(self.sign_convention, SignConvention)
            else SignConvention(str(self.sign_convention))
        )
        object.__setattr__(self, "sign_convention", sc)
        if self.currency is not None:
            object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        if self.unit is not None:
            object.__setattr__(self, "unit", _text(self.unit, "unit"))
        revs = tuple((_text(k, "obs_id"), int(v)) for k, v in self.observation_revisions)
        object.__setattr__(self, "observation_revisions", revs)
        object.__setattr__(self, "diagnostics", tuple(self.diagnostics))

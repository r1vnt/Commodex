"""Immutable core data types for observation state tracking (Section 35)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from .enums import (
    AcceptanceState,
    AvailabilityState,
    CompletenessState,
    ContractualEligibilityState,
    FinalityState,
    ProvenanceState,
    RevisionState,
)

__all__ = (
    "StateScope",
    "ObservationStateVector",
    "StateRequirementItem",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


class StateScope(StrEnum):
    """Granularity of an observation state record."""

    SINGLE_OBSERVATION = "single_observation"
    FIXING_SERIES = "fixing_series"
    OBSERVATION_PATH = "observation_path"
    INSTRUMENT_REQUIREMENTS = "instrument_requirements"


def _exact_decimal(value: Decimal | int | str, name: str) -> Decimal:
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


def _opt_date(value: date | None, name: str) -> date | None:
    if value is None:
        return None
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact civil date or None")
    return value


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


def _stable_fingerprint(payload: Mapping[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationStateVector:
    """Seven-dimensional orthogonal informational state of an observation or requirement (Section 35.1).

    This model tracks informational readiness only and never encodes instrument
    Lifecycle state.
    """

    availability: AvailabilityState | str
    acceptance: AcceptanceState | str = AcceptanceState.UNVALIDATED
    finality: FinalityState | str | None = None
    revision: RevisionState | str = RevisionState.ORIGINAL
    completeness: CompletenessState | str = CompletenessState.EMPTY
    provenance: ProvenanceState | str | None = None
    contractual_eligibility: ContractualEligibilityState | str = ContractualEligibilityState.UNRESOLVED

    def __post_init__(self) -> None:
        av = (
            self.availability
            if isinstance(self.availability, AvailabilityState)
            else AvailabilityState(str(self.availability))
        )
        acc = (
            self.acceptance
            if isinstance(self.acceptance, AcceptanceState)
            else AcceptanceState(str(self.acceptance))
        )
        fin = (
            None
            if self.finality is None
            else (
                self.finality
                if isinstance(self.finality, FinalityState)
                else FinalityState(str(self.finality))
            )
        )
        rev = (
            self.revision
            if isinstance(self.revision, RevisionState)
            else RevisionState(str(self.revision))
        )
        comp = (
            self.completeness
            if isinstance(self.completeness, CompletenessState)
            else CompletenessState(str(self.completeness))
        )
        prov = (
            None
            if self.provenance is None
            else (
                self.provenance
                if isinstance(self.provenance, ProvenanceState)
                else ProvenanceState(str(self.provenance))
            )
        )
        elig = (
            self.contractual_eligibility
            if isinstance(self.contractual_eligibility, ContractualEligibilityState)
            else ContractualEligibilityState(str(self.contractual_eligibility))
        )

        object.__setattr__(self, "availability", av)
        object.__setattr__(self, "acceptance", acc)
        object.__setattr__(self, "finality", fin)
        object.__setattr__(self, "revision", rev)
        object.__setattr__(self, "completeness", comp)
        object.__setattr__(self, "provenance", prov)
        object.__setattr__(self, "contractual_eligibility", elig)

    @property
    def is_available(self) -> bool:
        return self.availability is AvailabilityState.AVAILABLE

    @property
    def is_accepted(self) -> bool:
        return self.acceptance is AcceptanceState.ACCEPTED

    @property
    def is_final(self) -> bool:
        return self.finality is FinalityState.FINAL

    @property
    def is_eligible(self) -> bool:
        return self.contractual_eligibility is ContractualEligibilityState.ELIGIBLE

    @property
    def is_realised_provenance(self) -> bool:
        return self.provenance in (ProvenanceState.OBSERVED, ProvenanceState.DERIVED)

    @property
    def is_non_realised_provenance(self) -> bool:
        return self.provenance in (ProvenanceState.ESTIMATED, ProvenanceState.SIMULATED)

    @property
    def is_contractually_ready_provisional(self) -> bool:
        """True when available, accepted, eligible, non-superseded, and realised provenance."""
        return (
            self.availability is AvailabilityState.AVAILABLE
            and self.acceptance is AcceptanceState.ACCEPTED
            and self.contractual_eligibility is ContractualEligibilityState.ELIGIBLE
            and self.revision is not RevisionState.SUPERSEDED
            and self.is_realised_provenance
        )

    @property
    def is_contractually_ready_final(self) -> bool:
        """True when contractually ready and finality is strictly ``FINAL``."""
        return self.is_contractually_ready_provisional and self.finality is FinalityState.FINAL

    def to_dict(self) -> dict[str, str | None]:
        return {
            "availability": self.availability.value,
            "acceptance": self.acceptance.value,
            "finality": self.finality.value if self.finality is not None else None,
            "revision": self.revision.value,
            "completeness": self.completeness.value,
            "provenance": self.provenance.value if self.provenance is not None else None,
            "contractual_eligibility": self.contractual_eligibility.value,
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class StateRequirementItem:
    """Single required observation item participating in aggregate state evaluation."""

    requirement_id: str
    observable_reference: str
    state: ObservationStateVector
    observation_id: str | None = None
    reference_date: date | None = None
    due_at: datetime | None = None
    weight: Decimal = _ONE
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "requirement_id", _text(self.requirement_id, "requirement_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        if not isinstance(self.state, ObservationStateVector):
            raise TypeError("state must be an ObservationStateVector")
        object.__setattr__(self, "observation_id", _opt_text(self.observation_id, "observation_id"))
        object.__setattr__(self, "reference_date", _opt_date(self.reference_date, "reference_date"))
        object.__setattr__(self, "due_at", _opt_utc(self.due_at, "due_at"))
        w = _exact_decimal(self.weight, "weight")
        if w < _ZERO:
            raise ValueError("weight must be non-negative")
        object.__setattr__(self, "weight", w)
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

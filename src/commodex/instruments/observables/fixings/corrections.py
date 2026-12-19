"""Immutable fixing corrections and audit trail (Section 30.1)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal

from ...specifications.identifiers import _text
from ..enums import ObservationStatus
from .enums import FixingClassification
from .fixing_record import FixingRecord
from .fixing_series import FixingSeries
from .types import _exact_decimal, _req_utc

__all__ = (
    "FixingCorrection",
    "apply_fixing_correction",
    "get_corrected_fixings",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class FixingCorrection:
    """Immutable audit record documenting a retrospective correction to a prior fixing."""

    prior_record: FixingRecord
    corrected_record: FixingRecord
    value_delta: Decimal
    correction_reason: str
    corrected_at: datetime


def apply_fixing_correction(
    prior: FixingRecord,
    *,
    corrected_fixing_id: str,
    new_value: Decimal | int | str,
    corrected_at: datetime,
    reason: str,
) -> FixingCorrection:
    """Issue a corrected :class:`FixingRecord` superseding ``prior`` while preserving full lineage."""
    if not isinstance(prior, FixingRecord):
        raise TypeError("prior must be a FixingRecord")
    val = _exact_decimal(new_value, "new_value")
    ts = _req_utc(corrected_at, "corrected_at")
    why = _text(reason, "reason")

    meta = dict(prior.metadata)
    meta["correction_reason"] = why
    meta["prior_value"] = str(prior.value)

    corrected = replace(
        prior,
        fixing_id=corrected_fixing_id,
        value=val,
        classification=FixingClassification.CORRECTED,
        status=ObservationStatus.CORRECTED,
        published_at=ts,
        available_at=ts,
        revision=prior.revision + 1,
        supersedes_fixing_id=prior.fixing_id,
        metadata=meta,
    )
    return FixingCorrection(
        prior_record=prior,
        corrected_record=corrected,
        value_delta=val - prior.value,
        correction_reason=why,
        corrected_at=ts,
    )


def get_corrected_fixings(series: FixingSeries) -> tuple[FixingRecord, ...]:
    """Return all accepted :class:`FixingRecord` objects whose classification is CORRECTED."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    return tuple(
        entry.accepted_record
        for entry in series.entries
        if entry.is_accepted
        and entry.accepted_record is not None
        and entry.accepted_record.classification is FixingClassification.CORRECTED
    )

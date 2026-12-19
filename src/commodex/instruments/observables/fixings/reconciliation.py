"""Fixing series reconciliation against counterparty or external reference fixings (Section 30)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from ..types import ObservationKey
from .fixing_series import FixingSeries
from .types import _exact_decimal, _non_negative_decimal

__all__ = (
    "FixingReconciliationBreak",
    "FixingReconciliationReport",
    "reconcile_fixing_series",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class FixingReconciliationBreak:
    """Single discrepancy between internal resolved fixing and external/counterparty fixing."""

    requirement_id: str
    observation_key: ObservationKey
    internal_value: Decimal | None
    external_value: Decimal | None
    difference: Decimal | None
    reason: str


@dataclass(frozen=True, slots=True, kw_only=True)
class FixingReconciliationReport:
    """Immutable reconciliation report comparing a resolved :class:`FixingSeries` to external reference values."""

    series_id: str
    matched_count: int
    break_count: int
    breaks: tuple[FixingReconciliationBreak, ...]

    @property
    def is_reconciled(self) -> bool:
        return self.break_count == 0


def reconcile_fixing_series(
    series: FixingSeries,
    external_values_by_key: Mapping[ObservationKey, Decimal | int | str],
    *,
    tolerance: Decimal | int | str = _ZERO,
) -> FixingReconciliationReport:
    """Compare accepted fixings in ``series`` against externally supplied reference values by key."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    tol = _non_negative_decimal(tolerance, "tolerance")

    matched = 0
    breaks: list[FixingReconciliationBreak] = []

    for entry in series.entries:
        key = entry.requirement.observation_key
        has_int = entry.is_accepted and entry.accepted_record is not None
        has_ext = key in external_values_by_key

        if not has_int and not has_ext:
            continue
        if has_int and not has_ext:
            assert entry.accepted_record is not None
            breaks.append(
                FixingReconciliationBreak(
                    requirement_id=entry.requirement.requirement_id,
                    observation_key=key,
                    internal_value=entry.accepted_record.value,
                    external_value=None,
                    difference=None,
                    reason="missing_in_external",
                )
            )
            continue
        if not has_int and has_ext:
            ext_val = _exact_decimal(external_values_by_key[key], "external_value")
            breaks.append(
                FixingReconciliationBreak(
                    requirement_id=entry.requirement.requirement_id,
                    observation_key=key,
                    internal_value=None,
                    external_value=ext_val,
                    difference=None,
                    reason="missing_in_internal",
                )
            )
            continue

        assert entry.accepted_record is not None
        int_val = entry.accepted_record.value
        ext_val = _exact_decimal(external_values_by_key[key], "external_value")
        diff = int_val - ext_val
        if abs(diff) <= tol:
            matched += 1
        else:
            breaks.append(
                FixingReconciliationBreak(
                    requirement_id=entry.requirement.requirement_id,
                    observation_key=key,
                    internal_value=int_val,
                    external_value=ext_val,
                    difference=diff,
                    reason="value_mismatch",
                )
            )

    return FixingReconciliationReport(
        series_id=series.series_id,
        matched_count=matched,
        break_count=len(breaks),
        breaks=tuple(breaks),
    )

"""Cross-source and cross-archive historical series reconciliation (Section 41.1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from .types import HistoricalObservation, _exact_decimal_opt

__all__ = (
    "HistoricalReconciliationReport",
    "reconcile_historical_series",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class HistoricalReconciliationReport:
    """Reconciliation result comparing primary vs secondary historical observation series."""

    matched_keys: tuple[str, ...]
    mismatched_keys: tuple[str, ...]
    only_in_primary: tuple[str, ...]
    only_in_secondary: tuple[str, ...]
    max_abs_delta: Decimal | None
    tolerance: Decimal
    is_reconciled: bool


def reconcile_historical_series(
    primary: Sequence[HistoricalObservation],
    secondary: Sequence[HistoricalObservation],
    *,
    tolerance: Decimal | int | str = _ZERO,
) -> HistoricalReconciliationReport:
    """Reconcile ``primary`` against ``secondary`` within exact Decimal ``tolerance``."""
    tol = _exact_decimal_opt(tolerance, "tolerance")
    assert tol is not None
    if tol < _ZERO:
        raise ValueError("tolerance must be non-negative")

    p_map = {o.series_key: o for o in primary}
    s_map = {o.series_key: o for o in secondary}

    only_p = tuple(sorted(set(p_map) - set(s_map)))
    only_s = tuple(sorted(set(s_map) - set(p_map)))
    matched: list[str] = []
    mismatched: list[str] = []
    max_delta: Decimal | None = None

    for key in sorted(set(p_map) & set(s_map)):
        po = p_map[key]
        so = s_map[key]
        if po.unit != so.unit or po.currency != so.currency or po.value is None or so.value is None:
            if po.value is None and so.value is None and po.unit == so.unit and po.currency == so.currency:
                matched.append(key)
            else:
                mismatched.append(key)
            continue
        delta = abs(po.value - so.value)
        if max_delta is None or delta > max_delta:
            max_delta = delta
        if delta <= tol:
            matched.append(key)
        else:
            mismatched.append(key)

    return HistoricalReconciliationReport(
        matched_keys=tuple(matched),
        mismatched_keys=tuple(mismatched),
        only_in_primary=only_p,
        only_in_secondary=only_s,
        max_abs_delta=max_delta,
        tolerance=tol,
        is_reconciled=not (mismatched or only_p or only_s),
    )

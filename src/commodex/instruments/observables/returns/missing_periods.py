"""Missing-period handling for scheduled commodity return series (Section 15 — never forward-fills prices)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date

from .types import MissingPeriodPolicy, PricePoint, ReturnObservation, ReturnType

__all__ = (
    "detect_missing_dates",
    "compute_scheduled_returns",
)


def detect_missing_dates(
    expected_dates: Sequence[date],
    points: Sequence[PricePoint],
) -> tuple[date, ...]:
    """Return sorted expected schedule dates absent from ``points``."""
    available = {p.reference_date for p in points}
    missing = [d for d in sorted(set(expected_dates)) if d not in available]
    return tuple(missing)


def compute_scheduled_returns(
    observable_id: str,
    *,
    expected_dates: Sequence[date],
    points: Sequence[PricePoint],
    return_type: ReturnType | str,
    calculator: Callable[[PricePoint, PricePoint], ReturnObservation],
    policy: MissingPeriodPolicy | str = MissingPeriodPolicy.RAISE,
) -> tuple[ReturnObservation, ...]:
    """Compute returns across ``expected_dates`` under an explicit :class:`MissingPeriodPolicy`.

    - ``RAISE``: raises ``ValueError`` if any expected date is missing.
    - ``SKIP_PERIOD``: skips any period where either endpoint is missing (never spans gaps silently).
    - ``SPAN_GAP``: computes multi-day return between consecutive available scheduled points, recording ``gap_days``.
    - ``EMIT_MISSING``: emits explicit ``ReturnObservation(value=None, is_missing=True)`` placeholders.
    """
    sched = sorted(set(expected_dates))
    if len(sched) < 2:
        return ()
    pol = MissingPeriodPolicy(str(policy).strip().lower())
    rtype = ReturnType(str(return_type).strip().lower())
    by_date = {p.reference_date: p for p in points}

    missing_dates = [d for d in sched if d not in by_date]
    if missing_dates and pol is MissingPeriodPolicy.RAISE:
        raise ValueError(
            f"Missing observations on expected schedule dates for {observable_id!r}: "
            f"{[d.isoformat() for d in missing_dates]}"
        )

    results: list[ReturnObservation] = []

    if pol is MissingPeriodPolicy.SPAN_GAP:
        present = [(idx, d, by_date[d]) for idx, d in enumerate(sched) if d in by_date]
        for j in range(len(present) - 1):
            idx0, _, p0 = present[j]
            idx1, _, p1 = present[j + 1]
            obs = calculator(p0, p1)
            gap = idx1 - idx0 - 1
            if gap > 0:
                obs = ReturnObservation(
                    observable_id=obs.observable_id,
                    return_type=obs.return_type,
                    start_date=obs.start_date,
                    end_date=obs.end_date,
                    value=obs.value,
                    start_price=obs.start_price,
                    end_price=obs.end_price,
                    currency=obs.currency,
                    unit=obs.unit,
                    explicit_shift=obs.explicit_shift,
                    scale_reference=obs.scale_reference,
                    scale_label=obs.scale_label,
                    gap_days=gap,
                    metadata={**dict(obs.metadata), "spanned_missing_periods": gap},
                )
            results.append(obs)
        return tuple(results)

    for i in range(len(sched) - 1):
        d0, d1 = sched[i], sched[i + 1]
        p0 = by_date.get(d0)
        p1 = by_date.get(d1)
        if p0 is None or p1 is None:
            if pol is MissingPeriodPolicy.SKIP_PERIOD:
                continue
            results.append(
                ReturnObservation(
                    observable_id=observable_id,
                    return_type=rtype,
                    start_date=d0,
                    end_date=d1,
                    value=None,
                    is_missing=True,
                    gap_days=1,
                    metadata={"missing_endpoints": [d.isoformat() for d, p in ((d0, p0), (d1, p1)) if p is None]},
                )
            )
        else:
            results.append(calculator(p0, p1))

    return tuple(results)

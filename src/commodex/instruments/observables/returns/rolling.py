"""Rolling-window return calculations over periodic return sequences (Section 15)."""

from __future__ import annotations

from collections.abc import Sequence

from .cumulative import compute_cumulative_return
from .types import ReturnObservation, RollingReturnWindow

__all__ = (
    "RollingReturnWindow",
    "compute_rolling_returns",
)


def compute_rolling_returns(
    observations: Sequence[ReturnObservation],
    *,
    window_size: int,
    step: int = 1,
) -> tuple[RollingReturnWindow, ...]:
    """Compute rolling compounded/summed returns across sliding windows of ``window_size`` periods."""
    if isinstance(window_size, bool) or not isinstance(window_size, int) or window_size < 1:
        raise ValueError("window_size must be a positive integer")
    if isinstance(step, bool) or not isinstance(step, int) or step < 1:
        raise ValueError("step must be a positive integer")

    ordered = sorted(observations, key=lambda o: (o.start_date, o.end_date))
    if len(ordered) < window_size:
        return ()

    windows: list[RollingReturnWindow] = []
    for start_idx in range(0, len(ordered) - window_size + 1, step):
        chunk = ordered[start_idx : start_idx + window_size]
        cum = compute_cumulative_return(chunk)
        assert cum.value is not None
        windows.append(
            RollingReturnWindow(
                observable_id=cum.observable_id,
                return_type=chunk[0].return_type,
                window_start=chunk[0].start_date,
                window_end=chunk[-1].end_date,
                window_size=window_size,
                value=cum.value,
                period_count=len(chunk),
                metadata={"source_return_type": chunk[0].return_type.value},
            )
        )
    return tuple(windows)

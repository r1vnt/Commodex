"""OHLC (Open, High, Low, Close) bar construction from intraday samples (Section 29.1 & 29.2).

An OHLC bar constructed from intraday samples carries ``is_official_exchange_price=False``
unless an explicit ``official_definition_reference`` confirms official exchange methodology.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from ..enums import ObservationOrigin
from ..types import ObservationWindow
from .sampling_windows import select_window_samples
from .types import (
    DuplicateTimestampPolicy,
    EmptyWindowPolicy,
    IntervalBoundaryMode,
    SampleInput,
    SamplingLineage,
    SamplingMethodKind,
)

__all__ = (
    "SampledOHLC",
    "sample_ohlc",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SampledOHLC:
    """Immutable OHLC summary constructed from eligible observations in a sampling window."""

    sample_id: str
    window: ObservationWindow
    open: Decimal | None
    high: Decimal | None
    low: Decimal | None
    close: Decimal | None
    unit: str | None
    open_timestamp: datetime | None = None
    close_timestamp: datetime | None = None
    is_empty: bool = False
    lineage: SamplingLineage
    origin: ObservationOrigin = ObservationOrigin.CALCULATED

    @property
    def is_official_exchange_close(self) -> bool:
        """True ONLY when backed by an explicit official exchange closing-price definition."""
        return self.lineage.is_official_exchange_price


def sample_ohlc(
    samples: Sequence[SampleInput],
    *,
    sample_id: str,
    window: ObservationWindow,
    boundary_mode: IntervalBoundaryMode = IntervalBoundaryMode.LEFT_CLOSED_RIGHT_OPEN,
    duplicate_policy: DuplicateTimestampPolicy = DuplicateTimestampPolicy.KEEP_ALL,
    min_sample_count: int = 1,
    empty_policy: EmptyWindowPolicy = EmptyWindowPolicy.RETURN_EMPTY,
    is_partial_window: bool = False,
    official_definition_reference: str | None = None,
) -> SampledOHLC:
    """Construct an OHLC bar from eligible samples inside ``window`` with explicit lineage."""
    eligible = select_window_samples(
        samples,
        window=window,
        boundary_mode=boundary_mode,
        duplicate_policy=duplicate_policy,
    )
    lineage = SamplingLineage(
        sampling_method=SamplingMethodKind.OHLC,
        boundary_mode=boundary_mode,
        source_observation_ids=tuple(s.observation_id for s in eligible),
        sample_count=len(eligible),
        min_sample_count=min_sample_count,
        duplicate_policy=duplicate_policy,
        window=window,
        is_partial_window=is_partial_window,
        official_definition_reference=official_definition_reference,
    )
    if len(eligible) < max(1, min_sample_count):
        if empty_policy is EmptyWindowPolicy.RAISE:
            raise ValueError(f"Insufficient samples for OHLC ({len(eligible)} < {max(1, min_sample_count)})")
        return SampledOHLC(
            sample_id=sample_id,
            window=window,
            open=None,
            high=None,
            low=None,
            close=None,
            unit=eligible[0].unit if eligible else None,
            is_empty=True,
            lineage=lineage,
        )

    values = [s.value for s in eligible]
    return SampledOHLC(
        sample_id=sample_id,
        window=window,
        open=eligible[0].value,
        high=max(values),
        low=min(values),
        close=eligible[-1].value,
        unit=eligible[0].unit,
        open_timestamp=eligible[0].timestamp,
        close_timestamp=eligible[-1].timestamp,
        is_empty=False,
        lineage=lineage,
    )

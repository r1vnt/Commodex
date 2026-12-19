"""Immutable historical path state separating realised observations from future continuations (Section 31.1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from ..types import _req_utc

__all__ = (
    "HistoricalPathState",
    "build_historical_path_state",
    "extend_historical_path_state",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class HistoricalPathState:
    """Sufficient summary of realised path observations up to ``as_of`` (never mutated in place)."""

    path_key: str
    as_of: datetime
    observation_count: int
    running_sum: Decimal
    running_weight_sum: Decimal
    running_max: Decimal
    running_min: Decimal
    last_value: Decimal
    is_realised: bool = True
    source_snapshot_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        object.__setattr__(self, "as_of", _req_utc(self.as_of, "as_of"))
        if isinstance(self.observation_count, bool) or not isinstance(self.observation_count, int) or self.observation_count < 1:
            raise ValueError("observation_count must be an int >= 1")
        for attr in ("running_sum", "running_weight_sum", "running_max", "running_min", "last_value"):
            object.__setattr__(self, attr, _exact_decimal(getattr(self, attr), attr))
        if self.running_weight_sum <= Decimal("0"):
            raise ValueError("running_weight_sum must be > 0")
        if self.running_min > self.running_max:
            raise ValueError("running_min cannot exceed running_max")
        if self.source_snapshot_id is not None:
            object.__setattr__(self, "source_snapshot_id", _text(self.source_snapshot_id, "source_snapshot_id"))

    @property
    def running_average(self) -> Decimal:
        return self.running_sum / self.running_weight_sum


def build_historical_path_state(
    *,
    path_key: str,
    values: Sequence[Decimal],
    as_of: datetime,
    weights: Sequence[Decimal] | None = None,
    is_realised: bool = True,
    source_snapshot_id: str | None = None,
) -> HistoricalPathState:
    """Construct an immutable :class:`HistoricalPathState` from an observed sequence."""
    vs = [_exact_decimal(v, "path_value") for v in values]
    if not vs:
        raise ValueError("Cannot build HistoricalPathState from an empty sequence")
    if weights is not None:
        ws = [_exact_decimal(w, "weight") for w in weights]
        if len(ws) != len(vs):
            raise ValueError("weights length must match values length")
    else:
        ws = [Decimal("1")] * len(vs)

    w_sum = sum((v * w for v, w in zip(vs, ws, strict=True)), Decimal("0"))
    w_tot = sum(ws, Decimal("0"))
    return HistoricalPathState(
        path_key=path_key,
        as_of=as_of,
        observation_count=len(vs),
        running_sum=w_sum,
        running_weight_sum=w_tot,
        running_max=max(vs),
        running_min=min(vs),
        last_value=vs[-1],
        is_realised=is_realised,
        source_snapshot_id=source_snapshot_id,
    )


def extend_historical_path_state(
    prior: HistoricalPathState,
    new_values: Sequence[Decimal],
    *,
    as_of: datetime,
    new_weights: Sequence[Decimal] | None = None,
    is_realised: bool | None = None,
) -> HistoricalPathState:
    """Pure functional transition extending ``prior`` with ``new_values`` without mutating ``prior``."""
    vs = [_exact_decimal(v, "path_value") for v in new_values]
    if not vs:
        return prior
    if new_weights is not None:
        ws = [_exact_decimal(w, "weight") for w in new_weights]
        if len(ws) != len(vs):
            raise ValueError("new_weights length must match new_values length")
    else:
        ws = [Decimal("1")] * len(vs)

    add_sum = sum((v * w for v, w in zip(vs, ws, strict=True)), Decimal("0"))
    add_w = sum(ws, Decimal("0"))
    realised_flag = prior.is_realised if is_realised is None else (prior.is_realised and is_realised)
    return HistoricalPathState(
        path_key=prior.path_key,
        as_of=as_of,
        observation_count=prior.observation_count + len(vs),
        running_sum=prior.running_sum + add_sum,
        running_weight_sum=prior.running_weight_sum + add_w,
        running_max=max(prior.running_max, max(vs)),
        running_min=min(prior.running_min, min(vs)),
        last_value=vs[-1],
        is_realised=realised_flag,
        source_snapshot_id=prior.source_snapshot_id if realised_flag else None,
    )

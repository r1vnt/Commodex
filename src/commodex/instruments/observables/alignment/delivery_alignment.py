"""Physical delivery-period observation alignment (Section 38.1 & 38.3)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from .types import (
    AlignableObservation,
    AlignmentMatch,
    AlignmentMethod,
    AlignmentResult,
    AlignmentStatus,
    _build_diagnostics,
    _req_utc,
)

__all__ = (
    "DeliveryPeriodKey",
    "align_by_delivery_period",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryPeriodKey:
    """Explicit physical delivery period ``[start_utc, end_utc)``."""

    start_utc: datetime
    end_utc: datetime
    label: str | None = None

    def __post_init__(self) -> None:
        s = _req_utc(self.start_utc, "start_utc")
        e = _req_utc(self.end_utc, "end_utc")
        if e <= s:
            raise ValueError("end_utc must be strictly after start_utc")
        object.__setattr__(self, "start_utc", s)
        object.__setattr__(self, "end_utc", e)
        if self.label is not None:
            object.__setattr__(self, "label", _text(self.label, "label"))

    @property
    def key(self) -> str:
        return self.label or f"{self.start_utc.isoformat()}..{self.end_utc.isoformat()}"


def align_by_delivery_period(
    target_periods: Sequence[DeliveryPeriodKey],
    observations: Sequence[AlignableObservation],
    *,
    as_of: datetime | UTCTimestamp | None = None,
) -> AlignmentResult:
    """Align observations matching each physical delivery period ``[start_utc, end_utc)`` (Section 38.3)."""
    cutoff = _req_utc(as_of, "as_of") if as_of is not None else None
    obs_seq = tuple(observations)
    for o in obs_seq:
        if not isinstance(o, AlignableObservation):
            raise TypeError("All observations must be AlignableObservation instances")

    matches: list[AlignmentMatch] = []
    unmatched: list[str] = []

    for period in target_periods:
        if not isinstance(period, DeliveryPeriodKey):
            raise TypeError("All target_periods must be DeliveryPeriodKey instances")
        cands = [
            o
            for o in obs_seq
            if o.delivery_start == period.start_utc and o.delivery_end == period.end_utc
        ]
        if not cands:
            matches.append(
                AlignmentMatch(
                    target_key=period.key,
                    target_timestamp=period.start_utc,
                    status=AlignmentStatus.UNMATCHED,
                    method=AlignmentMethod.DELIVERY_PERIOD,
                    reason="No observation matching delivery period bounds",
                )
            )
            unmatched.append(period.key)
            continue

        eligible = [o for o in cands if cutoff is None or o.knowledge_time <= cutoff]
        if not eligible:
            matches.append(
                AlignmentMatch(
                    target_key=period.key,
                    target_timestamp=period.start_utc,
                    status=AlignmentStatus.EXCLUDED_LOOKAHEAD,
                    method=AlignmentMethod.DELIVERY_PERIOD,
                    reason="Delivery-period observation became available after as_of cutoff",
                )
            )
            unmatched.append(period.key)
            continue

        chosen = max(eligible, key=lambda o: (o.knowledge_time, o.observed_at, o.observation_id))
        matches.append(
            AlignmentMatch(
                target_key=period.key,
                target_timestamp=period.start_utc,
                matched_observation=chosen,
                status=AlignmentStatus.MATCHED,
                method=AlignmentMethod.DELIVERY_PERIOD,
                overlap_ratio=Decimal("1"),
                reason="Exact delivery-period match",
            )
        )

    m_tuple = tuple(matches)
    return AlignmentResult(
        method=AlignmentMethod.DELIVERY_PERIOD,
        as_of=cutoff,
        matches=m_tuple,
        unmatched_target_keys=tuple(unmatched),
        diagnostics=_build_diagnostics(AlignmentMethod.DELIVERY_PERIOD, m_tuple),
    )

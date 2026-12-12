"""Versioned, explicitly scoped operational windows for physical commodities."""

from dataclasses import dataclass, field, replace
from datetime import date

from ..periods.arithmetic import derive_period
from ..periods.exceptions import HistoricalPeriodCoverageError, IncompatiblePeriodError
from ..periods.registry import visible
from ..periods.types import record_metadata, text
from ..types import IntervalSet, TimeInterval
from .common import DeliveryConvention, resolve_physical_period


@dataclass(frozen=True, slots=True)
class PhysicalWindow:
    window_id: str
    kind: str
    scope_id: str
    tenor: object
    convention: DeliveryConvention
    exclusions: IntervalSet = field(default_factory=IntervalSet)
    version: str = "1"
    effective_from: date = date.min
    effective_to: date | None = None
    published_at: object | None = None
    recorded_at: object | None = None
    is_projected: bool = False
    provenance: tuple = ()

    def __post_init__(self):
        for key in ("window_id", "kind", "scope_id"):
            text(getattr(self, key))
        record_metadata(self)
        if not isinstance(self.convention, DeliveryConvention) or not isinstance(
            self.exclusions, IntervalSet
        ):
            raise TypeError("Window needs an explicit convention and exclusion set.")
        if any(not isinstance(interval, TimeInterval) for interval in self.exclusions):
            raise TypeError("Physical exclusions must be absolute timestamp intervals.")
        if type(self.is_projected) is not bool:
            raise TypeError("Projection status must be bool.")


def resolve_window(window, *, context, scope_id, kinds):
    if window.scope_id != scope_id or window.kind not in kinds:
        raise IncompatiblePeriodError(
            "Physical window scope or operation does not match."
        )
    if not visible(window, context.as_of):
        raise HistoricalPeriodCoverageError(
            "Window definition was unavailable at the decision timestamp."
        )
    if window.is_projected and not context.allow_projected:
        raise HistoricalPeriodCoverageError(
            "Projected operational window requires permission."
        )
    if context.strict:
        from ..lifecycle.event_graphs import _verified_sources

        if not _verified_sources(window.provenance, context.as_of):
            raise HistoricalPeriodCoverageError(
                "Strict operation requires verified window provenance."
            )
    period = resolve_physical_period(window.tenor, window.convention, context=context)
    from ..periods.profiles import operational_day

    first = operational_day(period.start, period.profile)
    from datetime import timedelta

    last = (
        operational_day(period.end - timedelta(microseconds=1), period.profile)
        if period.end > period.start
        else first
    )
    if (
        first < window.effective_from
        or window.effective_to is not None
        and last >= window.effective_to
    ):
        raise HistoricalPeriodCoverageError(
            "Operational window lies outside its effective coverage."
        )
    result = derive_period(
        period,
        period.start,
        period.end,
        period.eligible_intervals.difference(window.exclusions),
        operation=window.kind,
    )
    from ..lifecycle.types import content_hash

    identity = content_hash(
        (window.scope_id, window.window_id, window.version, result.period_id)
    )
    return replace(
        result,
        period_id=f"{window.window_id}:{identity[:24]}",
        is_projected=result.is_projected or window.is_projected,
        provenance=result.provenance + window.provenance,
        trace=result.trace
        + (("physical_window", window.window_id, window.version, window.scope_id),),
    )

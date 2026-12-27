"""Reported production for production-linked legs.

A production-linked period stays unresolved until its actual output is
supplied. Contracted and forecast volumes are recorded but never used: they
are not actual volume, and a forecast that happens to be the only figure
for a period leaves the period unresolved.

Reports can be revised. :func:`production_volumes` takes, for each period,
the latest actual report known at the stated cutoff, and returns them keyed
for ``LegInputs.volumes``. Earlier revisions stay listed as superseded, so
the result can be audited.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType

from ..exceptions import InvalidSwapQuantityError
from ..legs.base import volume_key
from ..types import _decimal

__all__ = ["ProductionKind", "ProductionReport", "ProductionVolumes", "production_volumes"]


class ProductionKind(StrEnum):
    ACTUAL = "actual"  # metered or reported output: the only kind a leg settles on
    FORECAST = "forecast"
    CONTRACTED = "contracted"


@dataclass(frozen=True, slots=True, kw_only=True)
class ProductionReport:
    """Output reported under ``production_key`` for the period ``[period_start, period_end]``."""

    report_id: str
    production_key: str
    period_start: date
    period_end: date
    quantity: Decimal
    unit: str
    reported_at: datetime
    kind: ProductionKind = ProductionKind.ACTUAL
    revision: int = 0
    source: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "kind", ProductionKind(self.kind))
        if not self.report_id or not self.production_key or not self.unit:
            raise InvalidSwapQuantityError("A production report has an id, a production key and a unit")
        for name in ("period_start", "period_end"):
            if type(getattr(self, name)) is not date:
                raise InvalidSwapQuantityError(f"{name} must be a date")
        if self.period_end < self.period_start:
            raise InvalidSwapQuantityError(f"Report {self.report_id} ends before it starts")
        object.__setattr__(self, "quantity", _decimal(self.quantity, "quantity", InvalidSwapQuantityError))
        if self.quantity < 0:
            raise InvalidSwapQuantityError("Reported production is never negative")
        if not isinstance(self.reported_at, datetime) or self.reported_at.tzinfo is None:
            raise InvalidSwapQuantityError("reported_at is a time-zone-aware datetime")
        if isinstance(self.revision, bool) or not isinstance(self.revision, int) or self.revision < 0:
            raise InvalidSwapQuantityError("revision is a whole number, zero or more")

    @property
    def key(self) -> str:
        return volume_key(self.production_key, self.period_start, self.period_end)


@dataclass(frozen=True, slots=True, kw_only=True)
class ProductionVolumes:
    """The volumes to settle on, and the reports set aside."""

    volumes: Mapping[str, Decimal] = field(default_factory=dict)  # for LegInputs.volumes
    used: tuple[ProductionReport, ...] = ()
    superseded: tuple[ProductionReport, ...] = ()
    not_actual: tuple[ProductionReport, ...] = ()  # forecasts and contracted volumes: never settled on
    after_cutoff: tuple[ProductionReport, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "volumes", MappingProxyType(dict(self.volumes)))


def production_volumes(reports: Iterable[ProductionReport], *, unit: str, as_of: datetime | None = None,
                       production_key: str | None = None) -> ProductionVolumes:
    """The latest actual report for each period known at ``as_of``, keyed for ``LegInputs.volumes``.

    Every report must be in ``unit``; a different unit is refused rather than
    converted. Two reports with the same period and revision are refused as
    conflicting.
    """
    if as_of is not None and as_of.tzinfo is None:
        raise InvalidSwapQuantityError("as_of is a time-zone-aware datetime")
    reports = [r for r in reports if production_key is None or r.production_key == production_key]
    latest: dict[str, ProductionReport] = {}
    superseded, not_actual, after = [], [], []
    for report in sorted(reports, key=lambda r: (r.key, r.revision, r.reported_at)):
        if report.unit != unit:
            raise InvalidSwapQuantityError(f"Report {report.report_id} is in {report.unit}, not {unit}")
        if as_of is not None and report.reported_at > as_of:
            after.append(report)
            continue
        if report.kind is not ProductionKind.ACTUAL:
            not_actual.append(report)
            continue
        current = latest.get(report.key)
        if current is not None:
            if current.revision == report.revision:
                raise InvalidSwapQuantityError(
                    f"Reports {current.report_id} and {report.report_id} give revision {report.revision} of "
                    f"{report.key}")
            superseded.append(current)
        latest[report.key] = report
    return ProductionVolumes(volumes={k: r.quantity for k, r in sorted(latest.items())},
                             used=tuple(latest[k] for k in sorted(latest)), superseded=tuple(superseded),
                             not_actual=tuple(not_actual), after_cutoff=tuple(after))

"""Where every value of a continuous series came from.

Each value keeps its source contracts, raw prices (with version and
publication time), weights and the adjustment applied to each. A build
keeps the definition version, the information cutoff and a fingerprint of
its values, so a backward-adjusted series rebuilt after a later roll can be
compared with the earlier build to see exactly which history was rewritten.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ...base.support.fingerprints import domain_digest

__all__ = ["BuildLineage", "Revision", "SeriesValue", "ValueComponent", "ValueStatus", "compare_builds"]


class ValueStatus(StrEnum):
    RESOLVED = "resolved"
    UNRESOLVED = "unresolved"  # an input or an adjustment it depends on is missing


@dataclass(frozen=True, slots=True, kw_only=True)
class ValueComponent:
    instrument_id: str
    weight: Decimal
    raw_price: Decimal | None
    price_version: int | None
    published_at: datetime | None
    segment: int  # which contract segment of the series (constant maturity: -1)
    addend: Decimal = Decimal(0)
    factor: Decimal = Decimal(1)

    @property
    def adjusted_price(self) -> Decimal | None:
        return None if self.raw_price is None else self.raw_price * self.factor + self.addend


@dataclass(frozen=True, slots=True, kw_only=True)
class SeriesValue:
    day: date
    value: Decimal | None
    status: ValueStatus
    components: tuple[ValueComponent, ...]
    selection_reason: str = ""
    reasons: tuple[str, ...] = ()  # why unresolved
    roll_index: int | None = None  # set on the day a roll is measured

    @property
    def raw_value(self) -> Decimal | None:
        """The unadjusted weighted price."""
        if any(c.raw_price is None for c in self.components):
            return None
        return sum((c.weight * c.raw_price for c in self.components), Decimal(0))

    @property
    def contracts(self) -> tuple[str, ...]:
        return tuple(c.instrument_id for c in self.components)


@dataclass(frozen=True, slots=True, kw_only=True)
class BuildLineage:
    definition_key: str  # series id @ version
    strategy_reference: str
    known_at: datetime  # the information cutoff
    built_at: datetime
    first_day: date
    last_day: date
    fingerprint: str
    untimed_lifecycles: tuple[str, ...] = ()  # contracts whose lifecycle has no recording time; used as given


def fingerprint_values(definition_key: str, values: tuple[SeriesValue, ...]) -> str:
    rows = [[v.day.isoformat(), None if v.value is None else str(v.value), v.status.value,
             [[c.instrument_id, str(c.weight), None if c.raw_price is None else str(c.raw_price),
               c.price_version, str(c.addend), str(c.factor)] for c in v.components]] for v in values]
    text = json.dumps({"definition": definition_key, "values": rows}, separators=(",", ":"), sort_keys=True)
    return domain_digest("futures", "continuous_series", "1", text)


@dataclass(frozen=True, slots=True, kw_only=True)
class Revision:
    day: date
    before: Decimal | None
    after: Decimal | None
    reason: str  # "adjustment", "price revision", "contract change", "status"


def compare_builds(earlier, later) -> tuple[Revision, ...]:
    """Values of ``earlier`` that ``later`` changed, oldest first. Days only in ``later`` are appended history."""
    if earlier.definition.series_id != later.definition.series_id:
        raise ValueError("Compare builds of one series")
    newer = {v.day: v for v in later.values}
    out = []
    for old in earlier.values:
        new = newer.get(old.day)
        if new is None or new.value == old.value and new.status is old.status:
            continue
        if new.contracts != old.contracts:
            reason = "contract change"
        elif [c.raw_price for c in new.components] != [c.raw_price for c in old.components]:
            reason = "price revision"
        elif new.status is not old.status:
            reason = "status"
        else:
            reason = "adjustment"
        out.append(Revision(day=old.day, before=old.value, after=new.value, reason=reason))
    return tuple(out)

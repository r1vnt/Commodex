"""Time-dependent conversion schedules and historical as-of assay catalogues."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
import math
from typing import Any
import pint

from commodex.core.units.exceptions import MissingReferenceConditionsError
from commodex.core.units.precision import pad_ieee754_decimal
from commodex.core.units.registry import get_active_registry, parse_unit, validate_registry_quantity


def _coerce_date(value: date | datetime | str | None, *, label: str = "as_of") -> date:
    if value is None:
        raise MissingReferenceConditionsError(f"{label} is required for temporal or historical lookup.")
    if isinstance(value, datetime):
        return value.date()
    if type(value) is date:
        return value
    if isinstance(value, str):
        cleaned = value.strip()
        return datetime.fromisoformat(cleaned).date() if "T" in cleaned else date.fromisoformat(cleaned)
    raise TypeError(f"{label} must be a date, datetime, or ISO-8601 string, got {type(value).__name__}.")


@dataclass(frozen=True, slots=True)
class TimedConversionEntry:
    """Validity-bounded conversion factor or assay specification."""

    valid_from: date
    valid_to: date | None
    value: Decimal | float | int | Any
    source: str | None = None

    def __init__(
        self,
        valid_from: date | datetime | str,
        valid_to: date | datetime | str | None,
        value: Decimal | float | int | Any,
        *,
        source: str | None = None,
    ) -> None:
        start = _coerce_date(valid_from, label="valid_from")
        end = _coerce_date(valid_to, label="valid_to") if valid_to is not None else None
        if end is not None and start > end:
            raise ValueError(f"Invalid temporal interval: valid_from ({start}) > valid_to ({end}).")
        if isinstance(value, bool):
            raise TypeError("TimedConversionEntry value cannot be a boolean.")
        if isinstance(value, (int, float)):
            if not math.isfinite(float(value)) or float(value) <= 0:
                raise ValueError("Scalar temporal conversion factor must be finite and strictly positive.")
            norm_val: Any = Decimal(str(value))
        elif isinstance(value, Decimal):
            if not value.is_finite() or value <= 0:
                raise ValueError("Scalar temporal conversion factor must be finite and strictly positive.")
            norm_val = value
        else:
            norm_val = value
        object.__setattr__(self, "valid_from", start)
        object.__setattr__(self, "valid_to", end)
        object.__setattr__(self, "value", norm_val)
        object.__setattr__(self, "source", source)

    def contains(self, when: date) -> bool:
        if when < self.valid_from:
            return False
        return self.valid_to is None or when <= self.valid_to


class TemporalConversionSchedule:
    """Schedule of validity-bounded scalar factors or commodity assays over time."""

    def __init__(
        self,
        entries: Iterable[TimedConversionEntry],
        *,
        source_unit: str | pint.Unit | None = None,
        target_unit: str | pint.Unit | None = None,
        mode: str = "step",
        name: str | None = None,
    ) -> None:
        if mode not in {"step", "linear"}:
            raise ValueError("TemporalConversionSchedule mode must be 'step' or 'linear'.")
        sorted_entries = tuple(sorted(entries, key=lambda e: e.valid_from))
        if not sorted_entries:
            raise ValueError("TemporalConversionSchedule requires at least one TimedConversionEntry.")
        for prev, curr in zip(sorted_entries, sorted_entries[1:]):
            if prev.valid_to is None or curr.valid_from <= prev.valid_to:
                raise ValueError(
                    f"Overlapping temporal schedule intervals: [{prev.valid_from}, {prev.valid_to}] and [{curr.valid_from}, {curr.valid_to}]."
                )
        if mode == "linear" and not all(isinstance(e.value, Decimal) for e in sorted_entries):
            raise TypeError("mode='linear' requires numeric conversion factors on every entry.")
        self._entries = sorted_entries
        self.source_unit = source_unit
        self.target_unit = target_unit
        self.mode = mode
        self.name = name

    @property
    def entries(self) -> tuple[TimedConversionEntry, ...]:
        return self._entries

    def resolve(self, *, as_of: date | datetime | str | None) -> Any:
        """Resolve the factor or assay valid on ``as_of``."""
        when = _coerce_date(as_of, label="as_of")
        for entry in self._entries:
            if entry.contains(when):
                return entry.value
        if self.mode == "linear":
            for left, right in zip(self._entries, self._entries[1:]):
                assert left.valid_to is not None
                if left.valid_to < when < right.valid_from:
                    span = Decimal((right.valid_from - left.valid_to).days)
                    elapsed = Decimal((when - left.valid_to).days)
                    weight = elapsed / span
                    return pad_ieee754_decimal(left.value + weight * (right.value - left.value))
        raise MissingReferenceConditionsError(
            f"No temporal conversion entry covers as_of={when.isoformat()}."
        )


def convert_at(
    quantity: Any,
    target_unit: str | pint.Unit,
    *,
    schedule: TemporalConversionSchedule,
    as_of: date | datetime | str | None,
    **options: Any,
) -> Any:
    """Convert ``quantity`` as of a contractual date using a ``TemporalConversionSchedule``."""
    from commodex.core.units.conversions import convert

    if not isinstance(schedule, TemporalConversionSchedule):
        raise TypeError("schedule must be a TemporalConversionSchedule.")
    resolved = schedule.resolve(as_of=as_of)
    if isinstance(resolved, Decimal):
        reg = get_active_registry()
        if not isinstance(quantity, pint.Quantity):
            raise TypeError("Scalar factor schedule requires a pint.Quantity input.")
        validate_registry_quantity(quantity, registry=reg)
        src_u = parse_unit(schedule.source_unit, registry=reg) if schedule.source_unit is not None else quantity.units
        dst_u = parse_unit(target_unit, registry=reg)
        if schedule.target_unit is not None:
            sched_dst = parse_unit(schedule.target_unit, registry=reg)
            in_base = quantity.to(src_u)
            scaled_mag = in_base.magnitude * (resolved if isinstance(in_base.magnitude, Decimal) else float(resolved))
            return reg.Quantity(scaled_mag, sched_dst).to(dst_u)
        scaled_mag = quantity.to(src_u).magnitude * (resolved if isinstance(quantity.magnitude, Decimal) else float(resolved))
        return reg.Quantity(scaled_mag, dst_u)
    return convert(quantity, target_unit, assay=resolved, **options)


@dataclass(frozen=True, slots=True)
class HistoricalAssayEntry:
    """Single dated revision of a benchmark or field assay."""

    identifier: str
    valid_from: date
    valid_to: date | None
    assay: Any
    source: str
    version: str | None = None

    def __init__(
        self,
        identifier: str,
        valid_from: date | datetime | str,
        valid_to: date | datetime | str | None,
        assay: Any,
        *,
        source: str = "historical_catalog",
        version: str | None = None,
    ) -> None:
        if not identifier or not identifier.strip():
            raise ValueError("identifier must be non-empty.")
        start = _coerce_date(valid_from, label="valid_from")
        end = _coerce_date(valid_to, label="valid_to") if valid_to is not None else None
        if end is not None and start > end:
            raise ValueError(f"Invalid historical assay interval: {start} > {end}.")
        object.__setattr__(self, "identifier", identifier.strip())
        object.__setattr__(self, "valid_from", start)
        object.__setattr__(self, "valid_to", end)
        object.__setattr__(self, "assay", assay)
        object.__setattr__(self, "source", source)
        object.__setattr__(self, "version", version)

    def contains(self, when: date) -> bool:
        return when >= self.valid_from and (self.valid_to is None or when <= self.valid_to)


class HistoricalAssayCatalog:
    """Multi-vintage assay history supporting point-in-time ``as_of`` resolution."""

    def __init__(self, entries: Iterable[HistoricalAssayEntry] = ()) -> None:
        self._by_id: dict[str, list[HistoricalAssayEntry]] = {}
        for entry in entries:
            self.register(entry)

    def register(self, entry: HistoricalAssayEntry) -> None:
        if not isinstance(entry, HistoricalAssayEntry):
            raise TypeError("Expected HistoricalAssayEntry.")
        bucket = self._by_id.setdefault(entry.identifier, [])
        for existing in bucket:
            overlap = (
                (existing.valid_to is None or entry.valid_from <= existing.valid_to)
                and (entry.valid_to is None or existing.valid_from <= entry.valid_to)
            )
            if overlap:
                raise ValueError(
                    f"Overlapping historical assay vintages for {entry.identifier!r}: "
                    f"[{existing.valid_from}, {existing.valid_to}] vs [{entry.valid_from}, {entry.valid_to}]."
                )
        bucket.append(entry)
        bucket.sort(key=lambda e: e.valid_from)

    def resolve_entry(self, identifier: str, *, as_of: date | datetime | str | None) -> HistoricalAssayEntry:
        when = _coerce_date(as_of, label="as_of")
        vintages = self._by_id.get(identifier)
        if not vintages:
            raise KeyError(f"Unknown historical assay identifier: {identifier!r}.")
        for entry in vintages:
            if entry.contains(when):
                return entry
        raise MissingReferenceConditionsError(
            f"No historical assay revision for {identifier!r} covers as_of={when.isoformat()}."
        )

    def resolve_assay(self, identifier: str, *, as_of: date | datetime | str | None) -> Any:
        return self.resolve_entry(identifier, as_of=as_of).assay

    def vintages(self, identifier: str) -> tuple[HistoricalAssayEntry, ...]:
        if identifier not in self._by_id:
            raise KeyError(f"Unknown historical assay identifier: {identifier!r}.")
        return tuple(self._by_id[identifier])


def _build_default_historical_catalog() -> HistoricalAssayCatalog:
    from commodex.core.units.assays.energy.coal import CoalAssay
    from commodex.core.units.assays.energy.natural_gas import GasAssay
    from commodex.core.units.assays.energy.petroleum import CrudeAssay

    return HistoricalAssayCatalog((
        HistoricalAssayEntry(
            "CrudeAssay.brent",
            "2010-01-01",
            "2017-12-31",
            CrudeAssay(name="Brent Blend (BFOE 2010-2017)", api_gravity=38.0, sulfur_percentage=0.38),
            source="North Sea BFOE historical assay schedule",
            version="2010.1",
        ),
        HistoricalAssayEntry(
            "CrudeAssay.brent",
            "2018-01-01",
            "2023-05-31",
            CrudeAssay(name="Brent Blend (BFOET 2018-2023)", api_gravity=38.1, sulfur_percentage=0.39),
            source="North Sea BFOET historical assay schedule",
            version="2018.1",
        ),
        HistoricalAssayEntry(
            "CrudeAssay.brent",
            "2023-06-01",
            None,
            CrudeAssay.brent(),
            source="Dated Brent basket including WTI Midland",
            version="2023.2",
        ),
        HistoricalAssayEntry(
            "CoalAssay.api2",
            "2015-01-01",
            None,
            CoalAssay.api2_cif_ara(),
            source="ICE API2 CIF ARA 6000 kcal/kg NAR specification",
            version="2015.1",
        ),
        HistoricalAssayEntry(
            "GasAssay.henry_hub",
            "2010-01-01",
            None,
            GasAssay.henry_hub(),
            source="NYMEX Henry Hub pipeline quality specification",
            version="2010.1",
        ),
    ))


DEFAULT_HISTORICAL_ASSAY_CATALOG = _build_default_historical_catalog()


def historical_assay(
    identifier: str,
    *,
    as_of: date | datetime | str | None,
    catalog: HistoricalAssayCatalog = DEFAULT_HISTORICAL_ASSAY_CATALOG,
) -> Any:
    """Look up the active commodity assay revision for ``identifier`` as of ``as_of``."""
    return catalog.resolve_assay(identifier, as_of=as_of)


__all__ = (
    "DEFAULT_HISTORICAL_ASSAY_CATALOG",
    "HistoricalAssayCatalog",
    "HistoricalAssayEntry",
    "TemporalConversionSchedule",
    "TimedConversionEntry",
    "convert_at",
    "historical_assay",
)

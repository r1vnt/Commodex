"""Time-dependent conversion schedules and historical as-of assay catalogues."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction
import math
from typing import Any
import pint

from commodex.core.units.exceptions import MissingReferenceConditionsError, UnsupportedConversionError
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


class ContractFlowBasis(StrEnum):
    """Explicit contractual basis separating fixed daily allocations from 24-hour flow rates."""

    FIXED_DAILY_ALLOCATION = "fixed_daily_allocation"
    CONSTANT_FLOW_RATE = "constant_flow_rate"


@dataclass(frozen=True, slots=True)
class ThermalEnergyResult:
    """Thermal energy quantity preserving thermal vs. electrical output semantics."""

    quantity: pint.Quantity
    is_thermal: bool
    elapsed_hours: Decimal
    efficiency: Decimal | None = None

    def to_electrical(self, *, efficiency: Decimal | float | int | str) -> pint.Quantity:
        eta = _electrical_efficiency(efficiency)
        return self.quantity * (eta if isinstance(self.quantity.magnitude, Decimal) else float(eta))


@dataclass(frozen=True, slots=True)
class LotAmountResult:
    """Contract notional and monetary total for lot-quoted instruments."""

    total_amount: Decimal | pint.Quantity
    lots: Decimal
    contract_notional: pint.Quantity | None = None


@dataclass(frozen=True, slots=True)
class PeakDeliveryValuation:
    """Delivered energy and monetary value across eligible peakload intervals."""

    total_energy: pint.Quantity
    total_value: Decimal | pint.Quantity
    interval_count: int
    total_hours: Decimal


def _dec(value: Any, label: str = "value") -> Decimal:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{label} must be numeric.")
    if isinstance(value, Fraction):
        return Decimal(value.numerator) / Decimal(value.denominator)
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"{label} must be finite.")
        return value
    if isinstance(value, (int, float, str)):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"{label} must be finite.")
        return Decimal(str(value))
    raise TypeError(f"{label} must be Decimal, int, float, or str; got {type(value).__name__}.")


def _electrical_efficiency(efficiency: Any) -> Decimal:
    eta = _pos_dec(efficiency, "efficiency")
    if eta > 1:
        raise ValueError("Thermal conversion efficiency must lie in (0, 1].")
    return eta


def _pos_dec(value: Any, label: str = "value") -> Decimal:
    d = _dec(value, label)
    if d <= 0:
        raise ValueError(f"{label} must be strictly positive.")
    return d


def _interval_hours(interval: Any) -> Decimal:
    """Extract exact elapsed hours from any calendar TimeInterval-like object."""
    delta = interval.end.value - interval.start.value if hasattr(interval.start, "value") else interval.end - interval.start
    us = (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds
    return Decimal(us) / Decimal(3_600_000_000)


def _extract_hours(schedule: Any = None, hours: Any = None) -> Decimal:
    if hours is not None:
        return _dec(hours, "hours")
    if schedule is None:
        raise MissingReferenceConditionsError("Supply a calendar schedule/period or explicit delivery hours.")
    if hasattr(schedule, "delivery_hours"):
        val = schedule.delivery_hours
        return _dec(val() if callable(val) else val, "delivery_hours")
    if hasattr(schedule, "intervals"):
        return sum((_interval_hours(iv) for iv in schedule.intervals), Decimal(0))
    raise TypeError("schedule must expose .delivery_hours or .intervals.")


def _extract_days(schedule: Any = None, days: Any = None) -> Decimal:
    if days is not None:
        return _dec(days, "delivery_days")
    if schedule is None:
        raise MissingReferenceConditionsError("Supply a calendar schedule or explicit delivery_days.")
    for attr in ("delivery_days", "calendar_days"):
        if hasattr(schedule, attr):
            return _dec(getattr(schedule, attr), attr)
    raise TypeError("schedule must expose .delivery_days or .calendar_days.")


def _extract_months(schedule: Any = None, months: Any = None) -> Decimal:
    if months is not None:
        return _dec(months, "months")
    if schedule is None:
        raise MissingReferenceConditionsError("Supply a calendar schedule or explicit months.")
    if hasattr(schedule, "charging_months"):
        return _dec(schedule.charging_months, "charging_months")
    raise TypeError("schedule must expose .charging_months.")


def power_to_energy(
    power: Any,
    schedule: Any = None,
    *,
    hours: Any = None,
    mw_profile: tuple[Any, ...] | list[Any] | None = None,
    target_unit: str | pint.Unit = "MWh",
) -> pint.Quantity:
    """Convert constant or variable-profile electrical power (MW) to energy (MWh) using calendar elapsed hours."""
    reg = get_active_registry()
    dst_u = parse_unit(target_unit, registry=reg)
    if mw_profile is not None:
        if schedule is None or not hasattr(schedule, "intervals"):
            raise MissingReferenceConditionsError("Variable MW profiles require a calendar schedule with inspectable intervals.")
        intervals = tuple(schedule.intervals)
        if not intervals:
            raise ValueError("mw_profile schedule intervals cannot be empty.")
        if len(mw_profile) != len(intervals):
            raise ValueError(f"mw_profile length ({len(mw_profile)}) must match interval count ({len(intervals)}).")
        total_mag = Decimal(0)
        for iv, p_val in zip(intervals, mw_profile):
            qty = p_val if isinstance(p_val, pint.Quantity) else reg.Quantity(_dec(p_val, "mw"), parse_unit("MW", registry=reg))
            validate_registry_quantity(qty, registry=reg)
            dur = reg.Quantity(float(_interval_hours(iv)) if not isinstance(qty.magnitude, Decimal) else _interval_hours(iv), "hour")
            term = (qty * dur).to(dst_u)
            total_mag += Decimal(str(term.magnitude))
        return reg.Quantity(total_mag, dst_u)

    qty = power if isinstance(power, pint.Quantity) else reg.Quantity(_dec(power, "power"), parse_unit("MW", registry=reg))
    validate_registry_quantity(qty, registry=reg)
    hrs = _extract_hours(schedule, hours)
    dur_q = reg.Quantity(hrs if isinstance(qty.magnitude, Decimal) else float(hrs), "hour")
    return (qty * dur_q).to(dst_u)


def thermal_power_to_energy(
    thermal_power: Any,
    schedule: Any = None,
    *,
    hours: Any = None,
    mwth_profile: tuple[Any, ...] | list[Any] | None = None,
    efficiency: Any = None,
    target_output: str = "thermal",
    target_unit: str | pint.Unit = "MWh",
) -> ThermalEnergyResult:
    """Convert thermal power (MWth) over elapsed calendar hours, keeping thermal vs. electrical distinct."""
    if target_output not in {"thermal", "electrical"}:
        raise ValueError("target_output must be 'thermal' or 'electrical'.")
    if target_output == "electrical" and efficiency is None:
        raise UnsupportedConversionError(
            "Converting thermal MWh to electrical MWh requires an explicit efficiency assumption."
        )
    hrs = _extract_hours(schedule, hours) if mwth_profile is None else sum((_interval_hours(iv) for iv in schedule.intervals), Decimal(0))
    raw_energy = power_to_energy(thermal_power, schedule, hours=hrs, mw_profile=mwth_profile, target_unit=target_unit)
    eta = _electrical_efficiency(efficiency) if efficiency is not None else None
    if target_output == "electrical":
        scaled = raw_energy * (eta if isinstance(raw_energy.magnitude, Decimal) else float(eta))
        return ThermalEnergyResult(quantity=scaled, is_thermal=False, elapsed_hours=hrs, efficiency=eta)
    return ThermalEnergyResult(quantity=raw_energy, is_thermal=True, elapsed_hours=hrs, efficiency=eta)


def daily_flow_to_volume(
    rate_or_allocation: Any,
    schedule: Any = None,
    *,
    flow_basis: ContractFlowBasis | str,
    delivery_days: Any = None,
    elapsed_hours: Any = None,
    target_unit: str | pint.Unit | None = None,
) -> pint.Quantity:
    """Convert bbl/d, MMBtu/d, or therm/gas-day using an explicit flow basis vs. fixed daily allocation."""
    basis = ContractFlowBasis(flow_basis)
    reg = get_active_registry()
    if not isinstance(rate_or_allocation, pint.Quantity):
        raise TypeError("rate_or_allocation must be a pint.Quantity (e.g. Q_(1000, 'therm') or Q_(1000, 'bbl/d')).")
    validate_registry_quantity(rate_or_allocation, registry=reg)

    has_inverse_time_unit = any(
        exp < 0 and reg.Unit(unit_name).dimensionality == {"[time]": 1}
        for unit_name, exp in rate_or_allocation._units.items()
    )
    if basis == ContractFlowBasis.FIXED_DAILY_ALLOCATION:
        days = _extract_days(schedule, delivery_days)
        base_per_day = (
            (rate_or_allocation * reg.Quantity(1, "day")).to_reduced_units()
            if has_inverse_time_unit
            else rate_or_allocation
        )
        scale = days if isinstance(base_per_day.magnitude, Decimal) else float(days)
        total = base_per_day * scale
    else:
        hrs = _extract_hours(schedule, elapsed_hours)
        if has_inverse_time_unit:
            dur = reg.Quantity(hrs if isinstance(rate_or_allocation.magnitude, Decimal) else float(hrs), "hour")
            total = (rate_or_allocation * dur).to_reduced_units()
        else:
            factor = hrs / Decimal(24)
            scale = factor if isinstance(rate_or_allocation.magnitude, Decimal) else float(factor)
            total = rate_or_allocation * scale

    if target_unit is not None:
        return total.to(parse_unit(target_unit, registry=reg))
    return total


def monthly_quantity_to_total(
    quantity_per_month: Any,
    schedule: Any = None,
    *,
    months: Any = None,
    partial_month_rule: str = "reject",
    target_unit: str | pint.Unit | None = None,
) -> pint.Quantity:
    """Multiply a contractual monthly quantity by whole or explicitly prorated calendar months."""
    if partial_month_rule not in {"reject", "prorate", "full_month"}:
        raise ValueError("partial_month_rule must be 'reject', 'prorate', or 'full_month'.")
    reg = get_active_registry()
    if not isinstance(quantity_per_month, pint.Quantity):
        raise TypeError("quantity_per_month must be a pint.Quantity.")
    validate_registry_quantity(quantity_per_month, registry=reg)

    m_dec = _extract_months(schedule, months)
    is_whole = m_dec == m_dec.to_integral_value()
    if not is_whole:
        if partial_month_rule == "reject":
            raise UnsupportedConversionError(
                f"Partial month duration ({m_dec} months) requires explicit partial_month_rule='prorate' or 'full_month'."
            )
        if partial_month_rule == "full_month":
            m_dec = Decimal(math.ceil(m_dec))
    eff = m_dec if isinstance(quantity_per_month.magnitude, Decimal) else float(m_dec)
    base = quantity_per_month * reg.Quantity(1, "month") if quantity_per_month.dimensionality.get("[time]", 0) == -1 else quantity_per_month
    total = base * eff
    return total.to(parse_unit(target_unit, registry=reg)) if target_unit is not None else total


def capacity_rate_to_amount(
    rate_per_mw_month: Any,
    billable_capacity: Any,
    *,
    months: Any = None,
    schedule: Any = None,
    partial_month_rule: str = "prorate",
) -> Decimal | pint.Quantity:
    """Calculate total capacity charge from Currency/MW/month rate, billable capacity, and charging months."""
    if partial_month_rule not in {"reject", "prorate", "full_month"}:
        raise ValueError("partial_month_rule must be 'reject', 'prorate', or 'full_month'.")
    m_dec = _extract_months(schedule, months)
    if m_dec != m_dec.to_integral_value():
        if partial_month_rule == "reject":
            raise UnsupportedConversionError("Partial charging month rejected unless explicitly prorated.")
        if partial_month_rule == "full_month":
            m_dec = Decimal(math.ceil(m_dec))

    reg = get_active_registry()
    cap = billable_capacity if isinstance(billable_capacity, pint.Quantity) else reg.Quantity(_dec(billable_capacity, "capacity"), "MW")
    validate_registry_quantity(cap, registry=reg)
    cap_mw = Decimal(str(cap.to("MW").magnitude))

    if isinstance(rate_per_mw_month, pint.Quantity):
        validate_registry_quantity(rate_per_mw_month, registry=reg)
        mw_q = cap.to("MW")
        mon_q = reg.Quantity(m_dec if isinstance(rate_per_mw_month.magnitude, Decimal) else float(m_dec), "month")
        return rate_per_mw_month * mw_q * mon_q
    return _dec(rate_per_mw_month, "rate_per_mw_month") * cap_mw * m_dec


def lot_price_to_amount(
    price_or_fee_per_lot: Any,
    lots: Any,
    *,
    contract_size_per_lot: Any = None,
) -> LotAmountResult:
    """Compute fee/price amount from Currency/lot * lots, plus optional physical contract notional."""
    lots_dec = _dec(lots, "lots")
    notional: pint.Quantity | None = None
    reg = get_active_registry()
    if contract_size_per_lot is not None:
        size_q = contract_size_per_lot if isinstance(contract_size_per_lot, pint.Quantity) else reg.Quantity(_dec(contract_size_per_lot), "t")
        validate_registry_quantity(size_q, registry=reg)
        notional = size_q * (lots_dec if isinstance(size_q.magnitude, Decimal) else float(lots_dec))

    if isinstance(price_or_fee_per_lot, pint.Quantity):
        validate_registry_quantity(price_or_fee_per_lot, registry=reg)
        total_amt: Decimal | pint.Quantity = price_or_fee_per_lot * (
            lots_dec if isinstance(price_or_fee_per_lot.magnitude, Decimal) else float(lots_dec)
        )
    else:
        total_amt = _dec(price_or_fee_per_lot, "price_or_fee_per_lot") * lots_dec

    return LotAmountResult(total_amount=total_amt, lots=lots_dec, contract_notional=notional)


def annual_storage_rate_to_cost(
    annual_rate: Any,
    *,
    charging_days: Any = None,
    schedule: Any = None,
    day_count_basis: int | str = 365,
    contracted_capacity: Any = None,
    billing_basis: str = "flat",
    year_fraction: Any = None,
) -> Decimal | pint.Quantity:
    """Calculate storage cost over a charging period from an annual rate, day count, and capacity basis."""
    if billing_basis not in {"flat", "per_unit_capacity"}:
        raise ValueError("billing_basis must be 'flat' or 'per_unit_capacity'.")
    if billing_basis == "per_unit_capacity" and contracted_capacity is None:
        raise MissingReferenceConditionsError("per_unit_capacity storage billing requires contracted_capacity.")

    if year_fraction is not None:
        num = _dec(year_fraction, "year_fraction")
        den = Decimal(1)
    else:
        days = _extract_days(schedule, charging_days)
        if type(day_count_basis) is int and day_count_basis > 0:
            den = Decimal(day_count_basis)
        elif str(day_count_basis).strip().upper() in {"ACTUAL/365", "ACT/365"}:
            den = Decimal(365)
        elif str(day_count_basis).strip().upper() in {"ACTUAL/360", "ACT/360"}:
            den = Decimal(360)
        else:
            raise ValueError(f"Unsupported day_count_basis {day_count_basis!r}.")
        num = days

    cap_scale = Decimal(1) if contracted_capacity is None else _dec(
        contracted_capacity.magnitude if isinstance(contracted_capacity, pint.Quantity) else contracted_capacity,
        "contracted_capacity",
    )

    if isinstance(annual_rate, pint.Quantity):
        reg = get_active_registry()
        validate_registry_quantity(annual_rate, registry=reg)
        if isinstance(annual_rate.magnitude, Decimal):
            return (annual_rate * (num * cap_scale)) / den
        return annual_rate * float((num * cap_scale) / den)
    return (_dec(annual_rate, "annual_rate") * num * cap_scale) / den


def peak_power_intervals_to_value(
    schedule_or_intervals: Any,
    mw_profile: Any,
    price_per_mwh: Any,
) -> PeakDeliveryValuation:
    """Value peak power across eligible peakload intervals from MW profile and MWh price."""
    intervals = (
        tuple(schedule_or_intervals.intervals)
        if hasattr(schedule_or_intervals, "intervals")
        else tuple(schedule_or_intervals)
    )
    n = len(intervals)
    if n == 0:
        raise ValueError("Peak delivery intervals cannot be empty.")

    mws = list(mw_profile) if isinstance(mw_profile, (tuple, list)) else [mw_profile] * n
    prices = list(price_per_mwh) if isinstance(price_per_mwh, (tuple, list)) else [price_per_mwh] * n
    if len(mws) != n or len(prices) != n:
        raise ValueError("mw_profile and price_per_mwh must be scalar or match interval count.")

    reg = get_active_registry()
    mwh_u = parse_unit("MWh", registry=reg)
    mw_u = parse_unit("MW", registry=reg)

    total_mwh_mag = Decimal(0)
    total_hrs = Decimal(0)
    total_val_dec = Decimal(0)
    qty_val_mag: Decimal | None = None
    qty_unit: pint.Unit | None = None

    for iv, mw_item, p_item in zip(intervals, mws, prices):
        hrs = _interval_hours(iv)
        total_hrs += hrs
        mw_q = mw_item if isinstance(mw_item, pint.Quantity) else reg.Quantity(_dec(mw_item, "mw"), mw_u)
        validate_registry_quantity(mw_q, registry=reg)
        e_q = (mw_q * reg.Quantity(hrs if isinstance(mw_q.magnitude, Decimal) else float(hrs), "hour")).to(mwh_u)
        e_mag = Decimal(str(e_q.magnitude))
        total_mwh_mag += e_mag
        if isinstance(p_item, pint.Quantity):
            validate_registry_quantity(p_item, registry=reg)
            contrib = p_item * (e_mag if isinstance(p_item.magnitude, Decimal) else float(e_mag))
            if qty_unit is None:
                qty_unit = contrib.units
                qty_val_mag = Decimal(str(contrib.magnitude))
            else:
                qty_val_mag = qty_val_mag + Decimal(str(contrib.to(qty_unit).magnitude))  # type: ignore[operator]
        else:
            total_val_dec += e_mag * _dec(p_item, "price_per_mwh")

    return PeakDeliveryValuation(
        total_energy=reg.Quantity(total_mwh_mag, mwh_u),
        total_value=reg.Quantity(qty_val_mag, qty_unit) if qty_val_mag is not None else total_val_dec,
        interval_count=n,
        total_hours=total_hrs,
    )


__all__ = (
    "ContractFlowBasis",
    "DEFAULT_HISTORICAL_ASSAY_CATALOG",
    "HistoricalAssayCatalog",
    "HistoricalAssayEntry",
    "LotAmountResult",
    "PeakDeliveryValuation",
    "TemporalConversionSchedule",
    "ThermalEnergyResult",
    "TimedConversionEntry",
    "annual_storage_rate_to_cost",
    "capacity_rate_to_amount",
    "convert_at",
    "daily_flow_to_volume",
    "historical_assay",
    "lot_price_to_amount",
    "monthly_quantity_to_total",
    "peak_power_intervals_to_value",
    "power_to_energy",
    "thermal_power_to_energy",
)

"""Core infrastructure integration bridge for instrument specifications (Section 23).

Connects specifications directly to:
- Section 23.1: :mod:`commodex.core.units` (quotations, tick values, conversions, assays, FX, rounding)
- Section 23.2: :mod:`commodex.core.calendar` (listing cycles, prompt codes, expiry, delivery periods, DST power hours, gas days, fixings, payment dates, historical listing)
- Section 23.3: :mod:`commodex.core.conventions` (tick rounding, lot size, settlement obligations, delivery, grade adjustments, pricing, payment terms, FX, day count, fallbacks)

All underlying dimensional, calendar, and convention mathematics delegate to Core.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from ...core.calendar.business_days import (
    BusinessDayCalendar,
    business_date_range,
    offset_business_days,
)
from ...core.calendar.delivery_periods import parse_period
from ...core.calendar.prompt_codes import (
    FuturesMonthCode,
    decode_month,
    encode_month,
    format_prompt_code,
)
from ...core.calendar.settlement_calendars import resolve_payment_date
from ...core.calendar.types import CalendarDefinition, DateRange, DeliveryPeriod, TimeInterval, YearMonth
from ...core.conventions.day_count import (
    count_delivery_days,
    count_delivery_hours,
)
from ...core.conventions.enums import RoundingMode
from ...core.conventions.payment import PaymentLagRule
from ...core.conventions.pricing import (
    PricingContext,
    PricingConvention,
    evaluate_pricing_convention,
)
from ...core.conventions.pricing.fallback import (
    PricingFallbackRule,
    apply_pricing_fallback,
)
from ...core.conventions.quality import (
    QualityAdjustmentRule,
    evaluate_quality_adjustment,
)
from ...core.conventions.settlement import (
    PositionSide,
    convert_settlement_currency,
    linear_cash_settlement_amount,
)
from ...core.units.assays.agriculture.grains import GrainAssay
from ...core.units.conversions import convert as units_convert
from ...core.units.registry import Q_, parse_unit
from .base import ProductSpecification
from .pricing import PricingPeriodSpecification, ResolvedPricingPeriod
from .quotation.tick_size import round_to_tick
from .quotation.tick_tables import TickSizeSpecification
from .registry import SpecificationRegistry
from .types import SpecificationContext

__all__ = [
    "PowerDeliveryExposure",
    "TickValueEvaluation",
    "calculate_gas_delivery_quantity",
    "calculate_power_delivery_exposure",
    "calculate_specification_tick_value",
    "convert_agricultural_bushels",
    "convert_gas_volume_to_energy",
    "convert_oil_mass_volume",
    "convert_precious_metal_quantity",
    "convert_specification_quantity",
    "convert_specification_settlement_currency",
    "evaluate_specification_fallback",
    "evaluate_specification_grade_adjustment",
    "evaluate_specification_linear_settlement",
    "evaluate_specification_price",
    "generate_listing_months",
    "parse_price_quotation_unit",
    "parse_quality_measurement",
    "quantize_monetary_amount",
    "resolve_benchmark_fixing_dates",
    "resolve_contract_month_code",
    "resolve_historical_listing",
    "resolve_specification_delivery_period",
    "resolve_specification_expiry_date",
    "resolve_specification_payment_date",
    "round_specification_price_to_tick",
]


def _exact_decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int, str)):
        raise TypeError(f"{name} must be Decimal, int, or numeric str, not {type(value).__name__}")
    dec = Decimal(value)
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


@dataclass(frozen=True, slots=True)
class TickValueEvaluation:
    """Result of dimensional tick-value evaluation for a specification."""

    tick_size: Decimal
    lot_quantity: Decimal
    contract_multiplier: Decimal
    minor_unit_factor: Decimal
    tick_value: Decimal
    currency: str


@dataclass(frozen=True, slots=True)
class PowerDeliveryExposure:
    """Power contract delivery exposure reflecting exact timezone/DST hours."""

    start_date: date
    end_date_exclusive: date
    timezone: str
    mw_rate: Decimal
    actual_hours: Decimal
    total_mwh: Decimal


# ---------------------------------------------------------------------------
# 23.1 Units Integration
# ---------------------------------------------------------------------------


def parse_price_quotation_unit(price_unit: str) -> tuple[str, str]:
    """Parse a commercial price quotation (e.g. ``'USD/bbl'``) using Core Units."""
    if not isinstance(price_unit, str) or "/" not in price_unit:
        raise ValueError(f"Expected '<currency>/<unit>' quotation string, got {price_unit!r}")
    ccy_raw, denom_raw = (part.strip() for part in price_unit.split("/", 1))
    if not ccy_raw or not denom_raw:
        raise ValueError(f"Malformed price quotation {price_unit!r}")
    parse_unit(denom_raw)
    return ccy_raw, denom_raw


def calculate_specification_tick_value(
    tick_size: Decimal | int | str,
    lot_quantity: Decimal | int | str,
    *,
    currency: str,
    contract_multiplier: Decimal | int | str = Decimal("1"),
    minor_unit_factor: Decimal | int | str = Decimal("1"),
    rounding_decimals: int | None = None,
    rounding_mode: RoundingMode = RoundingMode.HALF_UP,
) -> TickValueEvaluation:
    """Compute exact monetary tick value ``tick_size * minor_unit_factor * lot_quantity * multiplier``."""
    ts = _exact_decimal(tick_size, "tick_size")
    qty = _exact_decimal(lot_quantity, "lot_quantity")
    mult = _exact_decimal(contract_multiplier, "contract_multiplier")
    scale = _exact_decimal(minor_unit_factor, "minor_unit_factor")
    if ts <= 0 or qty <= 0 or mult <= 0 or scale <= 0:
        raise ValueError("tick_size, lot_quantity, contract_multiplier, and minor_unit_factor must be positive")
    val = ts * scale * qty * mult
    if rounding_decimals is not None:
        val = quantize_monetary_amount(val, decimals=rounding_decimals, rounding_mode=rounding_mode)
    return TickValueEvaluation(
        tick_size=ts,
        lot_quantity=qty,
        contract_multiplier=mult,
        minor_unit_factor=scale,
        tick_value=val,
        currency=currency.strip().upper(),
    )


def convert_specification_quantity(
    amount: Decimal | int | str,
    source_unit: str,
    target_unit: str,
    **kwargs: Any,
) -> Decimal:
    """Convert a commodity quantity across compatible units via ``commodex.core.units``."""
    dec = _exact_decimal(amount, "amount")
    converted = units_convert(Q_(dec, source_unit), target_unit, **kwargs)
    return Decimal(str(converted.magnitude))


def convert_gas_volume_to_energy(
    volume: Decimal | int | str,
    source_unit: str,
    target_energy_unit: str,
    *,
    assay: Any = None,
    source_reference: Any = None,
    btu_per_scf: float | None = None,
) -> Decimal:
    """Convert natural gas volume to energy using Core Units gas assay / reference conditions."""
    return convert_specification_quantity(
        volume,
        source_unit,
        target_energy_unit,
        assay=assay,
        source_reference=source_reference,
        btu_per_scf=btu_per_scf,
    )


def convert_oil_mass_volume(
    amount: Decimal | int | str,
    source_unit: str,
    target_unit: str,
    *,
    api_gravity: float | None = None,
    specific_gravity: float | None = None,
    bbl_per_mt: float | None = None,
    assay: Any = None,
) -> Decimal:
    """Convert crude oil / refined products between mass and volume using Core density/API."""
    return convert_specification_quantity(
        amount,
        source_unit,
        target_unit,
        api_gravity=api_gravity,
        specific_gravity=specific_gravity,
        bbl_per_mt=bbl_per_mt,
        assay=assay,
    )


def convert_precious_metal_quantity(
    amount: Decimal | int | str,
    source_unit: str = "troy_ounce",
    target_unit: str = "gram",
) -> Decimal:
    """Convert precious metal quantities (troy ounces, grams, kilograms) via Core Units."""
    return convert_specification_quantity(amount, source_unit, target_unit)


_STANDARD_BUSHEL_WEIGHTS_LB: dict[str, float] = {
    "corn": 56.0,
    "maize": 56.0,
    "wheat": 60.0,
    "soybeans": 60.0,
    "soybean": 60.0,
    "barley": 48.0,
    "oats": 32.0,
    "rye": 56.0,
    "sorghum": 56.0,
}


def convert_agricultural_bushels(
    amount: Decimal | int | str,
    source_unit: str,
    target_unit: str,
    *,
    product: str | None = None,
    assay: GrainAssay | None = None,
    bushel_weight_lb: float | None = None,
) -> Decimal:
    """Convert agricultural bushels using Core ``GrainAssay`` crop-specific bushel weights."""
    dec = _exact_decimal(amount, "amount")
    if assay is None:
        key = (product or "").strip().lower()
        weight = bushel_weight_lb if bushel_weight_lb is not None else _STANDARD_BUSHEL_WEIGHTS_LB.get(key)
        if weight is None:
            raise ValueError(
                f"Supply a GrainAssay, bushel_weight_lb, or recognised grain product (got {product!r})"
            )
        assay = GrainAssay(name=f"{key or 'grain'}_assay", grain=key or "grain", bushel_weight_lb=weight)
    src = source_unit.strip().lower()
    dst = target_unit.strip().lower()
    if "bushel" in src or src == "bu":
        mass_qty = assay.bushels_to_mass(dec)
        return Decimal(str(mass_qty.to(target_unit).magnitude))
    if "bushel" in dst or dst == "bu":
        count = assay.mass_to_bushels(Q_(dec, source_unit))
        return Decimal(str(count))
    return convert_specification_quantity(dec, source_unit, target_unit)


def parse_quality_measurement(value: Decimal | int | str, unit: str) -> Any:
    """Construct a Core Units quantity for quality measurements (percent, ppm, etc.)."""
    dec = _exact_decimal(value, "value")
    parse_unit(unit)
    return Q_(dec, unit)


def convert_specification_settlement_currency(
    amount: Decimal | int | str,
    source_currency: str,
    target_currency: str,
    *,
    fx_rates: Mapping[tuple[str, str] | str, Decimal | int | str],
    fx_reference: str | None = None,
) -> Any:
    """Convert settlement currency amount via Core settlement FX conventions."""
    return convert_settlement_currency(
        _exact_decimal(amount, "amount"),
        source_currency,
        target_currency,
        fx_rates=fx_rates,
        fx_reference=fx_reference,
    )


def quantize_monetary_amount(
    amount: Decimal | int | str,
    *,
    decimals: int = 2,
    rounding_mode: RoundingMode = RoundingMode.HALF_UP,
) -> Decimal:
    """Exact Decimal monetary quantization using Core RoundingMode."""
    dec = _exact_decimal(amount, "amount")
    if isinstance(decimals, bool) or not isinstance(decimals, int) or decimals < 0:
        raise ValueError("decimals must be a non-negative integer")
    quantum = Decimal(10) ** (-decimals)
    return dec.quantize(quantum, rounding=RoundingMode(rounding_mode).decimal_rounding)


# ---------------------------------------------------------------------------
# 23.2 Calendar Integration
# ---------------------------------------------------------------------------


def generate_listing_months(
    start_year: int,
    start_month: int,
    *,
    count: int,
    eligible_months: Iterable[int] | None = None,
) -> tuple[YearMonth, ...]:
    """Generate consecutive eligible listing contract months using Core Calendar ``YearMonth``."""
    if count < 1:
        raise ValueError("count must be at least 1")
    allowed = set(eligible_months) if eligible_months is not None else set(range(1, 13))
    if not allowed or any(m < 1 or m > 12 for m in allowed):
        raise ValueError("eligible_months must contain months in 1..12")
    ym = YearMonth(start_year, start_month)
    out: list[YearMonth] = []
    while len(out) < count:
        if ym.month in allowed:
            out.append(ym)
        ym = ym.shift_months(1)
    return tuple(out)


def resolve_contract_month_code(month_code: str, year: int) -> tuple[YearMonth, str]:
    """Resolve a futures month code (F..Z) and year into ``(YearMonth, canonical_prompt_code)``."""
    month_num = decode_month(month_code)
    ym = YearMonth(year, month_num)
    formatted = format_prompt_code(ym)
    return ym, formatted


def resolve_specification_expiry_date(
    delivery_month: YearMonth,
    calendar: CalendarDefinition | BusinessDayCalendar,
    *,
    business_days_before_month_start: int = 1,
) -> date:
    """Calculate last trading / expiry date relative to delivery month start via Core Calendar."""
    if not isinstance(delivery_month, YearMonth):
        raise TypeError("delivery_month must be a YearMonth")
    if business_days_before_month_start < 0:
        raise ValueError("business_days_before_month_start cannot be negative")
    return offset_business_days(delivery_month.start_date, -business_days_before_month_start, calendar)


def resolve_specification_delivery_period(period_code: str) -> DateRange:
    """Resolve a commodity delivery period expression (e.g. ``'2027-04'``, ``'2027Q2'``) via Calendar."""
    parsed = parse_period(period_code)
    if isinstance(parsed, DateRange):
        return parsed
    if hasattr(parsed, "date_range") and isinstance(parsed.date_range, DateRange):
        return parsed.date_range
    tz = ZoneInfo(getattr(parsed, "timezone", "UTC"))
    start_dt = parsed.start.value.astimezone(tz).date()
    end_dt = parsed.end.value.astimezone(tz).date()
    return DateRange(start=start_dt, end=end_dt)


def calculate_power_delivery_exposure(
    start_date: date,
    end_date_exclusive: date,
    *,
    mw_rate: Decimal | int | str,
    timezone: str,
) -> PowerDeliveryExposure:
    """Compute exact power contract MWh exposure accounting for DST transitions (23h/25h days)."""
    if type(start_date) is not date or type(end_date_exclusive) is not date:
        raise TypeError("start_date and end_date_exclusive must be exact dates")
    if end_date_exclusive <= start_date:
        raise ValueError("end_date_exclusive must follow start_date")
    rate = _exact_decimal(mw_rate, "mw_rate")
    if rate <= 0:
        raise ValueError("mw_rate must be positive")
    period = DeliveryPeriod(
        interval=DateRange(start_date, end_date_exclusive),
        timezone=timezone,
        commodity="POWER",
    )
    actual_hours = count_delivery_hours(period)
    return PowerDeliveryExposure(
        start_date=start_date,
        end_date_exclusive=end_date_exclusive,
        timezone=timezone,
        mw_rate=rate,
        actual_hours=actual_hours,
        total_mwh=rate * actual_hours,
    )


def calculate_gas_delivery_quantity(
    start_date: date,
    end_date_exclusive: date,
    *,
    daily_rate: Decimal | int | str,
) -> tuple[Decimal, Decimal]:
    """Compute ``(gas_days, total_quantity)`` via Core ``count_delivery_days``."""
    rate = _exact_decimal(daily_rate, "daily_rate")
    if rate <= 0:
        raise ValueError("daily_rate must be positive")
    period = DeliveryPeriod(
        interval=DateRange(start_date, end_date_exclusive),
        timezone="UTC",
        commodity="NATURAL_GAS",
    )
    gas_days = Decimal(count_delivery_days(period))
    return gas_days, gas_days * rate


def resolve_benchmark_fixing_dates(
    period_spec: PricingPeriodSpecification,
    anchor_date: date,
    calendar: CalendarDefinition | BusinessDayCalendar,
) -> ResolvedPricingPeriod:
    """Resolve benchmark assessment fixing dates by delegating to Core Calendar."""
    return period_spec.resolve_dates(anchor_date, calendar)


def resolve_specification_payment_date(
    anchor_date: date,
    *,
    lag_rule: PaymentLagRule,
    payment_calendar: CalendarDefinition,
) -> date:
    """Resolve settlement payment date via Core Payment conventions and Settlement Calendar."""
    res = resolve_payment_date(
        anchor_date,
        lag_rule=lag_rule.to_calendar_lag_rule(),
        payment_calendar=payment_calendar,
    )
    if hasattr(res, "payment_date"):
        pd = res.payment_date
        return pd.value if hasattr(pd, "value") else pd
    return res.settlement_date if hasattr(res, "settlement_date") else res


def resolve_historical_listing(
    registry: SpecificationRegistry,
    specification_id: str,
    *,
    effective_date: date,
    as_of: datetime | None = None,
) -> ProductSpecification:
    """Resolve an effective-dated historical listing from ``SpecificationRegistry``."""
    return registry.get_effective_version(specification_id, effective_date, as_of=as_of)


# ---------------------------------------------------------------------------
# 23.3 Conventions Integration
# ---------------------------------------------------------------------------


def round_specification_price_to_tick(
    price: Decimal | int | str,
    tick_size: Decimal | int | str,
    *,
    currency: str = "USD",
    quotation_unit: str = "bbl",
    rounding_mode: RoundingMode = RoundingMode.HALF_UP,
) -> Decimal:
    """Round an arbitrary price onto the contract tick grid."""
    grid = TickSizeSpecification(
        increment=_exact_decimal(tick_size, "tick_size"),
        quotation_unit=quotation_unit,
        currency=currency,
    )
    return round_to_tick(_exact_decimal(price, "price"), grid, mode=rounding_mode)


def evaluate_specification_linear_settlement(
    *,
    quantity: Decimal | int | str,
    contract_price: Decimal | int | str,
    settlement_price: Decimal | int | str,
    direction: int = 1,
) -> Decimal:
    """Evaluate linear cash settlement obligation ``s * Q * (P_final - P_contract)`` via Core Settlement."""
    side = PositionSide.LONG if direction >= 0 else PositionSide.SHORT
    return linear_cash_settlement_amount(
        side=side,
        quantity=_exact_decimal(quantity, "quantity"),
        final_price=_exact_decimal(settlement_price, "settlement_price"),
        contract_price=_exact_decimal(contract_price, "contract_price"),
    )


def evaluate_specification_grade_adjustment(
    rule: QualityAdjustmentRule,
    measured_value: Decimal | int | str,
    *,
    target_value: Decimal | int | str | None = None,
) -> Any:
    """Evaluate physical commodity grade premium/penalty via Core Quality conventions."""
    return evaluate_quality_adjustment(
        rule,
        _exact_decimal(measured_value, "measured_value"),
        target_value=_exact_decimal(target_value, "target_value") if target_value is not None else None,
    )


def evaluate_specification_price(
    convention: PricingConvention,
    context: PricingContext | None = None,
    **kwargs: Any,
) -> Any:
    """Determine contractual price via Core Pricing conventions (not fair-value modelling)."""
    return evaluate_pricing_convention(convention, context=context, **kwargs)


def evaluate_specification_fallback(
    rule: PricingFallbackRule,
    *,
    prior_price: Decimal | int | None = None,
    days_since_prior: int | None = None,
    substitute_price: Decimal | int | None = None,
    substitute_prices: Mapping[str, Decimal] | None = None,
    provisional_price: Decimal | int | None = None,
    context_data: Mapping[str, object] | None = None,
) -> Any:
    """Apply benchmark substitution / fallback rules via Core Pricing fallback conventions."""
    resolved_sub = substitute_price
    if resolved_sub is None and substitute_prices is not None and rule.substitute_benchmark_id is not None:
        resolved_sub = substitute_prices.get(rule.substitute_benchmark_id)
    return apply_pricing_fallback(
        rule,
        prior_price=prior_price,
        days_since_prior=days_since_prior,
        substitute_price=resolved_sub,
        provisional_price=provisional_price,
        context_data=context_data,
    )

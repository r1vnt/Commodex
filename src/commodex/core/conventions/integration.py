"""Architectural integration bridges connecting Conventions to Calendar and Units.

Layering rule (Section 17.3):
    units  <-  calendar  <-  conventions  <-  instruments  <-  pricing / portfolio / risk

``conventions`` may depend directly on both ``units`` and ``calendar``; neither
``units`` nor ``calendar`` may import from ``conventions``.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from ..calendar.adjustments import adjust_business_date
from ..calendar.business_days import add_business_days, business_days_between
from ..calendar.delivery_periods import DeliverySchedule, delivery_schedule, parse_period
from ..calendar.registry import CalendarRegistry
from ..calendar.timezones import get_timezone
from ..units.conversions import convert
from ..units.registry import Q_, Quantity, is_currency, parse_unit
from ..units.temporal import power_to_energy
from .collateral.remuneration import CashCollateralRemunerationRule
from .contract.enums import ExpiryRuleType, NoticeDayCountUnit
from .contract.expiry_style import ExpiryTreatmentConvention
from .contract.notice_terms import NoticeRule
from .delivery.types import DeliveryConvention
from .registry import ConventionRegistry
from .types import ConventionSpec

__all__ = [
    "bus_252_year_fraction",
    "calculate_contract_notional",
    "collateral_remuneration_quantity",
    "convert_quality_measurement",
    "convert_settlement_quantity",
    "freight_settlement_amount",
    "power_settlement_energy",
    "resolve_delivery_window",
    "resolve_historical_convention_and_calendar",
    "resolve_nomination_deadline",
    "resolve_option_expiry_date",
]


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, (int, str)):
        result = Decimal(value)
    else:
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


# ---------------------------------------------------------------------------
# 17.1 Calendar integration bridges
# ---------------------------------------------------------------------------


def bus_252_year_fraction(
    start: date,
    end: date,
    *,
    calendar: Any,
    denominator: int = 252,
) -> Decimal:
    """Compute ``BUS/252`` (or custom business-day denominator) year fraction via Calendar."""
    s = _exact_date(start, "start")
    e = _exact_date(end, "end")
    if isinstance(denominator, bool) or not isinstance(denominator, int) or denominator <= 0:
        raise ValueError("denominator must be a positive integer")
    if e == s:
        return Decimal("0")
    sign = Decimal("1") if e > s else Decimal("-1")
    lo, hi = (s, e) if e > s else (e, s)
    bdays = business_days_between(lo, hi, calendar=calendar)
    return sign * (Decimal(bdays) / Decimal(denominator))


def resolve_option_expiry_date(
    expiry: ExpiryTreatmentConvention,
    anchor_date: date,
    *,
    calendar: Any,
) -> date:
    """Resolve an option's contractual expiry date against a Calendar definition."""
    if not isinstance(expiry, ExpiryTreatmentConvention):
        raise TypeError("expiry must be an ExpiryTreatmentConvention")
    anchor = _exact_date(anchor_date, "anchor_date")

    if expiry.rule_type is ExpiryRuleType.FIXED_DATE:
        assert expiry.fixed_expiry_date is not None
        raw = expiry.fixed_expiry_date
    elif expiry.offset_days is not None:
        if expiry.offset_unit is NoticeDayCountUnit.CALENDAR_DAYS:
            raw = anchor + timedelta(days=expiry.offset_days)
        else:
            return add_business_days(anchor, expiry.offset_days, calendar=calendar)
    else:
        raw = anchor

    return adjust_business_date(raw, expiry.business_day_convention, calendar=calendar)


def resolve_nomination_deadline(
    rule: NoticeRule,
    anchor_date: date,
    *,
    calendar: Any,
) -> date | datetime:
    """Resolve a contractual nomination or notice deadline using Calendar business/calendar days.

    Returns a timezone-aware ``datetime`` when ``rule.cutoff_time`` and ``rule.timezone``
    are supplied, or a ``date`` otherwise.
    """
    if not isinstance(rule, NoticeRule):
        raise TypeError("rule must be a NoticeRule")
    anchor = _exact_date(anchor_date, "anchor_date")

    if rule.unit is NoticeDayCountUnit.BUSINESS_DAYS:
        deadline_date = add_business_days(anchor, -rule.notice_period, calendar=calendar)
    elif rule.unit is NoticeDayCountUnit.CALENDAR_DAYS:
        deadline_date = anchor - timedelta(days=rule.notice_period)
    else:
        # HOURS notice relative to anchor midnight/cutoff
        tz = get_timezone(rule.timezone or "UTC")
        base_time = rule.cutoff_time or time(0, 0)
        return datetime.combine(anchor, base_time, tzinfo=tz) - timedelta(hours=rule.notice_period)

    if rule.cutoff_time is not None and rule.timezone is not None:
        tz = get_timezone(rule.timezone)
        return datetime.combine(deadline_date, rule.cutoff_time, tzinfo=tz)
    return deadline_date


def resolve_delivery_window(
    delivery: DeliveryConvention,
    period_spec: Any,
    *,
    convention: str = "EUROPEAN_POWER",
    product: str = "BASELOAD",
) -> DeliverySchedule:
    """Resolve a physical delivery schedule via ``calendar.delivery_periods``."""
    if not isinstance(delivery, DeliveryConvention):
        raise TypeError("delivery must be a DeliveryConvention")
    period = parse_period(period_spec, convention=convention)
    return delivery_schedule(period, product=product)


def resolve_historical_convention_and_calendar(
    convention_registry: ConventionRegistry,
    calendar_registry: CalendarRegistry,
    convention_id: str,
    calendar_id: str,
    *,
    effective_date: date,
    as_of: datetime | None = None,
    calendar_version: str | None = None,
) -> tuple[ConventionSpec, Any]:
    """Resolve historically aligned convention and calendar versions as of ``effective_date``."""
    eff = _exact_date(effective_date, "effective_date")
    spec = convention_registry.get_effective_version(convention_id, eff, as_of=as_of)
    cal = calendar_registry.get_calendar(
        calendar_id,
        version=calendar_version,
        on_date=eff,
        as_of=as_of,
    )
    return (spec, cal)


# ---------------------------------------------------------------------------
# 17.2 Units integration bridges
# ---------------------------------------------------------------------------


def calculate_contract_notional(
    price: Quantity | Decimal | int | str,
    quantity: Quantity | Decimal | int | str,
    *,
    price_unit: str | None = None,
    quantity_unit: str | None = None,
    contract_multiplier: Decimal | int | str = Decimal("1"),
    target_currency: str | None = None,
    rates: Mapping[tuple[str, str] | str, Any] | None = None,
    assay: Any = None,
    source_reference: Any = None,
    target_reference: Any = None,
) -> Quantity:
    """Compute dimensionally verified contract notional via ``commodex.core.units``.

    Verifies that ``price * quantity * contract_multiplier`` reduces strictly to currency.
    """
    p_qty = (
        price
        if isinstance(price, Quantity)
        else Q_(_decimal(price, "price"), parse_unit(price_unit))
    )
    q_qty = (
        quantity
        if isinstance(quantity, Quantity)
        else Q_(_decimal(quantity, "quantity"), parse_unit(quantity_unit))
    )
    mult = _decimal(contract_multiplier, "contract_multiplier")
    if mult <= 0:
        raise ValueError("contract_multiplier must be positive")

    # If assay/reference conversion is needed to align quantity to price denominator unit,
    # attempt direct product first, then assay conversion if dimensionality does not cancel.
    raw_notional = (p_qty * q_qty * mult).to_reduced_units()
    if not is_currency(raw_notional):
        # Extract denominator unit of price (unit with negative exponent)
        neg_units = [u for u, exp in p_qty._units.items() if exp < 0]
        if len(neg_units) == 1 and (assay is not None or source_reference is not None):
            aligned_q = convert(
                q_qty,
                neg_units[0],
                assay=assay,
                source_reference=source_reference,
                target_reference=target_reference,
            )
            raw_notional = (p_qty * aligned_q * mult).to_reduced_units()

    if not is_currency(raw_notional):
        raise ValueError(
            f"price ({p_qty.units}) * quantity ({q_qty.units}) did not reduce to a currency "
            f"(got {raw_notional.units})"
        )

    if target_currency is not None:
        return convert(
            raw_notional,
            target_currency.upper(),
            rates=rates,
            target_currency=target_currency.upper(),
        )
    return raw_notional


def convert_settlement_quantity(
    quantity: Quantity | Decimal | int | str,
    target_unit: str,
    *,
    source_unit: str | None = None,
    assay: Any = None,
    heat_content: Any = None,
    source_reference: Any = None,
    target_reference: Any = None,
    **kwargs: Any,
) -> Quantity:
    """Convert physical, gas, or energy settlement quantities via ``commodex.core.units.convert``."""
    qty = (
        quantity
        if isinstance(quantity, Quantity)
        else Q_(_decimal(quantity, "quantity"), parse_unit(source_unit))
    )
    return convert(
        qty,
        target_unit,
        assay=assay,
        heat_content=heat_content,
        source_reference=source_reference,
        target_reference=target_reference,
        **kwargs,
    )


def convert_quality_measurement(
    value: Decimal | int | str,
    source_unit: str,
    target_unit: str,
) -> Decimal:
    """Convert a physical quality assay measurement between units via ``commodex.core.units``."""
    val = _decimal(value, "value")
    converted = convert(Q_(val, source_unit), target_unit)
    return Decimal(str(converted.magnitude))


def power_settlement_energy(
    power: Quantity | Decimal | int | str,
    schedule: Any = None,
    *,
    hours: Decimal | int | str | None = None,
    mw_profile: tuple[Any, ...] | list[Any] | None = None,
    target_unit: str = "MWh",
) -> Quantity:
    """Convert electrical power (MW) to settlement energy (MWh) using ``units.temporal.power_to_energy``."""
    return power_to_energy(
        power,
        schedule,
        hours=hours,
        mw_profile=mw_profile,
        target_unit=target_unit,
    )


def freight_settlement_amount(
    rate: Quantity | Decimal | int | str,
    basis_quantity: Quantity | Decimal | int | str,
    *,
    rate_unit: str | None = None,
    basis_unit: str | None = None,
    distance: Quantity | Decimal | int | str | None = None,
    distance_unit: str | None = None,
    target_currency: str | None = None,
    rates: Mapping[tuple[str, str] | str, Any] | None = None,
) -> Quantity:
    """Compute freight settlement across time (USD/day), mass (USD/tonne), or mass-distance bases."""
    r_qty = rate if isinstance(rate, Quantity) else Q_(_decimal(rate, "rate"), parse_unit(rate_unit))
    b_qty = (
        basis_quantity
        if isinstance(basis_quantity, Quantity)
        else Q_(_decimal(basis_quantity, "basis_quantity"), parse_unit(basis_unit))
    )
    total = r_qty * b_qty
    if distance is not None:
        d_qty = (
            distance
            if isinstance(distance, Quantity)
            else Q_(_decimal(distance, "distance"), parse_unit(distance_unit))
        )
        total = total * d_qty
    total = total.to_reduced_units()
    if not is_currency(total):
        raise ValueError(
            f"Freight settlement dimensions did not reduce to currency (got {total.units})"
        )
    if target_currency is not None:
        return convert(
            total,
            target_currency.upper(),
            rates=rates,
            target_currency=target_currency.upper(),
        )
    return total


def collateral_remuneration_quantity(
    rule: CashCollateralRemunerationRule,
    principal: Decimal | int | str,
    benchmark_rate: Decimal | int | str,
    start_date: date,
    end_date: date,
) -> Quantity:
    """Compute cash-collateral interest accrual and return as a currency-typed ``units.Quantity``."""
    if not isinstance(rule, CashCollateralRemunerationRule):
        raise TypeError("rule must be a CashCollateralRemunerationRule")
    amount = rule.simple_interest_accrual(principal, benchmark_rate, start_date, end_date)
    return Q_(amount, rule.currency)

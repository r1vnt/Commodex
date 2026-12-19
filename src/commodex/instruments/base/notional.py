"""Contractual notional calculations, scaling, currency conversion, and validation (Section 16).

Notional is a reference measure of contractual scale—never to be confused with
settlement amount, fair value, or maximum loss.

Key guarantees (Section 16.5):
- Reference prices must be supplied explicitly.
- Contract multipliers / lot sizes are never applied twice.
- Quotation scaling (e.g., US cents/bushel or GBp/therm) is preserved accurately.
- Negative commodity prices are supported with explicit ``ReferencePriceSignMode``
  (``ABSOLUTE`` vs ``SIGNED``).
- Incompatible currencies are never aggregated without explicit FX conversion.
- Delta-adjusted notional requires an externally supplied delta (never computed here).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime
from decimal import Decimal
from enum import Enum, StrEnum
from fractions import Fraction
from typing import Any

from ...core.calendar.types import DeliveryPeriod, UTCTimestamp
from ..specifications.identifiers import _text
from ..specifications.quotation.price_scale import PriceScale
from .base import BaseInstrument
from .context import (
    InstrumentQuantityContext,
    _coerce_decimal,
    _coerce_ratio,
)
from .contract import InstrumentContract
from .direction import DirectionType, get_direction_sign
from .enums import ValidationSeverity
from .legs import EconomicDirection, _DIRECTION_SIGN as _LEG_DIR_SIGN
from .quantity import (
    BaseQuantityModel,
    FixedQuantity,
    IndexMultiplierQuantity,
    QuantityTarget,
    RateQuantity,
    ResolvedQuantity,
    _mul_exact,
    convert_quantity,
    resolve_contract_quantity,
    resolve_delivery_quantity,
)
from .types import (
    InstrumentLeg,
    InstrumentNotional,
    InstrumentQuantity,
    InstrumentValidationIssue,
    InstrumentValidationResult,
)

__all__ = (
    # Section 16.1 & 16.5 enums + unified InstrumentNotional
    "NotionalType",
    "ReferencePriceType",
    "ReferencePriceSignMode",
    "InstrumentNotional",
    # Section 16.4 — All 8 required public functions (+ delta-adjusted helper)
    "calculate_notional",
    "calculate_contract_notional",
    "calculate_gross_notional",
    "calculate_net_notional",
    "calculate_leg_notional",
    "calculate_period_notional",
    "convert_notional",
    "validate_notional",
    "calculate_delta_adjusted_notional",
)


class NotionalType(StrEnum):
    """Supported reference notional classifications (Section 16.1)."""

    PHYSICAL = "physical"
    MONETARY = "monetary"
    GROSS = "gross"
    NET = "net"
    SIGNED = "signed"
    PER_CONTRACT = "per_contract"
    PERIOD = "period"
    LEG = "leg"
    INDEX = "index"
    REFERENCE = "reference"
    MAXIMUM_CONTRACTUAL = "maximum_contractual"


class ReferencePriceType(StrEnum):
    """Explicit classification of the reference price used to compute notional."""

    FIXED = "fixed"
    CONTRACT_PRICE = "contract_price"
    SETTLEMENT = "settlement"
    SPOT = "spot"
    BENCHMARK = "benchmark"
    STRIKE = "strike"
    INDEX = "index"
    EXTERNAL = "external"


class ReferencePriceSignMode(StrEnum):
    """Explicit treatment of negative reference prices in notional computation (Section 16.5)."""

    ABSOLUTE = "absolute"
    SIGNED = "signed"


def _extract_denominator_unit(price_unit: str | None) -> str | None:
    """Extract the physical denominator unit from a quote unit like 'USD/bbl' or 'EUR/MWh'."""
    if not price_unit or "/" not in price_unit:
        return None
    parts = [p.strip() for p in price_unit.split("/", 1)]
    return parts[1] if len(parts) == 2 and parts[1] else None


def _resolve_notional_quantity(
    target: QuantityTarget | ResolvedQuantity,
    *,
    delivery_period: DeliveryPeriod | None = None,
    context: InstrumentQuantityContext | None = None,
    inputs: Mapping[str, Any] | None = None,
    formula_registry: Mapping[str, Callable[..., Decimal]] | None = None,
) -> ResolvedQuantity:
    """Resolve quantity WITHOUT double-applying lot size or contract multiplier."""
    if isinstance(target, ResolvedQuantity):
        return target
    if isinstance(target, InstrumentQuantity):
        # Guard against double-applying multiplier: if quantity is already set, use quantity directly!
        # Only multiply lot_size * multiplier if quantity is omitted.
        if target.quantity is not None:
            return ResolvedQuantity(
                amount=target.quantity,
                unit=target.unit or "",
                model="fixed",
                commodity_id=target.commodity_id,
            )
        if target.lot_size is not None and target.multiplier is not None:
            return ResolvedQuantity(
                amount=_mul_exact(target.lot_size, target.multiplier),
                unit=target.unit or "",
                model="fixed",
                commodity_id=target.commodity_id,
            )
        raise ValueError("Unresolved InstrumentQuantity: quantity is None")
    if delivery_period is not None:
        return resolve_delivery_quantity(
            target,
            delivery_period=delivery_period,
            context=context,
            inputs=inputs,
            formula_registry=formula_registry,
        )
    return resolve_contract_quantity(
        target,
        context=context,
        inputs=inputs,
        formula_registry=formula_registry,
    )


def _lookup_fx_rate(
    src_currency: str,
    dst_currency: str,
    fx_rates: Mapping[str, Decimal | Fraction] | None,
) -> Decimal | Fraction:
    s = src_currency.upper()
    d = dst_currency.upper()
    if s == d:
        return Decimal("1")
    if not fx_rates:
        raise ValueError(
            f"Cannot aggregate or convert incompatible currencies {s!r} and {d!r} without explicit fx_rates"
        )
    direct_keys = (f"{s}/{d}", f"{s}{d}")
    for key in direct_keys:
        if key in fx_rates:
            rate = _coerce_ratio(fx_rates[key], f"fx_rates[{key!r}]")
            if rate is None or rate <= 0:
                raise ValueError(f"FX rate for {key!r} must be strictly positive")
            return rate
    inverse_keys = (f"{d}/{s}", f"{d}{s}")
    for key in inverse_keys:
        if key in fx_rates:
            rate = _coerce_ratio(fx_rates[key], f"fx_rates[{key!r}]")
            if rate is None or rate <= 0:
                raise ValueError(f"FX rate for {key!r} must be strictly positive")
            return Fraction(1, 1) / (rate if isinstance(rate, Fraction) else Fraction(rate))
    raise ValueError(
        f"Missing explicit FX rate to convert {s!r} to {d!r}; incompatible currencies cannot be aggregated"
    )


# ---------------------------------------------------------------------------
# Section 16.4 — All 8 required public notional functions
# ---------------------------------------------------------------------------


def calculate_notional(
    target: QuantityTarget | ResolvedQuantity,
    *,
    reference_price: Decimal | int | str,
    currency: str,
    reference_price_type: ReferencePriceType | str = ReferencePriceType.EXTERNAL,
    quote_scale: PriceScale | Decimal | Fraction | int | str = Decimal("1"),
    price_unit: str | None = None,
    direction: DirectionType | str | None = None,
    price_sign_mode: ReferencePriceSignMode | str = ReferencePriceSignMode.ABSOLUTE,
    notional_type: NotionalType | str = NotionalType.MONETARY,
    basis: str = "contractual",
    effective_at: date | datetime | UTCTimestamp | None = None,
    delivery_period: DeliveryPeriod | None = None,
    context: InstrumentQuantityContext | None = None,
    inputs: Mapping[str, Any] | None = None,
    formula_registry: Mapping[str, Callable[..., Decimal]] | None = None,
) -> InstrumentNotional:
    """Compute reference notional ``N = (P_ref * quote_scale) * Q`` with explicit sign & unit handling."""
    if reference_price is None:
        raise ValueError("reference_price must be supplied explicitly to calculate notional")
    raw_price = _coerce_decimal(reference_price, "reference_price")
    assert raw_price is not None

    scale = quote_scale if isinstance(quote_scale, PriceScale) else None
    if scale is not None:
        from ...core.units.currencies import resolve_currency

        currency = resolve_currency(currency).code
        if scale.major_currency and scale.major_currency != currency:
            raise ValueError("Quotation scale and notional currency differ, supply an explicit conversion")
        quote_scale = scale.minor_unit_factor
    q_scale = _coerce_ratio(quote_scale, "quote_scale")
    if q_scale is None or q_scale <= 0:
        raise ValueError("quote_scale must be strictly positive")

    psm = (
        price_sign_mode
        if isinstance(price_sign_mode, ReferencePriceSignMode)
        else ReferencePriceSignMode(str(price_sign_mode).strip().lower())
    )
    nt = (
        notional_type
        if isinstance(notional_type, NotionalType)
        else NotionalType(str(notional_type).strip().lower())
    )
    rpt = (
        reference_price_type
        if isinstance(reference_price_type, ReferencePriceType)
        else ReferencePriceType(str(reference_price_type).strip().lower())
    )

    resolved_qty = _resolve_notional_quantity(
        target,
        delivery_period=delivery_period,
        context=context,
        inputs=inputs,
        formula_registry=formula_registry,
    )

    # Align physical quantity unit with quotation price denominator unit when compatible (e.g. kg vs tonne)
    qty_amount = resolved_qty.amount
    qty_unit = resolved_qty.unit
    price_denom_unit = _extract_denominator_unit(price_unit)
    if (
        price_denom_unit is not None
        and qty_unit
        and price_denom_unit.lower() != qty_unit.lower()
        and resolved_qty.physical_quantity is not None
    ):
        converted = convert_quantity(resolved_qty, price_denom_unit)
        qty_amount = converted.amount
        qty_unit = converted.unit

    if scale is not None:
        from .normalisation import normalise_price

        scaled_price = normalise_price(raw_price, scale)
    else:
        scaled_price = _mul_exact(raw_price, q_scale)
    eff_price = scaled_price.copy_abs() if psm is ReferencePriceSignMode.ABSOLUTE else scaled_price

    sign = 1
    is_signed = psm is ReferencePriceSignMode.SIGNED or nt in {NotionalType.SIGNED, NotionalType.NET, NotionalType.LEG}
    if direction is not None:
        if isinstance(direction, Enum) and not isinstance(direction, EconomicDirection):
            sign = get_direction_sign(direction)  # type: ignore[arg-type]
        else:
            dkey = _text(str(direction), "direction").lower()
            if dkey not in _LEG_DIR_SIGN:
                raise ValueError(f"Unrecognised direction {direction!r}")
            sign = _LEG_DIR_SIGN[dkey]
        is_signed = True
        if nt is NotionalType.MONETARY:
            nt = NotionalType.SIGNED

    notional_amount = _mul_exact(_mul_exact(eff_price, qty_amount), Decimal(sign))
    iq = InstrumentQuantity(quantity=qty_amount, unit=qty_unit, commodity_id=resolved_qty.commodity_id)

    return InstrumentNotional(
        amount=notional_amount,
        currency=currency,
        notional_basis=basis,
        basis=basis,
        notional_type=nt.value,
        quantity=iq,
        reference_price=raw_price,
        reference_price_type=rpt.value,
        price_unit=price_unit,
        quote_scale=q_scale,
        price_sign_mode=psm.value,
        is_signed=is_signed,
        effective_at=effective_at,  # type: ignore[arg-type]
    )


def calculate_contract_notional(
    instrument_or_contract: BaseInstrument | InstrumentContract | BaseQuantityModel,
    *,
    reference_price: Decimal | int | str,
    currency: str | None = None,
    contract_count: Decimal | Fraction | int | str = Decimal("1"),
    per_contract: bool = False,
    reference_price_type: ReferencePriceType | str = ReferencePriceType.EXTERNAL,
    quote_scale: PriceScale | Decimal | Fraction | int | str = Decimal("1"),
    price_unit: str | None = None,
    direction: DirectionType | str | None = None,
    price_sign_mode: ReferencePriceSignMode | str = ReferencePriceSignMode.ABSOLUTE,
    effective_at: date | datetime | UTCTimestamp | None = None,
    delivery_period: DeliveryPeriod | None = None,
    context: InstrumentQuantityContext | None = None,
    inputs: Mapping[str, Any] | None = None,
    formula_registry: Mapping[str, Callable[..., Decimal]] | None = None,
) -> InstrumentNotional:
    """Compute per-contract or multi-contract reference notional without double-applying multipliers."""
    cc = _coerce_ratio(contract_count, "contract_count")
    if cc is None or cc <= 0:
        raise ValueError("contract_count must be strictly positive")

    eff_currency = currency
    qty_source: Any
    if isinstance(instrument_or_contract, InstrumentContract):
        terms = instrument_or_contract.terms
        eff_currency = eff_currency or terms.currency or (
            terms.settlement_definition.settlement_currency if terms.settlement_definition else None
        )
        qty_source = terms.quantity if isinstance(terms.quantity, BaseQuantityModel) else terms.quantity_definition
    elif isinstance(instrument_or_contract, BaseInstrument):
        terms = instrument_or_contract.get_terms()
        eff_currency = eff_currency or terms.currency or (
            terms.settlement_definition.settlement_currency if terms.settlement_definition else None
        )
        qty_source = terms.quantity if isinstance(terms.quantity, BaseQuantityModel) else terms.quantity_definition
    elif isinstance(instrument_or_contract, BaseQuantityModel):
        qty_source = instrument_or_contract
        if eff_currency is None and isinstance(instrument_or_contract, IndexMultiplierQuantity):
            eff_currency = instrument_or_contract.currency
    else:
        raise TypeError(f"Unsupported contract notional source {type(instrument_or_contract).__name__}")

    if qty_source is None:
        raise ValueError("Cannot compute contract notional: no quantity model or quantity_definition present")
    if eff_currency is None:
        raise ValueError("currency must be supplied or present on the instrument/contract terms")

    # Resolve single-unit or embedded quantity carefully to avoid double-multiplying lot counts
    if per_contract and isinstance(qty_source, FixedQuantity):
        base_qty = ResolvedQuantity(
            amount=qty_source.quantity_per_lot,
            unit=qty_source.unit,
            model=qty_source.quantity_model,
            commodity_id=qty_source.commodity_id,
        )
    elif per_contract and isinstance(qty_source, RateQuantity):
        one_contract = RateQuantity(
            rate_per_contract=qty_source.rate_per_contract,
            rate_unit=qty_source.rate_unit,
            duration_unit=qty_source.duration_unit,
            unit=qty_source.unit,
            contract_count=Decimal("1"),
            delivery_period=delivery_period or qty_source.delivery_period,
            delivery_start=qty_source.delivery_start,
            delivery_end=qty_source.delivery_end,
            timezone=qty_source.timezone,
            duration_override=qty_source.duration_override,
            commodity_id=qty_source.commodity_id,
        )
        base_qty = one_contract.resolve(context=context, delivery_period=delivery_period, inputs=inputs)
    else:
        base_qty = _resolve_notional_quantity(
            qty_source,
            delivery_period=delivery_period,
            context=context,
            inputs=inputs,
            formula_registry=formula_registry,
        )

    effective_qty = (
        base_qty
        if per_contract or cc == 1
        else ResolvedQuantity(
            amount=_mul_exact(base_qty.amount, cc),
            unit=base_qty.unit,
            model=base_qty.model,
            commodity_id=base_qty.commodity_id,
        )
    )
    nt = NotionalType.PER_CONTRACT if per_contract else NotionalType.MONETARY
    return calculate_notional(
        effective_qty,
        reference_price=reference_price,
        currency=eff_currency,
        reference_price_type=reference_price_type,
        quote_scale=quote_scale,
        price_unit=price_unit,
        direction=direction,
        price_sign_mode=price_sign_mode,
        notional_type=nt,
        basis="per_contract" if per_contract else "contractual",
        effective_at=effective_at,
    )


def calculate_leg_notional(
    leg: InstrumentLeg,
    *,
    reference_price: Decimal | int | str,
    currency: str | None = None,
    reference_price_type: ReferencePriceType | str = ReferencePriceType.EXTERNAL,
    quote_scale: PriceScale | Decimal | Fraction | int | str = Decimal("1"),
    price_unit: str | None = None,
    signed: bool = True,
    price_sign_mode: ReferencePriceSignMode | str = ReferencePriceSignMode.ABSOLUTE,
    effective_at: date | datetime | UTCTimestamp | None = None,
) -> InstrumentNotional:
    """Calculate the notional scale of an individual :class:`InstrumentLeg`."""
    if not isinstance(leg, InstrumentLeg):
        raise TypeError("leg must be an InstrumentLeg instance")
    eff_cur = currency or leg.currency or (leg.notional.currency if leg.notional is not None else None)
    if eff_cur is None:
        raise ValueError(f"currency is required to calculate notional for leg {leg.leg_id!r}")
    if leg.quantity is None or leg.quantity.quantity is None:
        raise ValueError(f"Leg {leg.leg_id!r} has no resolved quantity to calculate notional")

    scaled_qty = ResolvedQuantity(
        amount=_mul_exact(leg.quantity.quantity, leg.ratio or Decimal("1")),
        unit=leg.quantity.unit or "",
        model="fixed",
        commodity_id=leg.quantity.commodity_id,
    )
    return calculate_notional(
        scaled_qty,
        reference_price=reference_price,
        currency=eff_cur,
        reference_price_type=reference_price_type,
        quote_scale=quote_scale,
        price_unit=price_unit or leg.quotation_basis,
        direction=leg.direction if signed else None,
        price_sign_mode=price_sign_mode,
        notional_type=NotionalType.LEG,
        basis=leg.ratio_basis or "leg",
        effective_at=effective_at,
    )


def calculate_period_notional(
    target: QuantityTarget,
    *,
    delivery_period: DeliveryPeriod,
    reference_price: Decimal | int | str,
    currency: str,
    reference_price_type: ReferencePriceType | str = ReferencePriceType.EXTERNAL,
    quote_scale: PriceScale | Decimal | Fraction | int | str = Decimal("1"),
    price_unit: str | None = None,
    direction: DirectionType | str | None = None,
    price_sign_mode: ReferencePriceSignMode | str = ReferencePriceSignMode.ABSOLUTE,
    effective_at: date | datetime | UTCTimestamp | None = None,
    context: InstrumentQuantityContext | None = None,
    inputs: Mapping[str, Any] | None = None,
    formula_registry: Mapping[str, Callable[..., Decimal]] | None = None,
) -> InstrumentNotional:
    """Compute delivery-period notional ``N = P_ref * sum(R_i * Delta t_i)`` over ``delivery_period``."""
    if not isinstance(delivery_period, DeliveryPeriod):
        raise TypeError("delivery_period must be a Core Calendar DeliveryPeriod")
    return calculate_notional(
        target,
        reference_price=reference_price,
        currency=currency,
        reference_price_type=reference_price_type,
        quote_scale=quote_scale,
        price_unit=price_unit,
        direction=direction,
        price_sign_mode=price_sign_mode,
        notional_type=NotionalType.PERIOD,
        basis="delivery_period",
        effective_at=effective_at,
        delivery_period=delivery_period,
        context=context,
        inputs=inputs,
        formula_registry=formula_registry,
    )


def convert_notional(
    notional: InstrumentNotional,
    target_currency: str,
    *,
    fx_rate: Decimal | Fraction | int | str,
) -> InstrumentNotional:
    """Convert ``notional`` to ``target_currency`` using exact strictly positive ``fx_rate``."""
    if not isinstance(notional, InstrumentNotional):
        raise TypeError("notional must be an InstrumentNotional instance")
    if notional.amount is None:
        raise ValueError("Cannot convert InstrumentNotional whose amount is None")
    dest = _text(target_currency, "target_currency").upper()
    rate = _coerce_ratio(fx_rate, "fx_rate")
    if rate is None or rate <= 0:
        raise ValueError("fx_rate must be strictly positive")
    if dest == notional.currency and rate == 1:
        return notional
    converted_amt = _mul_exact(notional.amount, rate)
    return InstrumentNotional(
        amount=converted_amt,
        currency=dest,
        notional_basis=notional.notional_basis,
        basis=notional.basis,
        notional_type=notional.notional_type,
        quantity=notional.quantity,
        reference_price=notional.reference_price,
        reference_price_type=notional.reference_price_type,
        price_unit=notional.price_unit,
        quote_scale=notional.quote_scale,
        price_sign_mode=notional.price_sign_mode,
        is_signed=notional.is_signed,
        fx_rate=rate,
        effective_at=notional.effective_at,
        parameters={**dict(notional.parameters), "original_currency": notional.currency},
    )


def _align_currencies(
    notionals: Iterable[InstrumentNotional],
    *,
    target_currency: str | None = None,
    fx_rates: Mapping[str, Decimal | Fraction] | None = None,
) -> tuple[str, list[InstrumentNotional]]:
    items = list(notionals)
    if not items:
        raise ValueError("At least one InstrumentNotional is required for aggregation")
    if any(not isinstance(n, InstrumentNotional) for n in items):
        raise TypeError("All items must be InstrumentNotional instances")
    if any(n.amount is None for n in items):
        raise ValueError("Cannot aggregate InstrumentNotional entries with amount=None")

    currencies = {n.currency for n in items}
    dest = _text(target_currency, "target_currency").upper() if target_currency is not None else next(iter(currencies))
    if len(currencies) > 1 and target_currency is None and not fx_rates:
        raise ValueError(
            f"Cannot aggregate incompatible currencies {sorted(currencies)!r} without target_currency and explicit fx_rates"
        )

    aligned: list[InstrumentNotional] = []
    for n in items:
        if n.currency == dest:
            aligned.append(n)
        else:
            rate = _lookup_fx_rate(n.currency, dest, fx_rates)
            aligned.append(convert_notional(n, dest, fx_rate=rate))
    return dest, aligned


def calculate_gross_notional(
    notionals: Iterable[InstrumentNotional],
    *,
    target_currency: str | None = None,
    fx_rates: Mapping[str, Decimal | Fraction] | None = None,
    effective_at: date | datetime | UTCTimestamp | None = None,
) -> InstrumentNotional:
    """Sum absolute amounts of eligible notionals (requiring explicit FX conversion for mixed currencies)."""
    dest, aligned = _align_currencies(notionals, target_currency=target_currency, fx_rates=fx_rates)
    total = sum((abs(n.amount) for n in aligned if n.amount is not None), Decimal("0"))
    return InstrumentNotional(
        amount=total,
        currency=dest,
        notional_basis="gross",
        basis="gross",
        notional_type=NotionalType.GROSS.value,
        is_signed=False,
        effective_at=effective_at,  # type: ignore[arg-type]
        parameters={"component_count": len(aligned)},
    )


def calculate_net_notional(
    notionals: Iterable[InstrumentNotional],
    *,
    target_currency: str | None = None,
    fx_rates: Mapping[str, Decimal | Fraction] | None = None,
    compatible_basis_only: bool = True,
    effective_at: date | datetime | UTCTimestamp | None = None,
) -> InstrumentNotional:
    """Compute net signed notional across compatible legs (requiring explicit FX conversion for mixed currencies)."""
    dest, aligned = _align_currencies(notionals, target_currency=target_currency, fx_rates=fx_rates)
    if compatible_basis_only:
        bases = {n.notional_basis for n in aligned}
        if len(bases) > 1:
            raise ValueError(
                f"Cannot net notionals with incompatible bases {sorted(bases)!r}; pass compatible_basis_only=False to override"
            )
    total = sum((n.amount for n in aligned if n.amount is not None), Decimal("0"))
    return InstrumentNotional(
        amount=total,
        currency=dest,
        notional_basis="net",
        basis="net",
        notional_type=NotionalType.NET.value,
        is_signed=True,
        effective_at=effective_at,  # type: ignore[arg-type]
        parameters={"component_count": len(aligned)},
    )


def calculate_delta_adjusted_notional(
    notional: InstrumentNotional,
    *,
    delta: Decimal | Fraction | int | str,
) -> InstrumentNotional:
    """Compute option delta-adjusted notional strictly from an externally supplied ``delta``."""
    if not isinstance(notional, InstrumentNotional):
        raise TypeError("notional must be an InstrumentNotional instance")
    if notional.amount is None:
        raise ValueError("Cannot compute delta-adjusted notional when base amount is None")
    if delta is None:
        raise ValueError("Option delta must be externally supplied; notional.py does not model option delta")
    d = _coerce_ratio(delta, "delta")
    assert d is not None
    if abs(d) > 1:
        raise ValueError("Externally supplied option delta must satisfy |delta| <= 1")
    adj = _mul_exact(notional.amount, d)
    return InstrumentNotional(
        amount=adj,
        currency=notional.currency,
        notional_basis="delta_adjusted",
        basis="delta_adjusted",
        notional_type=NotionalType.SIGNED.value,
        quantity=notional.quantity,
        reference_price=notional.reference_price,
        reference_price_type=notional.reference_price_type,
        price_unit=notional.price_unit,
        quote_scale=notional.quote_scale,
        price_sign_mode=notional.price_sign_mode,
        is_signed=True,
        effective_at=notional.effective_at,
        parameters={**dict(notional.parameters), "external_delta": d},
    )


def validate_notional(
    notional: InstrumentNotional,
    *,
    max_contractual_notional: Decimal | None = None,
) -> InstrumentValidationResult:
    """Validate structural coherence, sign discipline, and optional ceiling of an :class:`InstrumentNotional`."""
    if not isinstance(notional, InstrumentNotional):
        raise TypeError("notional must be an InstrumentNotional instance")

    issues: list[InstrumentValidationIssue] = []

    valid_types = {t.value for t in NotionalType}
    if notional.notional_type not in valid_types:
        issues.append(
            InstrumentValidationIssue(
                code="NOT_UNKNOWN_TYPE",
                severity=ValidationSeverity.ERROR,
                message=f"Unknown notional_type {notional.notional_type!r}",
                field_path="notional_type",
            )
        )

    if notional.amount is None:
        issues.append(
            InstrumentValidationIssue(
                code="NOT_AMOUNT_MISSING",
                severity=ValidationSeverity.ERROR,
                message="Notional amount is unresolved (None)",
                field_path="amount",
            )
        )
    else:
        if notional.notional_type in {NotionalType.GROSS.value, NotionalType.MAXIMUM_CONTRACTUAL.value} and notional.amount < 0:
            issues.append(
                InstrumentValidationIssue(
                    code="NOT_NEGATIVE_UNSIGNED_TYPE",
                    severity=ValidationSeverity.ERROR,
                    message=f"Notional type {notional.notional_type!r} cannot have a negative amount",
                    field_path="amount",
                )
            )
        if max_contractual_notional is not None:
            cap = _coerce_decimal(max_contractual_notional, "max_contractual_notional")
            assert cap is not None
            if abs(notional.amount) > cap:
                issues.append(
                    InstrumentValidationIssue(
                        code="NOT_EXCEEDS_MAXIMUM",
                        severity=ValidationSeverity.ERROR,
                        message=f"Notional |{notional.amount}| exceeds maximum_contractual_notional {cap}",
                        field_path="amount",
                    )
                )

    if notional.reference_price is not None and notional.reference_price_type is None:
        issues.append(
            InstrumentValidationIssue(
                code="NOT_REFERENCE_PRICE_TYPE_MISSING",
                severity=ValidationSeverity.WARNING,
                message="reference_price supplied without explicit reference_price_type",
                field_path="reference_price_type",
            )
        )

    has_errors = any(i.severity is ValidationSeverity.ERROR for i in issues)
    return InstrumentValidationResult(is_valid=not has_errors, issues=tuple(issues))

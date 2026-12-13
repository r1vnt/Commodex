"""Remaining exposure and notional input queries for downstream risk/portfolio engines (Section 23.3)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from ....core.calendar.types import DeliveryPeriod, UTCTimestamp
from ....core.conventions.day_count import calculate_remaining_delivery_fraction
from ...specifications.identifiers import InstrumentId, _text
from ..delivery.types import DeliveryObligationState, convert_delivery_quantity
from ..fixing.types import FixingState
from ..types import TemporalPoint, _opt_text, _temporal_point
from .events import LifecycleEventSource
from .remaining import (
    get_remaining_delivery_days,
    get_remaining_delivery_hours,
    get_remaining_fixings,
    get_remaining_gas_days,
    get_remaining_payments,
    get_remaining_quantity,
)

__all__ = (
    "RemainingNotionalInputs",
    "RemainingExposureSnapshot",
    "get_remaining_notional_inputs",
    "get_remaining_exposure",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RemainingNotionalInputs:
    """Structured inputs for downstream risk/notional valuation (delegating unit scaling to Core Units)."""

    remaining_quantity: Decimal
    quantity_unit: str
    contract_multiplier: Decimal
    effective_quantity: Decimal
    reference_price: Decimal | None = None
    price_unit: str | None = None
    currency: str | None = None
    indicative_notional: Decimal | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RemainingExposureSnapshot:
    """Consolidated remaining physical, fixing, payment, and notional exposure as of ``as_of``."""

    instrument_id: InstrumentId
    as_of: TemporalPoint
    remaining_delivery_days: int | None = None
    remaining_delivery_hours: Decimal | None = None
    remaining_gas_days: int | None = None
    remaining_delivery_fraction: Decimal | None = None
    remaining_quantity: Decimal | None = None
    quantity_unit: str | None = None
    remaining_fixings_count: int | None = None
    remaining_payments_count: int | None = None
    notional_inputs: RemainingNotionalInputs | None = None


def get_remaining_notional_inputs(
    *,
    remaining_quantity: Decimal | int,
    quantity_unit: str,
    contract_multiplier: Decimal | int = Decimal("1"),
    reference_price: Decimal | int | None = None,
    price_unit: str | None = None,
    currency: str | None = None,
    target_quantity_unit: str | None = None,
) -> RemainingNotionalInputs:
    """Compute exact remaining exposure quantity and indicative notional inputs via Core Units."""
    qty = Decimal(remaining_quantity) if isinstance(remaining_quantity, int) else remaining_quantity
    mult = Decimal(contract_multiplier) if isinstance(contract_multiplier, int) else contract_multiplier
    if not isinstance(qty, Decimal) or not qty.is_finite() or qty < 0:
        raise ValueError("remaining_quantity must be a finite non-negative Decimal")
    if not isinstance(mult, Decimal) or not mult.is_finite() or mult <= 0:
        raise ValueError("contract_multiplier must be a finite positive Decimal")

    unit = _text(quantity_unit, "quantity_unit")
    if target_quantity_unit is not None and target_quantity_unit != unit:
        qty = convert_delivery_quantity(qty, unit, target_quantity_unit)
        unit = _text(target_quantity_unit, "target_quantity_unit")

    effective_qty = qty * mult
    ref_px: Decimal | None = None
    notional: Decimal | None = None
    if reference_price is not None:
        ref_px = Decimal(reference_price) if isinstance(reference_price, int) else reference_price
        if not isinstance(ref_px, Decimal) or not ref_px.is_finite():
            raise ValueError("reference_price must be a finite Decimal")
        notional = effective_qty * ref_px

    return RemainingNotionalInputs(
        remaining_quantity=qty,
        quantity_unit=unit,
        contract_multiplier=mult,
        effective_quantity=effective_qty,
        reference_price=ref_px,
        price_unit=_opt_text(price_unit, "price_unit"),
        currency=_opt_text(currency, "currency"),
        indicative_notional=notional,
    )


def get_remaining_exposure(
    *,
    instrument_id: InstrumentId | str,
    as_of: date | datetime | UTCTimestamp,
    delivery_period: DeliveryPeriod | None = None,
    is_gas: bool = False,
    delivery_state: DeliveryObligationState | None = None,
    fixing_state: FixingState | None = None,
    lifecycle: LifecycleEventSource | None = None,
    reference_price: Decimal | int | None = None,
    price_unit: str | None = None,
    currency: str | None = None,
    contract_multiplier: Decimal | int = Decimal("1"),
) -> RemainingExposureSnapshot:
    """Assemble a complete :class:`RemainingExposureSnapshot` delegating math to Core engines."""
    inst = InstrumentId(instrument_id)
    ref = _temporal_point(as_of, "as_of")
    assert ref is not None

    rem_days: int | None = None
    rem_hours: Decimal | None = None
    rem_gas: int | None = None
    rem_frac: Decimal | None = None

    if delivery_period is not None:
        rem_days = get_remaining_delivery_days(delivery_period, as_of=ref)
        rem_hours = get_remaining_delivery_hours(delivery_period, as_of=ref)
        if is_gas:
            rem_gas = get_remaining_gas_days(delivery_period, as_of=ref)
        if type(ref) is date:
            ref_utc = UTCTimestamp(
                datetime(ref.year, ref.month, ref.day, 0, 0, tzinfo=ZoneInfo(delivery_period.timezone))
            )
        else:
            ref_utc = ref
        rem_frac = calculate_remaining_delivery_fraction(delivery_period, ref_utc)

    rem_qty: Decimal | None = None
    qty_unit: str | None = None
    notional_inputs: RemainingNotionalInputs | None = None
    if delivery_state is not None:
        rem_qty = get_remaining_quantity(delivery_state)
        qty_unit = delivery_state.quantity_unit
        notional_inputs = get_remaining_notional_inputs(
            remaining_quantity=rem_qty,
            quantity_unit=qty_unit,
            contract_multiplier=contract_multiplier,
            reference_price=reference_price,
            price_unit=price_unit,
            currency=currency,
        )

    rem_fixings: int | None = None
    if fixing_state is not None:
        rem_fixings = len(get_remaining_fixings(fixing_state))
    elif lifecycle is not None:
        rem_fixings = len(get_remaining_fixings(lifecycle, as_of=ref))

    rem_payments: int | None = None
    if lifecycle is not None:
        rem_payments = len(get_remaining_payments(lifecycle, as_of=ref))

    return RemainingExposureSnapshot(
        instrument_id=inst,
        as_of=ref,
        remaining_delivery_days=rem_days,
        remaining_delivery_hours=rem_hours,
        remaining_gas_days=rem_gas,
        remaining_delivery_fraction=rem_frac,
        remaining_quantity=rem_qty,
        quantity_unit=qty_unit,
        remaining_fixings_count=rem_fixings,
        remaining_payments_count=rem_payments,
        notional_inputs=notional_inputs,
    )

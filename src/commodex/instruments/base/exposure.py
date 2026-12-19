"""Contractual economic exposure representation and lifecycle-aware remaining exposure (Section 17).

Represents static/contractual exposure (physical quantity, energy, mass, rate,
currency, benchmark, delivery period, location, grade, storage, capacity,
contingent, multi-leg) rather than model-dependent risk sensitivities
(option delta, gamma, vega, VaR, Expected Shortfall).

Crucially preserves the Section 17.4 boundary: an option on 100 futures contracts
is flagged ``is_contingent=True, is_linear=False`` and is NEVER silently merged
into an unconditional linear futures exposure.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction
from typing import Any

from ...core.calendar.types import DateRange, DeliveryPeriod
from ...core.conventions.day_count import count_delivery_hours
from ...core.units.registry import parse_unit
from ...core.units.types import ExposureQuantity
from ..lifecycle.enums import LifecycleEventStatus, LifecycleEventType
from ..lifecycle.queries.remaining import get_remaining_delivery_hours
from ..lifecycle.types import LifecycleSnapshot
from ..specifications.identifiers import _text
from .base import BaseInstrument, CompositeInstrument
from .classification import _extract_currencies, classify_instrument
from .context import InstrumentExposureContext, _coerce_decimal
from .contract import InstrumentContract
from .enums import InstrumentCapability, InstrumentType, UnderlyingType
from .legs import get_leg_exposure
from .quantity import (
    BaseQuantityModel,
    QuantityModel,
    RateQuantity,
    ResolvedQuantity,
    convert_quantity,
    resolve_contract_quantity,
    resolve_delivery_quantity,
)
from .references import GradeReference, LocationReference
from .types import InstrumentExposure, UnderlyingReference

__all__ = (
    # Section 17.1 & 17.2
    "ExposureType",
    "InstrumentExposure",
    # Section 17.3 — All 10 required public functions
    "get_contractual_exposure",
    "get_physical_exposure",
    "get_benchmark_exposure",
    "get_currency_exposure",
    "get_delivery_exposure",
    "get_leg_exposures",
    "aggregate_compatible_exposures",
    "normalise_exposure",
    "get_contingent_exposures",
    "get_remaining_exposure",
)


class ExposureType(StrEnum):
    """Contractual exposure categories (Section 17.1)."""

    PHYSICAL_QUANTITY = "physical_quantity"
    ENERGY = "energy"
    MASS = "mass"
    RATE = "rate"
    CURRENCY = "currency"
    BENCHMARK = "benchmark"
    DELIVERY_PERIOD = "delivery_period"
    LOCATION = "location"
    GRADE = "grade"
    STORAGE = "storage"
    CAPACITY = "capacity"
    CONTINGENT = "contingent"
    MULTI_LEG = "multi_leg"


_PHYSICAL_EXPOSURE_TYPES: frozenset[str] = frozenset(
    {
        ExposureType.PHYSICAL_QUANTITY.value,
        ExposureType.ENERGY.value,
        ExposureType.MASS.value,
        ExposureType.RATE.value,
        ExposureType.DELIVERY_PERIOD.value,
        ExposureType.LOCATION.value,
        ExposureType.GRADE.value,
        ExposureType.STORAGE.value,
        ExposureType.CAPACITY.value,
    }
)

_TERMINAL_STATES: frozenset[str] = frozenset(
    {"completed", "terminated", "cancelled", "archived", "discharged", "lapsed"}
)

_DELIVERY_PROGRESS_EVENT_TYPES: frozenset[str] = frozenset(
    {
        LifecycleEventType.PARTIAL_DELIVERY.value,
        LifecycleEventType.PHYSICAL_SETTLEMENT.value,
        LifecycleEventType.DELIVERY_END.value,
    }
)


def _infer_dimensional_exposure_type(
    unit: str | None,
    *,
    instrument_type: InstrumentType | None = None,
    is_contingent: bool = False,
) -> ExposureType:
    if is_contingent:
        return ExposureType.CONTINGENT
    if instrument_type is InstrumentType.STORAGE:
        return ExposureType.STORAGE
    if instrument_type in {InstrumentType.CAPACITY, InstrumentType.TRANSPORTATION}:
        return ExposureType.CAPACITY
    if unit:
        try:
            u = parse_unit(unit)
            dim_str = str(u.dimensionality)
            if u.dimensionality == parse_unit("MWh").dimensionality:
                return ExposureType.ENERGY
            if u.dimensionality == parse_unit("MW").dimensionality:
                return ExposureType.RATE
            if u.dimensionality == parse_unit("tonne").dimensionality:
                return ExposureType.MASS
            if "mass" in dim_str and "length" not in dim_str and "time" not in dim_str:
                return ExposureType.MASS
        except Exception:
            pass
    return ExposureType.PHYSICAL_QUANTITY


def _extract_delivery_period(
    target: BaseInstrument | InstrumentContract,
    explicit: DeliveryPeriod | None = None,
) -> DeliveryPeriod | None:
    if explicit is not None:
        return explicit
    terms = target.terms if isinstance(target, InstrumentContract) else target.get_terms()
    if terms.delivery is not None and terms.delivery.delivery_start is not None and terms.delivery.delivery_end is not None:
        tz = "UTC"
        if terms.delivery.location_reference is not None and terms.delivery.location_reference.timezone:
            tz = terms.delivery.location_reference.timezone
        return DeliveryPeriod(
            interval=DateRange(terms.delivery.delivery_start, terms.delivery.delivery_end + timedelta(days=1)),
            timezone=tz,
        )
    if isinstance(terms.quantity, RateQuantity):
        if terms.quantity.delivery_period is not None:
            return terms.quantity.delivery_period
        if terms.quantity.delivery_start is not None and terms.quantity.delivery_end is not None:
            return DeliveryPeriod(
                interval=DateRange(terms.quantity.delivery_start, terms.quantity.delivery_end + timedelta(days=1)),
                timezone=terms.quantity.timezone,
            )
    return None


def _extract_location_and_grade(
    target: BaseInstrument | InstrumentContract,
) -> tuple[LocationReference | None, GradeReference | None]:
    terms = target.terms if isinstance(target, InstrumentContract) else target.get_terms()
    if terms.delivery is not None:
        return terms.delivery.location_reference, terms.delivery.grade_reference
    return None, None


def _try_resolve_qty(
    target: BaseInstrument | InstrumentContract,
    *,
    delivery_period: DeliveryPeriod | None = None,
    context: InstrumentExposureContext | None = None,
    inputs: Mapping[str, Any] | None = None,
) -> tuple[Decimal | None, str | None]:
    terms = target.terms if isinstance(target, InstrumentContract) else target.get_terms()
    q_ctx = context.quantity_context if context is not None else None
    if isinstance(terms.quantity, BaseQuantityModel):
        try:
            res = (
                resolve_delivery_quantity(terms.quantity, delivery_period=delivery_period, context=q_ctx, inputs=inputs)
                if delivery_period is not None
                else resolve_contract_quantity(terms.quantity, context=q_ctx, inputs=inputs)
            )
            return res.amount, res.unit
        except ValueError:
            return None, terms.quantity.unit
    if terms.quantity_definition is not None:
        return terms.quantity_definition.quantity, terms.quantity_definition.unit
    return None, None


def _scale_decimal(value: Decimal, factor: Decimal | Fraction) -> Decimal:
    if isinstance(factor, Decimal):
        return value * factor
    return (value * Decimal(factor.numerator)) / Decimal(factor.denominator)


# ---------------------------------------------------------------------------
# Section 17.3 — All 10 required public functions
# ---------------------------------------------------------------------------


def get_leg_exposures(
    target: BaseInstrument | InstrumentContract,
    *,
    delivery_period: DeliveryPeriod | None = None,
    context: InstrumentExposureContext | None = None,
    inputs: Mapping[str, Any] | None = None,
) -> tuple[InstrumentExposure, ...]:
    """Extract per-leg or per-component contractual exposures without losing leg independence."""
    if isinstance(target, CompositeInstrument):
        out: list[InstrumentExposure] = []
        for comp, weight in zip(target.components, target.component_weights):
            comp_exps = get_contractual_exposure(
                comp,
                delivery_period=delivery_period,
                context=context,
                inputs=inputs,
            )
            for exp in comp_exps:
                scaled_amt = _scale_decimal(exp.quantity_amount, weight) if exp.quantity_amount is not None else None
                out.append(
                    InstrumentExposure(
                        exposure_id=f"{target.instrument_id}:{exp.exposure_id}",
                        underlying_reference=exp.underlying_reference,
                        direction="short" if (weight < 0 and exp.direction == "long") else ("long" if (weight < 0 and exp.direction == "short") else exp.direction),
                        quantity_amount=scaled_amt,
                        unit=exp.unit,
                        delivery_period=exp.delivery_period,
                        currency=exp.currency,
                        location_reference=exp.location_reference,
                        grade_reference=exp.grade_reference,
                        exposure_type=exp.exposure_type,
                        is_contingent=exp.is_contingent,
                        ratio=exp.ratio,
                        exposure_basis=exp.exposure_basis,
                        is_linear=exp.is_linear,
                        parameters=dict(exp.parameters),
                    )
                )
        return tuple(out)

    terms = target.terms if isinstance(target, InstrumentContract) else target.get_terms()
    loc, grade = _extract_location_and_grade(target)
    results: list[InstrumentExposure] = []
    for lg in terms.legs:
        leg_dp = delivery_period
        if leg_dp is None and lg.delivery_start is not None and lg.delivery_end is not None:
            leg_dp = DeliveryPeriod(interval=DateRange(lg.delivery_start, lg.delivery_end + timedelta(days=1)))
        for exp in get_leg_exposure(lg):
            is_cont = exp.is_contingent or not exp.is_linear or lg.leg_type in {"option", "contingent"}
            et = _infer_dimensional_exposure_type(exp.unit, is_contingent=is_cont)
            results.append(
                InstrumentExposure(
                    exposure_id=exp.exposure_id,
                    underlying_reference=exp.underlying_reference,
                    direction=exp.direction,
                    quantity_amount=exp.quantity_amount,
                    unit=exp.unit,
                    delivery_period=leg_dp,
                    currency=exp.currency,
                    location_reference=loc,
                    grade_reference=grade,
                    exposure_type=et.value,
                    is_contingent=is_cont,
                    ratio=exp.ratio,
                    exposure_basis=exp.exposure_basis,
                    is_linear=exp.is_linear and not is_cont,
                    parameters=dict(exp.parameters),
                )
            )
    return tuple(results)


def get_contractual_exposure(
    target: BaseInstrument | InstrumentContract,
    *,
    delivery_period: DeliveryPeriod | None = None,
    context: InstrumentExposureContext | None = None,
    inputs: Mapping[str, Any] | None = None,
) -> tuple[InstrumentExposure, ...]:
    """Return all contractual exposures of an instrument or contract (preserving option contingency)."""
    if not isinstance(target, (BaseInstrument, InstrumentContract)):
        raise TypeError("target must be a BaseInstrument or InstrumentContract")

    if isinstance(target, CompositeInstrument) and (context is None or context.decompose_composite):
        return get_leg_exposures(target, delivery_period=delivery_period, context=context, inputs=inputs)

    terms = target.terms if isinstance(target, InstrumentContract) else target.get_terms()
    if terms.legs:
        return get_leg_exposures(target, delivery_period=delivery_period, context=context, inputs=inputs)

    dp = _extract_delivery_period(target, explicit=delivery_period)
    loc, grade = _extract_location_and_grade(target)
    qty_amt, qty_unit = _try_resolve_qty(target, delivery_period=dp, context=context, inputs=inputs)

    if isinstance(target, BaseInstrument):
        cls = classify_instrument(target)
        it = target.get_instrument_type()
        underlyings = target.get_underlyings()
        is_cont = cls.is_contingent or it is InstrumentType.OPTION or InstrumentCapability.NON_LINEAR in target.get_capabilities()
        is_lin = not is_cont and cls.economic_structure is not None and cls.economic_structure.value == "linear"
        cur = terms.currency or (
            terms.settlement_definition.settlement_currency if terms.settlement_definition else None
        )
    else:
        it = None
        underlyings = (
            terms.underlying.underlying_references
            if terms.underlying is not None and hasattr(terms.underlying, "underlying_references")
            else ()
        )
        is_cont = bool(terms.optionalities) or terms.optionality is not None
        is_lin = not is_cont
        cur = terms.currency or (
            terms.settlement_definition.settlement_currency if terms.settlement_definition else None
        )

    if not underlyings:
        # Synthesise a contractual commodity/instrument reference from terms if quantity/delivery exists
        if qty_amt is None and dp is None and loc is None:
            return ()
        fallback_ref = UnderlyingReference(
            reference_id=(
                str(target.instrument_id)
                if isinstance(target, BaseInstrument)
                else str(target.instrument_reference.instrument_id)
            ),
            underlying_type=UnderlyingType.COMMODITY,
            unit=qty_unit,
            currency=cur,
        )
        underlyings = (fallback_ref,)

    exposures: list[InstrumentExposure] = []
    for u in underlyings:
        et = _infer_dimensional_exposure_type(qty_unit or u.unit, instrument_type=it, is_contingent=is_cont)
        exposures.append(
            InstrumentExposure(
                underlying_reference=u,
                quantity_amount=qty_amt,
                unit=qty_unit or u.unit,
                delivery_period=dp,
                currency=cur or u.currency,
                location_reference=loc,
                grade_reference=grade,
                exposure_type=et.value,
                is_contingent=is_cont,
                is_linear=is_lin,
            )
        )
    return tuple(exposures)


def get_physical_exposure(
    target: BaseInstrument | InstrumentContract,
    *,
    delivery_period: DeliveryPeriod | None = None,
    context: InstrumentExposureContext | None = None,
    inputs: Mapping[str, Any] | None = None,
) -> tuple[InstrumentExposure, ...]:
    """Return physical commodity delivery/storage/capacity exposures (empty for cash-only instruments)."""
    if isinstance(target, BaseInstrument):
        cls = classify_instrument(target)
        if not cls.has_delivery_exposure and not cls.is_physical:
            return ()
    else:
        sd = target.terms.settlement_definition
        if sd is not None and sd.settlement_method in {"cash", "net_cash", "gross_cash"} and sd.delivery_mechanism is None:
            return ()

    all_exps = get_contractual_exposure(target, delivery_period=delivery_period, context=context, inputs=inputs)
    return tuple(e for e in all_exps if e.exposure_type in _PHYSICAL_EXPOSURE_TYPES or e.is_contingent)


def get_benchmark_exposure(
    target: BaseInstrument | InstrumentContract,
) -> tuple[InstrumentExposure, ...]:
    """Return contractual benchmark price-assessment exposures."""
    terms = target.terms if isinstance(target, InstrumentContract) else target.get_terms()
    seen: dict[str, InstrumentExposure] = {}

    if terms.pricing is not None and getattr(terms.pricing, "benchmark_reference", None) is not None:
        br = terms.pricing.benchmark_reference
        u = UnderlyingReference(
            reference_id=br.benchmark_id,
            underlying_type=UnderlyingType.BENCHMARK,
            commodity_id=br.commodity_id,
            benchmark_id=br.benchmark_id,
            unit=br.unit,
            currency=br.currency,
        )
        seen.setdefault(
            br.benchmark_id,
            InstrumentExposure(
                underlying_reference=u,
                currency=br.currency or terms.currency,
                unit=br.unit,
                exposure_type=ExposureType.BENCHMARK.value,
            ),
        )

    if isinstance(target, BaseInstrument):
        for u in target.get_underlyings():
            if u.underlying_type in {UnderlyingType.BENCHMARK, UnderlyingType.INDEX} or u.benchmark_id is not None:
                key = u.benchmark_id or u.reference_id
                seen.setdefault(
                    key,
                    InstrumentExposure(
                        underlying_reference=u,
                        currency=u.currency or terms.currency,
                        unit=u.unit,
                        exposure_type=ExposureType.BENCHMARK.value,
                    ),
                )
        for obs in target.get_required_observations():
            if "benchmark" in obs.observation_type or "fixing" in obs.observation_type:
                u = UnderlyingReference(
                    reference_id=obs.reference_id,
                    underlying_type=UnderlyingType.BENCHMARK,
                    benchmark_id=obs.reference_id,
                    unit=obs.unit,
                    currency=obs.currency,
                )
                seen.setdefault(
                    obs.reference_id,
                    InstrumentExposure(
                        underlying_reference=u,
                        currency=obs.currency or terms.currency,
                        unit=obs.unit,
                        exposure_type=ExposureType.BENCHMARK.value,
                    ),
                )

    return tuple(seen[k] for k in sorted(seen))


def get_currency_exposure(
    target: BaseInstrument | InstrumentContract,
    *,
    base_currency: str | None = None,
) -> tuple[InstrumentExposure, ...]:
    """Return contractual currency exposures (optionally filtered against ``base_currency``)."""
    if isinstance(target, BaseInstrument):
        currencies = _extract_currencies(target)
    else:
        currencies = set()
        if target.terms.currency:
            currencies.add(target.terms.currency.upper())
        if target.terms.currency_terms is not None and hasattr(target.terms.currency_terms, "all_currencies"):
            currencies.update(target.terms.currency_terms.all_currencies)
        if target.terms.settlement_definition and target.terms.settlement_definition.settlement_currency:
            currencies.add(target.terms.settlement_definition.settlement_currency.upper())

    base = _text(base_currency, "base_currency").upper() if base_currency is not None else None
    out: list[InstrumentExposure] = []
    for cur in sorted(currencies):
        if base is not None and cur == base:
            continue
        u = UnderlyingReference(
            reference_id=f"CCY:{cur}",
            underlying_type=UnderlyingType.EXTERNAL,
            currency=cur,
        )
        out.append(
            InstrumentExposure(
                exposure_id=f"EXP:CCY:{cur}",
                underlying_reference=u,
                currency=cur,
                exposure_type=ExposureType.CURRENCY.value,
            )
        )
    return tuple(out)


def get_delivery_exposure(
    target: BaseInstrument | InstrumentContract,
    *,
    delivery_period: DeliveryPeriod | None = None,
    context: InstrumentExposureContext | None = None,
    inputs: Mapping[str, Any] | None = None,
) -> tuple[InstrumentExposure, ...]:
    """Return delivery-period, location, and grade exposures for physically deliverable instruments."""
    phys = get_physical_exposure(target, delivery_period=delivery_period, context=context, inputs=inputs)
    dp = _extract_delivery_period(target, explicit=delivery_period)
    loc, grade = _extract_location_and_grade(target)
    out: list[InstrumentExposure] = []
    for exp in phys:
        eff_dp = exp.delivery_period or dp
        eff_loc = exp.location_reference or loc
        eff_grade = exp.grade_reference or grade
        et = (
            ExposureType.DELIVERY_PERIOD.value
            if eff_dp is not None
            else (ExposureType.LOCATION.value if eff_loc is not None else exp.exposure_type)
        )
        out.append(
            InstrumentExposure(
                exposure_id=f"{exp.exposure_id}:DELIVERY",
                underlying_reference=exp.underlying_reference,
                direction=exp.direction,
                quantity_amount=exp.quantity_amount,
                unit=exp.unit,
                delivery_period=eff_dp,
                currency=exp.currency,
                location_reference=eff_loc,
                grade_reference=eff_grade,
                exposure_type=et,
                is_contingent=exp.is_contingent,
                ratio=exp.ratio,
                exposure_basis=exp.exposure_basis,
                is_linear=exp.is_linear,
                parameters=dict(exp.parameters),
            )
        )
    return tuple(out)


def get_contingent_exposures(
    target: BaseInstrument | InstrumentContract | Iterable[InstrumentExposure],
    *,
    delivery_period: DeliveryPeriod | None = None,
    context: InstrumentExposureContext | None = None,
    inputs: Mapping[str, Any] | None = None,
) -> tuple[InstrumentExposure, ...]:
    """Return only contingent/optional contractual exposures (strictly separate from linear exposure)."""
    exps = (
        get_contractual_exposure(target, delivery_period=delivery_period, context=context, inputs=inputs)
        if isinstance(target, (BaseInstrument, InstrumentContract))
        else tuple(target)
    )
    return tuple(e for e in exps if e.is_contingent or e.exposure_type == ExposureType.CONTINGENT.value)


def normalise_exposure(
    exposure: InstrumentExposure,
    *,
    target_unit: str | None = None,
) -> InstrumentExposure:
    """Normalise an :class:`InstrumentExposure`'s units and dimensional exposure classification."""
    if not isinstance(exposure, InstrumentExposure):
        raise TypeError("exposure must be an InstrumentExposure instance")

    amt = exposure.quantity_amount
    unit = exposure.unit
    if target_unit is not None and amt is not None and unit is not None and unit.lower() != target_unit.lower():
        sign = Decimal("-1") if amt < 0 else Decimal("1")
        conv = convert_quantity(
            ResolvedQuantity(amount=abs(amt), unit=unit, model=QuantityModel.FIXED),
            target_unit,
        )
        amt = conv.amount * sign
        unit = conv.unit

    et = exposure.exposure_type
    if et == ExposureType.PHYSICAL_QUANTITY.value and unit is not None:
        et = _infer_dimensional_exposure_type(unit, is_contingent=exposure.is_contingent).value

    return InstrumentExposure(
        exposure_id=exposure.exposure_id,
        underlying_reference=exposure.underlying_reference,
        direction=exposure.direction,
        quantity_amount=amt,
        unit=unit,
        delivery_period=exposure.delivery_period,
        currency=exposure.currency,
        location_reference=exposure.location_reference,
        grade_reference=exposure.grade_reference,
        exposure_type=et,
        is_contingent=exposure.is_contingent,
        ratio=exposure.ratio,
        exposure_basis=exposure.exposure_basis,
        is_linear=exposure.is_linear,
        parameters=dict(exposure.parameters),
    )


def _compatibility_key(
    exp: InstrumentExposure,
    *,
    allow_cross_period: bool,
) -> tuple[Any, ...]:
    dp_key = None
    if not allow_cross_period and exp.delivery_period is not None and hasattr(exp.delivery_period, "interval"):
        dp_key = (
            exp.delivery_period.interval.start.isoformat(),
            exp.delivery_period.interval.end.isoformat(),
            getattr(exp.delivery_period, "timezone", "UTC"),
        )
    loc_key = str(exp.location_reference.location_id) if exp.location_reference is not None else None
    grade_key = str(exp.grade_reference.grade_id) if exp.grade_reference is not None else None
    # Group strictly by (underlying, is_contingent, is_linear, currency, location, grade, period, exposure_type)
    # Contingent/non-linear option exposures NEVER merge with linear futures exposures!
    return (
        exp.underlying_reference.reference_id,
        exp.is_contingent,
        exp.is_linear,
        exp.currency,
        loc_key,
        grade_key,
        dp_key,
        exp.exposure_type,
    )


def aggregate_compatible_exposures(
    exposures: Iterable[InstrumentExposure],
    *,
    target_unit: str | None = None,
    allow_cross_period: bool = False,
) -> tuple[InstrumentExposure, ...]:
    """Aggregate ONLY compatible exposures; contingent/non-linear and distinct hubs/grades/currencies remain separate."""
    items = [normalise_exposure(e, target_unit=target_unit) for e in exposures]
    grouped: dict[tuple[Any, ...], list[InstrumentExposure]] = {}
    order: list[tuple[Any, ...]] = []
    for e in items:
        key = _compatibility_key(e, allow_cross_period=allow_cross_period)
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        grouped[key].append(e)

    aggregated: list[InstrumentExposure] = []
    for key in order:
        bucket = grouped[key]
        if len(bucket) == 1:
            aggregated.append(bucket[0])
            continue
        first = bucket[0]
        base_unit = target_unit or first.unit
        total: Decimal | None = Decimal("0") if any(e.quantity_amount is not None for e in bucket) else None
        for e in bucket:
            if e.quantity_amount is None:
                continue
            assert total is not None
            if base_unit is not None and e.unit is not None and e.unit.lower() != base_unit.lower():
                conv = normalise_exposure(e, target_unit=base_unit)
                assert conv.quantity_amount is not None
                total += conv.quantity_amount
            else:
                total += e.quantity_amount

        direction = first.direction
        if total is not None:
            direction = "short" if total < 0 else "long"
        aggregated.append(
            InstrumentExposure(
                exposure_id=f"AGG:{first.underlying_reference.reference_id}:{first.exposure_type}",
                underlying_reference=first.underlying_reference,
                direction=direction,
                quantity_amount=total,
                unit=base_unit,
                delivery_period=first.delivery_period if not allow_cross_period else None,
                currency=first.currency,
                location_reference=first.location_reference,
                grade_reference=first.grade_reference,
                exposure_type=first.exposure_type,
                is_contingent=first.is_contingent,
                is_linear=first.is_linear,
                parameters={"aggregated_count": len(bucket)},
            )
        )
    return tuple(aggregated)


def get_remaining_exposure(
    target: BaseInstrument | InstrumentContract,
    *,
    lifecycle_snapshot: LifecycleSnapshot,
    delivery_period: DeliveryPeriod | None = None,
    context: InstrumentExposureContext | None = None,
    inputs: Mapping[str, Any] | None = None,
) -> tuple[InstrumentExposure, ...]:
    """Compute remaining contractual exposure by consuming a :class:`LifecycleSnapshot` (Section 17.3)."""
    if not isinstance(lifecycle_snapshot, LifecycleSnapshot):
        raise TypeError("lifecycle_snapshot must be a LifecycleSnapshot instance")

    state_str = str(lifecycle_snapshot.state.state).strip().lower()
    if state_str in _TERMINAL_STATES:
        return ()

    # Check if an option lapse or full discharge event is completed in the snapshot
    for ev in lifecycle_snapshot.events:
        if str(ev.status) in {LifecycleEventStatus.COMPLETED.value, LifecycleEventStatus.OCCURRED.value}:
            if str(ev.event_type) in {
                LifecycleEventType.LAPSE.value,
                LifecycleEventType.DISCHARGE.value,
                LifecycleEventType.COMPLETION.value,
                LifecycleEventType.CANCELLATION.value,
            }:
                return ()

    base_exps = get_contractual_exposure(target, delivery_period=delivery_period, context=context, inputs=inputs)
    if not base_exps:
        return ()

    # Sum confirmed delivered/accepted quantities recorded in the snapshot
    delivered_total = Decimal("0")
    for ev in lifecycle_snapshot.events:
        if str(ev.status) in {LifecycleEventStatus.COMPLETED.value, LifecycleEventStatus.OCCURRED.value}:
            if str(ev.event_type) in _DELIVERY_PROGRESS_EVENT_TYPES:
                raw_q = ev.payload.get("accepted_quantity") or ev.payload.get("delivered_quantity") or ev.payload.get("quantity")
                if raw_q is not None:
                    dec_q = _coerce_decimal(raw_q, "delivered_quantity")
                    if dec_q is not None and dec_q > 0:
                        delivered_total += dec_q

    as_of_date = lifecycle_snapshot.as_of.value.date()
    remaining_out: list[InstrumentExposure] = []
    for exp in base_exps:
        rem_amt = exp.quantity_amount
        if rem_amt is not None:
            sign = Decimal("-1") if rem_amt < 0 else Decimal("1")
            abs_orig = abs(rem_amt)
            if delivered_total > 0:
                abs_rem = max(Decimal("0"), abs_orig - delivered_total)
            elif exp.delivery_period is not None and isinstance(exp.delivery_period, DeliveryPeriod):
                total_h = Decimal(count_delivery_hours(exp.delivery_period))
                rem_h = get_remaining_delivery_hours(exp.delivery_period, as_of=as_of_date)
                abs_rem = (abs_orig * rem_h) / total_h if total_h > 0 else Decimal("0")
            else:
                abs_rem = abs_orig
            rem_amt = abs_rem * sign

        remaining_out.append(
            InstrumentExposure(
                exposure_id=f"{exp.exposure_id}:REMAINING",
                underlying_reference=exp.underlying_reference,
                direction=exp.direction,
                quantity_amount=rem_amt,
                unit=exp.unit,
                delivery_period=exp.delivery_period,
                currency=exp.currency,
                location_reference=exp.location_reference,
                grade_reference=exp.grade_reference,
                exposure_type=exp.exposure_type,
                is_contingent=exp.is_contingent,
                ratio=exp.ratio,
                exposure_basis="remaining",
                is_linear=exp.is_linear,
                parameters={**dict(exp.parameters), "snapshot_id": lifecycle_snapshot.snapshot_id},
            )
        )
    return tuple(remaining_out)

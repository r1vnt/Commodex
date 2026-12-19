"""Immutable economic leg abstractions, ratio conventions, and leg operations (Section 13).

Supports swaps, spreads (including heterogeneous spark/crack/crush spreads),
structured products, option strategies, and hybrid physical-financial contracts.
Every leg retains independent underlying, currency, quantity, quotation basis,
maturity, delivery period, settlement mechanism, lifecycle reference, and payoff
reference, and all modification operations return new immutable objects.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace
from datetime import date
from decimal import Decimal
from enum import Enum, StrEnum
from fractions import Fraction
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .quantity import FixedQuantity

from ...core.conventions.types import ConventionReference
from ..lifecycle.types import LifecycleReference
from ..specifications.identifiers import _text
from .base import BaseInstrument
from .context import InstrumentValidationContext, _coerce_ratio
from .contract import InstrumentContract
from .enums import LegRole, ValidationSeverity
from .exceptions import InstrumentDirectionError, InvalidInstrumentLegError
from .types import (
    CashFlowReference,
    InstrumentDependency,
    InstrumentExposure,
    InstrumentLeg,
    InstrumentNotional,
    InstrumentQuantity,
    InstrumentReference,
    InstrumentTerms,
    InstrumentValidationIssue,
    InstrumentValidationResult,
    LegId,
    PayoffReference,
    SettlementDefinition,
    UnderlyingReference,
)

__all__ = (
    # Section 13.1, 13.2 & 13.4 enums + unified InstrumentLeg
    "LegType",
    "LegRatioBasis",
    "EconomicDirection",
    "LegRole",
    "LegId",
    "InstrumentLeg",
    # Section 13.3 — All 14 required public functions
    "create_leg",
    "validate_leg",
    "get_leg",
    "get_legs",
    "add_leg",
    "remove_leg",
    "replace_leg",
    "reverse_leg",
    "scale_leg",
    "normalise_leg",
    "get_leg_dependencies",
    "get_leg_exposure",
    "compose_legs",
    "validate_leg_compatibility",
)


class LegType(StrEnum):
    """Economic function of an individual instrument leg (Section 13.1)."""

    FIXED_PRICE = "fixed_price"
    FLOATING_PRICE = "floating_price"
    PHYSICAL = "physical"
    PREMIUM = "premium"
    FUTURES = "futures"
    OPTION = "option"
    FINANCING = "financing"
    FX = "fx"
    CAPACITY = "capacity"
    SERVICE = "service"
    CONTINGENT = "contingent"
    FEE = "fee"
    ENTITLEMENT = "entitlement"
    COMPOSITE = "composite"


class LegRatioBasis(StrEnum):
    """Explicit commercial interpretation of a leg's ratio (Section 13.4)."""

    CONTRACT_COUNT = "contract_count"
    PHYSICAL_QUANTITY = "physical_quantity"
    MONETARY_NOTIONAL = "monetary_notional"
    DIMENSIONLESS_WEIGHT = "dimensionless_weight"
    PROCESSING_CONVERSION = "processing_conversion"
    ENERGY_EQUIVALENT = "energy_equivalent"
    CONTRACTUAL_HEDGE_RATIO = "contractual_hedge_ratio"


class EconomicDirection(StrEnum):
    """Unified economic direction across position, trade, cash-flow, and physical legs."""

    LONG = "long"
    SHORT = "short"
    BUY = "buy"
    SELL = "sell"
    PAY = "pay"
    RECEIVE = "receive"
    DELIVER = "deliver"
    TAKE_DELIVERY = "take_delivery"


_DIRECTION_REVERSE: dict[str, str] = {
    "long": "short",
    "short": "long",
    "buy": "sell",
    "sell": "buy",
    "pay": "receive",
    "receive": "pay",
    "deliver": "take_delivery",
    "take_delivery": "deliver",
}

_DIRECTION_SIGN: dict[str, int] = {
    "long": 1,
    "buy": 1,
    "receive": 1,
    "take_delivery": 1,
    "short": -1,
    "sell": -1,
    "pay": -1,
    "deliver": -1,
}

LegContainer = BaseInstrument | InstrumentContract | InstrumentTerms | Iterable[InstrumentLeg]


def _normalise_direction_str(direction: EconomicDirection | Enum | str) -> str:
    raw = direction.value if isinstance(direction, Enum) else str(direction)
    cleaned = _text(raw, "direction").lower()
    if cleaned not in _DIRECTION_SIGN:
        raise InstrumentDirectionError(
            f"Unsupported economic direction {cleaned!r}; expected one of {sorted(_DIRECTION_SIGN)}"
        )
    return cleaned


def _ratio_to_decimal(val: Decimal | Fraction) -> Decimal:
    if isinstance(val, Decimal):
        return val
    # Exact decimal conversion when denominator is terminating, otherwise exact high-precision Decimal
    return Decimal(val.numerator) / Decimal(val.denominator)


def _scale_exact(value: Decimal, factor: Decimal | Fraction) -> Decimal:
    if isinstance(factor, Decimal):
        return value * factor
    return (value * Decimal(factor.numerator)) / Decimal(factor.denominator)


# ---------------------------------------------------------------------------
# Section 13.3 — All 14 required public functions (strictly immutable)
# ---------------------------------------------------------------------------


def create_leg(
    leg_id: LegId | str,
    *,
    role: LegRole | str = LegRole.FIXED,
    direction: EconomicDirection | Enum | str = EconomicDirection.LONG,
    leg_type: LegType | str | None = None,
    instrument_reference: InstrumentReference | None = None,
    underlying_reference: UnderlyingReference | None = None,
    underlying_references: Iterable[UnderlyingReference] = (),
    quantity: InstrumentQuantity | FixedQuantity | None = None,
    notional: InstrumentNotional | None = None,
    ratio: Decimal | Fraction | int | str = Decimal("1"),
    ratio_basis: LegRatioBasis | str | None = None,
    currency: str | None = None,
    quotation_basis: str | None = None,
    effective_date: date | None = None,
    maturity_date: date | None = None,
    delivery_start: date | None = None,
    delivery_end: date | None = None,
    settlement_definition: SettlementDefinition | None = None,
    settlement_reference: ConventionReference | None = None,
    lifecycle_reference: LifecycleReference | None = None,
    payoff_reference: PayoffReference | None = None,
    cashflow_reference: CashFlowReference | None = None,
    child_legs: Iterable[InstrumentLeg] = (),
    parameters: Mapping[str, Any] | None = None,
) -> InstrumentLeg:
    """Create a validated immutable :class:`InstrumentLeg`."""
    dir_norm = _normalise_direction_str(direction)
    lt_norm = (
        (leg_type if isinstance(leg_type, LegType) else LegType(str(leg_type).strip().lower())).value
        if leg_type is not None
        else None
    )
    rb_norm = (
        (ratio_basis if isinstance(ratio_basis, LegRatioBasis) else LegRatioBasis(str(ratio_basis).strip().lower())).value
        if ratio_basis is not None
        else None
    )
    r_val = _coerce_ratio(ratio, "ratio")
    if r_val is None or r_val <= 0:
        raise InvalidInstrumentLegError("Leg ratio must be strictly positive; use direction to encode sign")

    return InstrumentLeg(
        leg_id=LegId(leg_id),
        role=role.value if isinstance(role, Enum) else str(role),
        leg_type=lt_norm,
        direction=dir_norm,
        instrument_reference=instrument_reference,
        underlying_reference=underlying_reference,
        underlying_references=tuple(underlying_references),
        quantity=quantity,
        notional=notional,
        ratio=r_val,
        ratio_basis=rb_norm,
        currency=currency,
        quotation_basis=quotation_basis,
        effective_date=effective_date,
        maturity_date=maturity_date,
        delivery_start=delivery_start,
        delivery_end=delivery_end,
        settlement_definition=settlement_definition,
        settlement_reference=settlement_reference,
        lifecycle_reference=lifecycle_reference,
        payoff_reference=payoff_reference,
        cashflow_reference=cashflow_reference,
        child_legs=tuple(child_legs),
        parameters=dict(parameters or {}),
    )


def validate_leg(
    leg: InstrumentLeg,
    *,
    context: InstrumentValidationContext | None = None,
    require_ratio_basis: bool = False,
) -> InstrumentValidationResult:
    """Validate an individual :class:`InstrumentLeg`'s structural, ratio, and type coherence."""
    if not isinstance(leg, InstrumentLeg):
        raise TypeError("leg must be an InstrumentLeg instance")

    issues: list[InstrumentValidationIssue] = []

    if context is not None:
        for required, name, value in (
            (context.require_quantity_definition, "quantity", leg.quantity),
            (context.require_lifecycle_reference, "lifecycle_reference", leg.lifecycle_reference),
            (context.require_settlement_definition, "settlement_definition", leg.settlement_definition),
        ):
            if required and value is None:
                issues.append(InstrumentValidationIssue(
                    code="LEG_REQUIRED_FIELD", severity=ValidationSeverity.ERROR,
                    message=f"Leg {leg.leg_id!r} requires {name}", field_path=name,
                ))
        ref = leg.instrument_reference
        if ref and ref.version:
            pin = (context.get_pinned_version(f"instrument:{ref.instrument_id}")
                   or context.get_pinned_version(ref.instrument_id)
                   or context.get_pinned_version("instrument"))
            if pin is not None and pin != ref.version:
                issues.append(InstrumentValidationIssue(
                    code="LEG_VERSION_CONFLICT", severity=ValidationSeverity.ERROR,
                    message=f"Expected {ref.instrument_id} version {pin}, got {ref.version}",
                    field_path="instrument_reference.version",
                ))

    if leg.direction not in _DIRECTION_SIGN:
        issues.append(
            InstrumentValidationIssue(
                code="LEG_INVALID_DIRECTION",
                severity=ValidationSeverity.ERROR,
                message=f"Leg {leg.leg_id!r} has unrecognised direction {leg.direction!r}",
                field_path="direction",
            )
        )

    if leg.ratio is None or leg.ratio <= 0:
        issues.append(
            InstrumentValidationIssue(
                code="LEG_NON_POSITIVE_RATIO",
                severity=ValidationSeverity.ERROR,
                message=f"Leg {leg.leg_id!r} ratio must be strictly positive (direction carries sign)",
                field_path="ratio",
            )
        )

    valid_bases = {b.value for b in LegRatioBasis}
    if leg.ratio_basis is not None and leg.ratio_basis not in valid_bases:
        issues.append(
            InstrumentValidationIssue(
                code="LEG_UNKNOWN_RATIO_BASIS",
                severity=ValidationSeverity.ERROR,
                message=f"Leg {leg.leg_id!r} has unknown ratio_basis {leg.ratio_basis!r}",
                field_path="ratio_basis",
            )
        )

    if require_ratio_basis and leg.ratio_basis is None:
        issues.append(
            InstrumentValidationIssue(
                code="LEG_RATIO_BASIS_REQUIRED",
                severity=ValidationSeverity.ERROR,
                message=f"Leg {leg.leg_id!r} must explicitly declare ratio_basis",
                field_path="ratio_basis",
            )
        )
    elif leg.ratio != 1 and leg.ratio_basis is None:
        issues.append(
            InstrumentValidationIssue(
                code="LEG_NON_UNIT_RATIO_WITHOUT_BASIS",
                severity=ValidationSeverity.WARNING,
                message=f"Leg {leg.leg_id!r} specifies non-unit ratio {leg.ratio} without explicit ratio_basis",
                field_path="ratio_basis",
            )
        )

    valid_leg_types = {lt.value for lt in LegType}
    if leg.leg_type is not None and leg.leg_type not in valid_leg_types:
        issues.append(
            InstrumentValidationIssue(
                code="LEG_UNKNOWN_TYPE",
                severity=ValidationSeverity.ERROR,
                message=f"Leg {leg.leg_id!r} has unknown leg_type {leg.leg_type!r}",
                field_path="leg_type",
            )
        )

    if leg.leg_type == LegType.COMPOSITE.value:
        if len(leg.child_legs) < 2:
            issues.append(
                InstrumentValidationIssue(
                    code="LEG_COMPOSITE_TOO_FEW_CHILDREN",
                    severity=ValidationSeverity.ERROR,
                    message=f"Composite leg {leg.leg_id!r} requires at least two child_legs",
                    field_path="child_legs",
                )
            )
    if leg.child_legs:
        seen_ids: set[str] = {str(leg.leg_id)}
        for child in leg.child_legs:
            cid = str(child.leg_id)
            if cid in seen_ids:
                issues.append(
                    InstrumentValidationIssue(
                        code="LEG_DUPLICATE_OR_CIRCULAR_CHILD",
                        severity=ValidationSeverity.ERROR,
                        message=f"Duplicate or circular child leg_id {cid!r} inside composite leg {leg.leg_id!r}",
                        field_path="child_legs",
                    )
                )
            seen_ids.add(cid)
            child_res = validate_leg(child, context=context, require_ratio_basis=require_ratio_basis)
            issues.extend(child_res.issues)

    if leg.leg_type == LegType.PHYSICAL.value and leg.settlement_definition is not None:
        if leg.settlement_definition.settlement_method in {"cash", "net_cash", "gross_cash"}:
            issues.append(
                InstrumentValidationIssue(
                    code="LEG_PHYSICAL_CASH_ONLY",
                    severity=ValidationSeverity.ERROR,
                    message=f"Physical leg {leg.leg_id!r} cannot specify cash-only settlement",
                    field_path="settlement_definition",
                )
            )

    has_errors = any(i.severity is ValidationSeverity.ERROR for i in issues)
    return InstrumentValidationResult(is_valid=not has_errors, issues=tuple(issues))


def get_legs(target: LegContainer) -> tuple[InstrumentLeg, ...]:
    """Return all :class:`InstrumentLeg` components from an instrument, contract, terms, or sequence."""
    if isinstance(target, BaseInstrument):
        return tuple(target.get_terms().legs)
    if isinstance(target, InstrumentContract):
        return tuple(target.terms.legs)
    if isinstance(target, InstrumentTerms):
        return tuple(target.legs)
    if isinstance(target, (str, bytes)):
        raise TypeError("Expected BaseInstrument, InstrumentContract, InstrumentTerms, or iterable of InstrumentLeg")
    legs = tuple(target)
    if any(not isinstance(lg, InstrumentLeg) for lg in legs):
        raise TypeError("All entries must be InstrumentLeg instances")
    return legs


def get_leg(target: LegContainer, leg_id: LegId | str) -> InstrumentLeg | None:
    """Look up a specific leg by ``leg_id``, searching nested composite child legs if needed."""
    key = str(LegId(leg_id))
    for lg in get_legs(target):
        if str(lg.leg_id) == key:
            return lg
        if lg.child_legs:
            nested = get_leg(lg.child_legs, key)
            if nested is not None:
                return nested
    return None


def _rebuild_container(target: LegContainer, new_legs: tuple[InstrumentLeg, ...]) -> Any:
    if isinstance(target, BaseInstrument):
        new_terms = replace(target.get_terms(), legs=new_legs)
        return replace(target, terms=new_terms)
    if isinstance(target, InstrumentContract):
        new_terms = replace(target.terms, legs=new_legs)
        return replace(target, terms=new_terms)
    if isinstance(target, InstrumentTerms):
        return replace(target, legs=new_legs)
    return new_legs


def add_leg(
    target: LegContainer,
    leg: InstrumentLeg,
    *,
    allow_replace: bool = False,
) -> Any:
    """Return a new immutable container with ``leg`` added (rejecting duplicate IDs by default)."""
    if not isinstance(leg, InstrumentLeg):
        raise TypeError("leg must be an InstrumentLeg instance")
    current = get_legs(target)
    if any(existing.leg_id == leg.leg_id for existing in current):
        if not allow_replace:
            raise InvalidInstrumentLegError(f"Duplicate leg_id {leg.leg_id!r}")
        updated = tuple(leg if existing.leg_id == leg.leg_id else existing for existing in current)
    else:
        updated = (*current, leg)
    return _rebuild_container(target, updated)


def remove_leg(target: LegContainer, leg_id: LegId | str) -> Any:
    """Return a new immutable container with ``leg_id`` removed (raises ``KeyError`` if absent)."""
    key = str(LegId(leg_id))
    current = get_legs(target)
    updated = tuple(lg for lg in current if str(lg.leg_id) != key)
    if len(updated) == len(current):
        raise KeyError(f"Leg {key!r} not found")
    return _rebuild_container(target, updated)


def replace_leg(target: LegContainer, leg: InstrumentLeg) -> Any:
    """Return a new immutable container replacing the existing leg matching ``leg.leg_id``."""
    if not isinstance(leg, InstrumentLeg):
        raise TypeError("leg must be an InstrumentLeg instance")
    current = get_legs(target)
    if not any(existing.leg_id == leg.leg_id for existing in current):
        raise KeyError(f"Leg {leg.leg_id!r} not found")
    updated = tuple(leg if existing.leg_id == leg.leg_id else existing for existing in current)
    return _rebuild_container(target, updated)


def reverse_leg(leg: InstrumentLeg) -> InstrumentLeg:
    """Return a new immutable :class:`InstrumentLeg` with its economic direction reversed."""
    if not isinstance(leg, InstrumentLeg):
        raise TypeError("leg must be an InstrumentLeg instance")
    rev_dir = _DIRECTION_REVERSE.get(leg.direction)
    if rev_dir is None:
        raise InstrumentDirectionError(f"Cannot reverse unknown direction {leg.direction!r}")
    rev_children = tuple(reverse_leg(c) for c in leg.child_legs)
    return replace(leg, direction=rev_dir, child_legs=rev_children)


def scale_leg(
    leg: InstrumentLeg,
    factor: Decimal | Fraction | int | str,
    *,
    scale_quantity: bool = True,
    scale_ratio: bool = False,
) -> InstrumentLeg:
    """Return a new immutable :class:`InstrumentLeg` scaled by exact positive ``factor``."""
    if not isinstance(leg, InstrumentLeg):
        raise TypeError("leg must be an InstrumentLeg instance")
    f = _coerce_ratio(factor, "factor")
    if f is None or f <= 0:
        raise ValueError("Scale factor must be strictly positive")

    new_qty = leg.quantity
    if scale_quantity and leg.quantity is not None and leg.quantity.quantity is not None:
        scaled_amt = _scale_exact(leg.quantity.quantity, f)
        new_qty = InstrumentQuantity(
            quantity=scaled_amt,
            unit=leg.quantity.unit,
            basis=leg.quantity.basis,
            multiplier=leg.quantity.multiplier,
            lot_size=leg.quantity.lot_size,
            commodity_id=leg.quantity.commodity_id,
            parameters=dict(leg.quantity.parameters),
        )

    new_notional = leg.notional
    if scale_quantity and leg.notional is not None and leg.notional.amount is not None:
        new_notional = InstrumentNotional(
            amount=_scale_exact(leg.notional.amount, f),
            currency=leg.notional.currency,
            notional_basis=leg.notional.notional_basis,
            quantity=new_qty if leg.notional.quantity is not None else None,
            reference_price=leg.notional.reference_price,
            price_unit=leg.notional.price_unit,
            fx_rate=leg.notional.fx_rate,
            parameters=dict(leg.notional.parameters),
        )

    new_ratio: Decimal | Fraction | None = leg.ratio
    if scale_ratio and leg.ratio is not None:
        if isinstance(leg.ratio, Fraction) and isinstance(f, Fraction):
            new_ratio = leg.ratio * f
        elif isinstance(leg.ratio, Fraction) and isinstance(f, Decimal):
            new_ratio = leg.ratio * Fraction(f)
        elif isinstance(leg.ratio, Decimal) and isinstance(f, Fraction):
            new_ratio = Fraction(leg.ratio) * f
        else:
            assert isinstance(leg.ratio, Decimal) and isinstance(f, Decimal)
            new_ratio = leg.ratio * f

    new_children = tuple(
        scale_leg(c, f, scale_quantity=scale_quantity, scale_ratio=scale_ratio)
        for c in leg.child_legs
    )
    return replace(
        leg,
        quantity=new_qty,
        notional=new_notional,
        ratio=new_ratio,
        weight=new_ratio,
        child_legs=new_children,
    )


def normalise_leg(leg: InstrumentLeg) -> InstrumentLeg:
    """Return a canonically ordered, validated immutable copy of ``leg``."""
    if not isinstance(leg, InstrumentLeg):
        raise TypeError("leg must be an InstrumentLeg instance")
    sorted_unds = tuple(sorted(leg.underlying_references, key=lambda u: u.reference_id))
    primary = leg.underlying_reference if leg.underlying_reference is not None else (sorted_unds[0] if sorted_unds else None)
    norm_children = tuple(sorted((normalise_leg(c) for c in leg.child_legs), key=lambda c: str(c.leg_id)))
    return InstrumentLeg(
        leg_id=leg.leg_id,
        role=leg.role,
        leg_type=leg.leg_type,
        direction=_normalise_direction_str(leg.direction),
        instrument_reference=leg.instrument_reference,
        underlying_reference=primary,
        underlying_references=sorted_unds,
        payoff_reference=leg.payoff_reference,
        cashflow_reference=leg.cashflow_reference,
        quantity=leg.quantity,
        notional=leg.notional,
        quotation_basis=leg.quotation_basis,
        settlement_definition=leg.settlement_definition,
        settlement_reference=leg.settlement_reference,
        lifecycle_reference=leg.lifecycle_reference,
        ratio=leg.ratio,
        ratio_basis=leg.ratio_basis,
        currency=leg.currency,
        effective_date=leg.effective_date,
        maturity_date=leg.maturity_date,
        delivery_start=leg.delivery_start,
        delivery_end=leg.delivery_end,
        child_legs=norm_children,
        parameters=dict(leg.parameters),
    )


def get_leg_dependencies(leg: InstrumentLeg) -> tuple[InstrumentDependency, ...]:
    """Extract all explicit upstream dependencies declared on ``leg`` (recursing into child legs)."""
    if not isinstance(leg, InstrumentLeg):
        raise TypeError("leg must be an InstrumentLeg instance")

    by_key: dict[tuple[str, str, str], InstrumentDependency] = {}

    def _add(dep: InstrumentDependency) -> None:
        by_key.setdefault((dep.dependency_type, dep.target_id, dep.dependency_id), dep)

    if leg.instrument_reference is not None:
        _add(
            InstrumentDependency(
                dependency_id=f"leg:{leg.leg_id}:instrument:{leg.instrument_reference.instrument_id}",
                dependency_type="component_instrument",
                target_id=str(leg.instrument_reference.instrument_id),
                version=str(leg.instrument_reference.version) if leg.instrument_reference.version else None,
            )
        )
    for u in leg.underlying_references:
        _add(
            InstrumentDependency(
                dependency_id=f"leg:{leg.leg_id}:underlying:{u.reference_id}",
                dependency_type="underlying",
                target_id=u.reference_id,
                version=u.version,
            )
        )
    if leg.settlement_reference is not None:
        _add(
            InstrumentDependency(
                dependency_id=f"leg:{leg.leg_id}:convention:{leg.settlement_reference.convention_id}",
                dependency_type="convention",
                target_id=str(leg.settlement_reference.convention_id),
                version=str(leg.settlement_reference.version) if leg.settlement_reference.version else None,
            )
        )
    if leg.settlement_definition is not None and leg.settlement_definition.convention_reference is not None:
        cref = leg.settlement_definition.convention_reference
        _add(
            InstrumentDependency(
                dependency_id=f"leg:{leg.leg_id}:convention:{cref.convention_id}",
                dependency_type="convention",
                target_id=str(cref.convention_id),
                version=str(cref.version) if cref.version else None,
            )
        )
    if leg.lifecycle_reference is not None:
        _add(
            InstrumentDependency(
                dependency_id=f"leg:{leg.leg_id}:lifecycle:{leg.lifecycle_reference.lifecycle_id}",
                dependency_type="lifecycle",
                target_id=str(leg.lifecycle_reference.lifecycle_id),
                version=leg.lifecycle_reference.version,
            )
        )
    for child in leg.child_legs:
        for dep in get_leg_dependencies(child):
            _add(dep)

    return tuple(by_key[k] for k in sorted(by_key))


def get_leg_exposure(
    leg: InstrumentLeg,
    *,
    multiplier: Decimal | Fraction = Decimal("1"),
) -> tuple[InstrumentExposure, ...]:
    """Derive signed :class:`InstrumentExposure` records from ``leg`` (recursing into child legs)."""
    if not isinstance(leg, InstrumentLeg):
        raise TypeError("leg must be an InstrumentLeg instance")
    mult = _coerce_ratio(multiplier, "multiplier")
    if mult is None or mult <= 0:
        raise ValueError("multiplier must be strictly positive")

    sign = _DIRECTION_SIGN.get(leg.direction, 1)
    effective_ratio: Decimal | Fraction = leg.ratio if leg.ratio is not None else Decimal("1")
    if mult != 1:
        if isinstance(effective_ratio, Fraction) or isinstance(mult, Fraction):
            effective_ratio = Fraction(effective_ratio) * Fraction(mult)
        else:
            effective_ratio = effective_ratio * mult

    exposures: list[InstrumentExposure] = []
    if leg.child_legs:
        for child in leg.child_legs:
            exposures.extend(get_leg_exposure(child, multiplier=effective_ratio))
        return tuple(exposures)

    is_linear = leg.leg_type not in {LegType.OPTION.value, LegType.CONTINGENT.value}
    if leg.payoff_reference is not None:
        is_linear = leg.payoff_reference.is_linear

    for u in leg.underlying_references:
        signed_qty: Decimal | None = None
        unit: str | None = u.unit
        if leg.quantity is not None and leg.quantity.quantity is not None:
            unit = leg.quantity.unit
            signed_qty = _scale_exact(leg.quantity.quantity, effective_ratio) * Decimal(sign)
        exposures.append(
            InstrumentExposure(
                exposure_id=f"EXP:{leg.leg_id}:{u.reference_id}",
                underlying_reference=u,
                direction="long" if sign > 0 else "short",
                quantity_amount=signed_qty,
                unit=unit,
                currency=leg.currency or u.currency,
                ratio=effective_ratio,
                exposure_basis=leg.ratio_basis or "contractual",
                is_linear=is_linear,
            )
        )
    return tuple(exposures)


def compose_legs(
    leg_id: LegId | str,
    legs: Iterable[InstrumentLeg],
    *,
    role: LegRole | str = LegRole.CONTINGENT,
    direction: EconomicDirection | Enum | str = EconomicDirection.LONG,
    ratio: Decimal | Fraction | int | str = Decimal("1"),
    ratio_basis: LegRatioBasis | str = LegRatioBasis.DIMENSIONLESS_WEIGHT,
    currency: str | None = None,
) -> InstrumentLeg:
    """Compose two or more legs into an immutable ``LegType.COMPOSITE`` leg."""
    children = tuple(legs)
    if len(children) < 2:
        raise ValueError("compose_legs requires at least two legs")
    if any(not isinstance(c, InstrumentLeg) for c in children):
        raise TypeError("All legs passed to compose_legs must be InstrumentLeg instances")
    compat = validate_leg_compatibility(children, require_explicit_ratio_basis_for_heterogeneous=False)
    compat.raise_for_errors()
    return create_leg(
        leg_id,
        role=role,
        direction=direction,
        leg_type=LegType.COMPOSITE,
        ratio=ratio,
        ratio_basis=ratio_basis,
        currency=currency,
        child_legs=children,
    )


def validate_leg_compatibility(
    target: LegContainer,
    *,
    require_explicit_ratio_basis_for_heterogeneous: bool = True,
) -> InstrumentValidationResult:
    """Validate compatibility across multiple legs while preserving Section 13.5 leg independence.

    Crucially:
    - Independent maturities, delivery periods, currencies, and settlement mechanisms
      are explicitly permitted (Section 13.5).
    - Heterogeneous units or commodities (e.g., natural gas MMBtu vs. power MWh in a
      spark spread) require explicit ``ratio_basis`` rather than assuming contract-count ratios
      (Section 13.4).
    """
    legs = get_legs(target)
    issues: list[InstrumentValidationIssue] = []

    seen_ids: set[str] = set()
    units_seen: set[str] = set()
    commodities_seen: set[str] = set()

    for idx, lg in enumerate(legs):
        lid = str(lg.leg_id)
        if lid in seen_ids:
            issues.append(
                InstrumentValidationIssue(
                    code="LEGS_DUPLICATE_ID",
                    severity=ValidationSeverity.ERROR,
                    message=f"Duplicate leg_id {lid!r} in multi-leg collection",
                    field_path=f"legs[{idx}].leg_id",
                )
            )
        seen_ids.add(lid)
        issues.extend(validate_leg(lg).issues)

        if lg.quantity is not None and lg.quantity.unit:
            units_seen.add(lg.quantity.unit.lower())
        for u in lg.underlying_references:
            if u.commodity_id is not None:
                commodities_seen.add(str(u.commodity_id).upper())
            if u.unit:
                units_seen.add(u.unit.lower())

    heterogeneous = len(units_seen) > 1 or len(commodities_seen) > 1
    if require_explicit_ratio_basis_for_heterogeneous and heterogeneous and len(legs) >= 2:
        for idx, lg in enumerate(legs):
            if lg.ratio_basis is None:
                issues.append(
                    InstrumentValidationIssue(
                        code="LEGS_HETEROGENEOUS_RATIO_BASIS_REQUIRED",
                        severity=ValidationSeverity.ERROR,
                        message=(
                            f"Leg {lg.leg_id!r} participates in a multi-commodity/multi-unit structure "
                            f"and must declare an explicit ratio_basis (e.g. energy_equivalent or processing_conversion)"
                        ),
                        field_path=f"legs[{idx}].ratio_basis",
                    )
                )

    has_errors = any(i.severity is ValidationSeverity.ERROR for i in issues)
    return InstrumentValidationResult(is_valid=not has_errors, issues=tuple(issues))

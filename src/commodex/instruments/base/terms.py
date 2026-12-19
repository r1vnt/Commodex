"""Structured contractual economic terms and field-level provenance (Section 11).

Provides immutable term structures across all thirteen contractual categories
(Section 11.1) and explicit provenance tracking across all six value origins
(Section 11.2), without ever silently converting a missing contractual term
into a default assumption.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction
from types import MappingProxyType
from typing import Any, Self

from ...core.calendar.types import UTCTimestamp
from ...core.conventions.types import ConventionReference
from ..lifecycle.types import LifecycleReference
from ..specifications.contractual.types import ContractualSpecification
from ..specifications.identifiers import _text
from .context import (
    _coerce_date,
    _coerce_decimal,
    _coerce_ratio,
    _coerce_utc,
    _opt_text,
)
from .enums import PriceType, QuantityType, ReferencePolicy
from .references import (
    BenchmarkReference,
    CalendarReference,
    GradeReference,
    LocationReference,
)
from .types import (
    InstrumentConstraint,
    InstrumentOptionality,
    InstrumentQuantity,
    InstrumentTerms,
    SettlementDefinition,
    UnderlyingReference,
    _coerce_conv_ref,
    _coerce_lifecycle_ref,
    _decode_value,
    _encode_conv_ref,
    _encode_lifecycle_ref,
    _encode_value,
    _freeze_mapping,
)

__all__ = (
    "ContractualSpecification",
    # Section 11.2 — Provenance
    "TermOrigin",
    "TermProvenance",
    "ProvenancedValue",
    # Section 11.1 — All 13 contractual term categories + unified InstrumentTerms
    "QuantityTerms",
    "PricingTerms",
    "DeliveryTerms",
    "SettlementTerms",
    "PaymentTerms",
    "UnderlyingTerms",
    "OptionalityTerms",
    "LifecycleTerms",
    "CurrencyTerms",
    "FinancingTerms",
    "CollateralReferences",
    "DisruptionTerms",
    "TerminationTerms",
    "InstrumentTerms",
    # Public helpers
    "build_instrument_terms",
    "get_term_provenance",
    "require_term",
    "merge_terms",
    "resolve_term_value",
)


# ---------------------------------------------------------------------------
# Section 11.2 — Term provenance
# ---------------------------------------------------------------------------


class TermOrigin(StrEnum):
    """Origin/provenance classification of a contractual term value (Section 11.2)."""

    PRODUCT_SPECIFICATION = "product_specification"
    MARKET_CONVENTION = "market_convention"
    EXPLICIT_CONTRACTUAL_TERM = "explicit_contractual_term"
    PERMITTED_OVERRIDE = "permitted_override"
    DERIVED_VALUE = "derived_value"
    EXTERNALLY_SUPPLIED_VALUE = "externally_supplied_value"


@dataclass(frozen=True, slots=True, kw_only=True)
class TermProvenance:
    """Immutable provenance record identifying how a contractual term value originated."""

    field_path: str
    origin: TermOrigin
    source_reference: str | None = None
    version: str | None = None
    effective_date: date | None = None
    as_of: UTCTimestamp | None = None
    note: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "field_path", _text(self.field_path, "field_path"))
        orig = (
            self.origin
            if isinstance(self.origin, TermOrigin)
            else TermOrigin(str(self.origin).strip().lower())
        )
        object.__setattr__(self, "origin", orig)
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(self, "version", _opt_text(self.version, "version"))
        object.__setattr__(self, "effective_date", _coerce_date(self.effective_date, "effective_date"))
        object.__setattr__(self, "as_of", _coerce_utc(self.as_of, "as_of"))
        if not isinstance(self.note, str):
            raise TypeError("note must be a string")

    def to_dict(self) -> dict[str, Any]:
        return {
            "field_path": self.field_path,
            "origin": self.origin.value,
            "source_reference": self.source_reference,
            "version": self.version,
            "effective_date": self.effective_date.isoformat() if self.effective_date is not None else None,
            "as_of": self.as_of.isoformat() if self.as_of is not None else None,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            field_path=str(data["field_path"]),
            origin=TermOrigin(str(data["origin"])),
            source_reference=data.get("source_reference"),
            version=data.get("version"),
            effective_date=_coerce_date(data.get("effective_date"), "effective_date"),
            as_of=_coerce_utc(data.get("as_of"), "as_of"),
            note=str(data.get("note") or ""),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ProvenancedValue:
    """Immutable contractual value paired with its explicit Section 11.2 provenance."""

    value: Any
    origin: TermOrigin
    source_reference: str | None = None
    version: str | None = None
    effective_date: date | None = None
    as_of: UTCTimestamp | None = None
    note: str = ""

    def __post_init__(self) -> None:
        orig = (
            self.origin
            if isinstance(self.origin, TermOrigin)
            else TermOrigin(str(self.origin).strip().lower())
        )
        object.__setattr__(self, "origin", orig)
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(self, "version", _opt_text(self.version, "version"))
        object.__setattr__(self, "effective_date", _coerce_date(self.effective_date, "effective_date"))
        object.__setattr__(self, "as_of", _coerce_utc(self.as_of, "as_of"))
        if not isinstance(self.note, str):
            raise TypeError("note must be a string")

    def to_provenance(self, field_path: str) -> TermProvenance:
        return TermProvenance(
            field_path=field_path,
            origin=self.origin,
            source_reference=self.source_reference,
            version=self.version,
            effective_date=self.effective_date,
            as_of=self.as_of,
            note=self.note,
        )


# ---------------------------------------------------------------------------
# Section 11.1 — All 13 contractual term category dataclasses
# (Every optional field stays None when omitted; never fabricated!)
# ---------------------------------------------------------------------------


def _opt_currency(value: str | None, name: str) -> str | None:
    cur = _opt_text(value, name)
    return cur.upper() if cur is not None else None


@dataclass(frozen=True, slots=True, kw_only=True)
class QuantityTerms:
    """Contractual quantity terms (Section 11.1)."""

    quantity: Decimal | None = None
    unit: str | None = None
    quantity_type: QuantityType | None = None
    basis: str | None = None
    multiplier: Decimal | Fraction | None = None
    lot_size: Decimal | None = None
    tolerance_lower: Decimal | Fraction | None = None
    tolerance_upper: Decimal | Fraction | None = None
    quantity_definition: InstrumentQuantity | None = None
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        qty = _coerce_decimal(self.quantity, "quantity")
        if qty is not None and qty < Decimal("0"):
            raise ValueError("quantity must be non-negative")
        object.__setattr__(self, "quantity", qty)
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        if self.quantity_type is not None:
            qt = (
                self.quantity_type
                if isinstance(self.quantity_type, QuantityType)
                else QuantityType(str(self.quantity_type).strip().lower())
            )
            object.__setattr__(self, "quantity_type", qt)
        object.__setattr__(self, "basis", _opt_text(self.basis, "basis"))
        mult = _coerce_ratio(self.multiplier, "multiplier")
        if mult is not None and mult <= 0:
            raise ValueError("multiplier must be strictly positive")
        object.__setattr__(self, "multiplier", mult)
        lot = _coerce_decimal(self.lot_size, "lot_size")
        if lot is not None and lot <= Decimal("0"):
            raise ValueError("lot_size must be strictly positive")
        object.__setattr__(self, "lot_size", lot)
        tl = _coerce_ratio(self.tolerance_lower, "tolerance_lower")
        tu = _coerce_ratio(self.tolerance_upper, "tolerance_upper")
        if tl is not None and tl < 0:
            raise ValueError("tolerance_lower must be non-negative")
        if tu is not None and tu < 0:
            raise ValueError("tolerance_upper must be non-negative")
        object.__setattr__(self, "tolerance_lower", tl)
        object.__setattr__(self, "tolerance_upper", tu)
        if self.quantity_definition is not None and not isinstance(self.quantity_definition, InstrumentQuantity):
            raise TypeError("quantity_definition must be an InstrumentQuantity or None")
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "__term_type__": "quantity_terms",
            "quantity": _encode_value(self.quantity),
            "unit": self.unit,
            "quantity_type": self.quantity_type.value if self.quantity_type is not None else None,
            "basis": self.basis,
            "multiplier": _encode_value(self.multiplier),
            "lot_size": _encode_value(self.lot_size),
            "tolerance_lower": _encode_value(self.tolerance_lower),
            "tolerance_upper": _encode_value(self.tolerance_upper),
            "quantity_definition": self.quantity_definition.to_dict() if self.quantity_definition is not None else None,
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        qd = data.get("quantity_definition")
        return cls(
            quantity=_decode_value(data.get("quantity")),
            unit=data.get("unit"),
            quantity_type=QuantityType(str(data["quantity_type"])) if data.get("quantity_type") is not None else None,
            basis=data.get("basis"),
            multiplier=_decode_value(data.get("multiplier")),
            lot_size=_decode_value(data.get("lot_size")),
            tolerance_lower=_decode_value(data.get("tolerance_lower")),
            tolerance_upper=_decode_value(data.get("tolerance_upper")),
            quantity_definition=InstrumentQuantity.from_dict(qd) if qd is not None else None,
            parameters=_decode_value(data.get("parameters") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class PricingTerms:
    """Contractual pricing terms (Section 11.1)."""

    price_type: PriceType | None = None
    fixed_price: Decimal | None = None
    currency: str | None = None
    quotation_unit: str | None = None
    benchmark_reference: BenchmarkReference | None = None
    differential: Decimal | None = None
    formula_reference: str | None = None
    averaging_convention_id: str | None = None
    cap_price: Decimal | None = None
    floor_price: Decimal | None = None
    provisional_pricing: bool | None = None
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.price_type is not None:
            pt = (
                self.price_type
                if isinstance(self.price_type, PriceType)
                else PriceType(str(self.price_type).strip().lower())
            )
            object.__setattr__(self, "price_type", pt)
        object.__setattr__(self, "fixed_price", _coerce_decimal(self.fixed_price, "fixed_price"))
        object.__setattr__(self, "currency", _opt_currency(self.currency, "currency"))
        object.__setattr__(self, "quotation_unit", _opt_text(self.quotation_unit, "quotation_unit"))
        if self.benchmark_reference is not None and not isinstance(self.benchmark_reference, BenchmarkReference):
            raise TypeError("benchmark_reference must be a BenchmarkReference or None")
        object.__setattr__(self, "differential", _coerce_decimal(self.differential, "differential"))
        object.__setattr__(self, "formula_reference", _opt_text(self.formula_reference, "formula_reference"))
        object.__setattr__(
            self,
            "averaging_convention_id",
            _opt_text(self.averaging_convention_id, "averaging_convention_id"),
        )
        cap = _coerce_decimal(self.cap_price, "cap_price")
        flr = _coerce_decimal(self.floor_price, "floor_price")
        if cap is not None and flr is not None and flr > cap:
            raise ValueError("floor_price cannot exceed cap_price")
        object.__setattr__(self, "cap_price", cap)
        object.__setattr__(self, "floor_price", flr)
        if self.provisional_pricing is not None and not isinstance(self.provisional_pricing, bool):
            raise TypeError("provisional_pricing must be a bool or None")
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "__term_type__": "pricing_terms",
            "price_type": self.price_type.value if self.price_type is not None else None,
            "fixed_price": _encode_value(self.fixed_price),
            "currency": self.currency,
            "quotation_unit": self.quotation_unit,
            "benchmark_reference": self.benchmark_reference.to_dict() if self.benchmark_reference is not None else None,
            "differential": _encode_value(self.differential),
            "formula_reference": self.formula_reference,
            "averaging_convention_id": self.averaging_convention_id,
            "cap_price": _encode_value(self.cap_price),
            "floor_price": _encode_value(self.floor_price),
            "provisional_pricing": self.provisional_pricing,
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        br = data.get("benchmark_reference")
        return cls(
            price_type=PriceType(str(data["price_type"])) if data.get("price_type") is not None else None,
            fixed_price=_decode_value(data.get("fixed_price")),
            currency=data.get("currency"),
            quotation_unit=data.get("quotation_unit"),
            benchmark_reference=BenchmarkReference.from_dict(br) if br is not None else None,
            differential=_decode_value(data.get("differential")),
            formula_reference=data.get("formula_reference"),
            averaging_convention_id=data.get("averaging_convention_id"),
            cap_price=_decode_value(data.get("cap_price")),
            floor_price=_decode_value(data.get("floor_price")),
            provisional_pricing=data.get("provisional_pricing"),
            parameters=_decode_value(data.get("parameters") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryTerms:
    """Contractual physical delivery terms (Section 11.1)."""

    delivery_mechanism: str | None = None
    incoterm: str | None = None
    location_reference: LocationReference | None = None
    delivery_start: date | None = None
    delivery_end: date | None = None
    calendar_reference: CalendarReference | None = None
    grade_reference: GradeReference | None = None
    nomination_convention_id: str | None = None
    partial_delivery_permitted: bool | None = None
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "delivery_mechanism", _opt_text(self.delivery_mechanism, "delivery_mechanism"))
        inc = _opt_text(self.incoterm, "incoterm")
        object.__setattr__(self, "incoterm", inc.upper() if inc is not None else None)
        if self.location_reference is not None and not isinstance(self.location_reference, LocationReference):
            raise TypeError("location_reference must be a LocationReference or None")
        ds = _coerce_date(self.delivery_start, "delivery_start")
        de = _coerce_date(self.delivery_end, "delivery_end")
        if ds is not None and de is not None and de < ds:
            raise ValueError("delivery_end cannot precede delivery_start")
        object.__setattr__(self, "delivery_start", ds)
        object.__setattr__(self, "delivery_end", de)
        if self.calendar_reference is not None and not isinstance(self.calendar_reference, CalendarReference):
            raise TypeError("calendar_reference must be a CalendarReference or None")
        if self.grade_reference is not None and not isinstance(self.grade_reference, GradeReference):
            raise TypeError("grade_reference must be a GradeReference or None")
        object.__setattr__(
            self,
            "nomination_convention_id",
            _opt_text(self.nomination_convention_id, "nomination_convention_id"),
        )
        if self.partial_delivery_permitted is not None and not isinstance(self.partial_delivery_permitted, bool):
            raise TypeError("partial_delivery_permitted must be a bool or None")
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "__term_type__": "delivery_terms",
            "delivery_mechanism": self.delivery_mechanism,
            "incoterm": self.incoterm,
            "location_reference": self.location_reference.to_dict() if self.location_reference is not None else None,
            "delivery_start": self.delivery_start.isoformat() if self.delivery_start is not None else None,
            "delivery_end": self.delivery_end.isoformat() if self.delivery_end is not None else None,
            "calendar_reference": self.calendar_reference.to_dict() if self.calendar_reference is not None else None,
            "grade_reference": self.grade_reference.to_dict() if self.grade_reference is not None else None,
            "nomination_convention_id": self.nomination_convention_id,
            "partial_delivery_permitted": self.partial_delivery_permitted,
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        lr = data.get("location_reference")
        cr = data.get("calendar_reference")
        gr = data.get("grade_reference")
        return cls(
            delivery_mechanism=data.get("delivery_mechanism"),
            incoterm=data.get("incoterm"),
            location_reference=LocationReference.from_dict(lr) if lr is not None else None,
            delivery_start=_coerce_date(data.get("delivery_start"), "delivery_start"),
            delivery_end=_coerce_date(data.get("delivery_end"), "delivery_end"),
            calendar_reference=CalendarReference.from_dict(cr) if cr is not None else None,
            grade_reference=GradeReference.from_dict(gr) if gr is not None else None,
            nomination_convention_id=data.get("nomination_convention_id"),
            partial_delivery_permitted=data.get("partial_delivery_permitted"),
            parameters=_decode_value(data.get("parameters") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementTerms:
    """Contractual settlement terms (Section 11.1)."""

    settlement_method: str | None = None
    settlement_currency: str | None = None
    delivery_mechanism: str | None = None
    convention_reference: ConventionReference | None = None
    settlement_definition: SettlementDefinition | None = None
    calendar_reference: CalendarReference | None = None
    netting_permitted: bool | None = None
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        sm = _opt_text(self.settlement_method, "settlement_method")
        object.__setattr__(self, "settlement_method", sm.lower() if sm is not None else None)
        object.__setattr__(self, "settlement_currency", _opt_currency(self.settlement_currency, "settlement_currency"))
        object.__setattr__(self, "delivery_mechanism", _opt_text(self.delivery_mechanism, "delivery_mechanism"))
        if self.convention_reference is not None:
            object.__setattr__(self, "convention_reference", _coerce_conv_ref(self.convention_reference))
        if self.settlement_definition is not None and not isinstance(self.settlement_definition, SettlementDefinition):
            raise TypeError("settlement_definition must be a SettlementDefinition or None")
        if self.calendar_reference is not None and not isinstance(self.calendar_reference, CalendarReference):
            raise TypeError("calendar_reference must be a CalendarReference or None")
        if self.netting_permitted is not None and not isinstance(self.netting_permitted, bool):
            raise TypeError("netting_permitted must be a bool or None")
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "__term_type__": "settlement_terms",
            "settlement_method": self.settlement_method,
            "settlement_currency": self.settlement_currency,
            "delivery_mechanism": self.delivery_mechanism,
            "convention_reference": (
                _encode_conv_ref(self.convention_reference) if self.convention_reference is not None else None
            ),
            "settlement_definition": (
                self.settlement_definition.to_dict() if self.settlement_definition is not None else None
            ),
            "calendar_reference": self.calendar_reference.to_dict() if self.calendar_reference is not None else None,
            "netting_permitted": self.netting_permitted,
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        cv = data.get("convention_reference")
        sd = data.get("settlement_definition")
        cr = data.get("calendar_reference")
        return cls(
            settlement_method=data.get("settlement_method"),
            settlement_currency=data.get("settlement_currency"),
            delivery_mechanism=data.get("delivery_mechanism"),
            convention_reference=_coerce_conv_ref(cv) if cv is not None else None,
            settlement_definition=SettlementDefinition.from_dict(sd) if sd is not None else None,
            calendar_reference=CalendarReference.from_dict(cr) if cr is not None else None,
            netting_permitted=data.get("netting_permitted"),
            parameters=_decode_value(data.get("parameters") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentTerms:
    """Contractual payment and invoicing terms (Section 11.1)."""

    payment_currency: str | None = None
    payment_convention_id: str | None = None
    payment_lag_days: int | None = None
    lag_day_basis: str | None = None
    calendar_reference: CalendarReference | None = None
    invoicing_required: bool | None = None
    provisional_payment_permitted: bool | None = None
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "payment_currency", _opt_currency(self.payment_currency, "payment_currency"))
        object.__setattr__(
            self,
            "payment_convention_id",
            _opt_text(self.payment_convention_id, "payment_convention_id"),
        )
        if self.payment_lag_days is not None:
            if isinstance(self.payment_lag_days, bool) or not isinstance(self.payment_lag_days, int):
                raise TypeError("payment_lag_days must be an int or None")
        object.__setattr__(self, "lag_day_basis", _opt_text(self.lag_day_basis, "lag_day_basis"))
        if self.calendar_reference is not None and not isinstance(self.calendar_reference, CalendarReference):
            raise TypeError("calendar_reference must be a CalendarReference or None")
        if self.invoicing_required is not None and not isinstance(self.invoicing_required, bool):
            raise TypeError("invoicing_required must be a bool or None")
        if self.provisional_payment_permitted is not None and not isinstance(self.provisional_payment_permitted, bool):
            raise TypeError("provisional_payment_permitted must be a bool or None")
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "__term_type__": "payment_terms",
            "payment_currency": self.payment_currency,
            "payment_convention_id": self.payment_convention_id,
            "payment_lag_days": self.payment_lag_days,
            "lag_day_basis": self.lag_day_basis,
            "calendar_reference": self.calendar_reference.to_dict() if self.calendar_reference is not None else None,
            "invoicing_required": self.invoicing_required,
            "provisional_payment_permitted": self.provisional_payment_permitted,
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        cr = data.get("calendar_reference")
        return cls(
            payment_currency=data.get("payment_currency"),
            payment_convention_id=data.get("payment_convention_id"),
            payment_lag_days=data.get("payment_lag_days"),
            lag_day_basis=data.get("lag_day_basis"),
            calendar_reference=CalendarReference.from_dict(cr) if cr is not None else None,
            invoicing_required=data.get("invoicing_required"),
            provisional_payment_permitted=data.get("provisional_payment_permitted"),
            parameters=_decode_value(data.get("parameters") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class UnderlyingTerms:
    """Contractual underlying reference and substitution terms (Section 11.1)."""

    underlying_references: tuple[UnderlyingReference, ...] = ()
    selection_rule: str | None = None
    reference_policy: ReferencePolicy | None = None
    substitution_permitted: bool | None = None
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        unds = tuple(
            u if isinstance(u, UnderlyingReference) else UnderlyingReference.from_dict(u)
            for u in self.underlying_references
        )
        object.__setattr__(self, "underlying_references", unds)
        object.__setattr__(self, "selection_rule", _opt_text(self.selection_rule, "selection_rule"))
        if self.reference_policy is not None:
            rp = (
                self.reference_policy
                if isinstance(self.reference_policy, ReferencePolicy)
                else ReferencePolicy(str(self.reference_policy).strip().lower())
            )
            object.__setattr__(self, "reference_policy", rp)
        if self.substitution_permitted is not None and not isinstance(self.substitution_permitted, bool):
            raise TypeError("substitution_permitted must be a bool or None")
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "__term_type__": "underlying_terms",
            "underlying_references": [u.to_dict() for u in self.underlying_references],
            "selection_rule": self.selection_rule,
            "reference_policy": self.reference_policy.value if self.reference_policy is not None else None,
            "substitution_permitted": self.substitution_permitted,
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            underlying_references=tuple(
                UnderlyingReference.from_dict(u) for u in (data.get("underlying_references") or ())
            ),
            selection_rule=data.get("selection_rule"),
            reference_policy=(
                ReferencePolicy(str(data["reference_policy"])) if data.get("reference_policy") is not None else None
            ),
            substitution_permitted=data.get("substitution_permitted"),
            parameters=_decode_value(data.get("parameters") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class OptionalityTerms:
    """Contractual optionality, exercise, and election terms (Section 11.1)."""

    optionalities: tuple[InstrumentOptionality, ...] = ()
    exercise_style: str | None = None
    exercise_method: str | None = None
    exercise_outcome: str | None = None
    strike_price: Decimal | None = None
    strike_currency: str | None = None
    notice_period_days: int | None = None
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        opts = tuple(
            o if isinstance(o, InstrumentOptionality) else InstrumentOptionality.from_dict(o)
            for o in self.optionalities
        )
        object.__setattr__(self, "optionalities", opts)
        object.__setattr__(self, "exercise_style", _opt_text(self.exercise_style, "exercise_style"))
        object.__setattr__(self, "exercise_method", _opt_text(self.exercise_method, "exercise_method"))
        object.__setattr__(self, "exercise_outcome", _opt_text(self.exercise_outcome, "exercise_outcome"))
        object.__setattr__(self, "strike_price", _coerce_decimal(self.strike_price, "strike_price"))
        object.__setattr__(self, "strike_currency", _opt_currency(self.strike_currency, "strike_currency"))
        if self.notice_period_days is not None:
            if isinstance(self.notice_period_days, bool) or not isinstance(self.notice_period_days, int):
                raise TypeError("notice_period_days must be an int or None")
            if self.notice_period_days < 0:
                raise ValueError("notice_period_days must be non-negative")
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "__term_type__": "optionality_terms",
            "optionalities": [o.to_dict() for o in self.optionalities],
            "exercise_style": self.exercise_style,
            "exercise_method": self.exercise_method,
            "exercise_outcome": self.exercise_outcome,
            "strike_price": _encode_value(self.strike_price),
            "strike_currency": self.strike_currency,
            "notice_period_days": self.notice_period_days,
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            optionalities=tuple(InstrumentOptionality.from_dict(o) for o in (data.get("optionalities") or ())),
            exercise_style=data.get("exercise_style"),
            exercise_method=data.get("exercise_method"),
            exercise_outcome=data.get("exercise_outcome"),
            strike_price=_decode_value(data.get("strike_price")),
            strike_currency=data.get("strike_currency"),
            notice_period_days=data.get("notice_period_days"),
            parameters=_decode_value(data.get("parameters") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class LifecycleTerms:
    """Contractual milestone and lifecycle reference terms (Section 11.1)."""

    lifecycle_reference: LifecycleReference | None = None
    effective_date: date | None = None
    expiry_date: date | None = None
    maturity_date: date | None = None
    prompt_date: date | None = None
    calendar_references: tuple[CalendarReference, ...] = ()
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "lifecycle_reference", _coerce_lifecycle_ref(self.lifecycle_reference))
        eff = _coerce_date(self.effective_date, "effective_date")
        exp = _coerce_date(self.expiry_date, "expiry_date")
        mat = _coerce_date(self.maturity_date, "maturity_date")
        prm = _coerce_date(self.prompt_date, "prompt_date")
        if eff is not None and mat is not None and mat < eff:
            raise ValueError("maturity_date cannot precede effective_date")
        object.__setattr__(self, "effective_date", eff)
        object.__setattr__(self, "expiry_date", exp)
        object.__setattr__(self, "maturity_date", mat)
        object.__setattr__(self, "prompt_date", prm)
        cals = tuple(
            c if isinstance(c, CalendarReference) else CalendarReference.from_dict(c)
            for c in self.calendar_references
        )
        object.__setattr__(self, "calendar_references", cals)
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "__term_type__": "lifecycle_terms",
            "lifecycle_reference": _encode_lifecycle_ref(self.lifecycle_reference),
            "effective_date": self.effective_date.isoformat() if self.effective_date is not None else None,
            "expiry_date": self.expiry_date.isoformat() if self.expiry_date is not None else None,
            "maturity_date": self.maturity_date.isoformat() if self.maturity_date is not None else None,
            "prompt_date": self.prompt_date.isoformat() if self.prompt_date is not None else None,
            "calendar_references": [c.to_dict() for c in self.calendar_references],
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            lifecycle_reference=_coerce_lifecycle_ref(data.get("lifecycle_reference")),
            effective_date=_coerce_date(data.get("effective_date"), "effective_date"),
            expiry_date=_coerce_date(data.get("expiry_date"), "expiry_date"),
            maturity_date=_coerce_date(data.get("maturity_date"), "maturity_date"),
            prompt_date=_coerce_date(data.get("prompt_date"), "prompt_date"),
            calendar_references=tuple(
                CalendarReference.from_dict(c) for c in (data.get("calendar_references") or ())
            ),
            parameters=_decode_value(data.get("parameters") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class CurrencyTerms:
    """Contractual currency-role and FX terms (Section 11.1)."""

    quotation_currency: str | None = None
    contract_currency: str | None = None
    settlement_currency: str | None = None
    payment_currency: str | None = None
    fx_reference_id: str | None = None
    is_quanto: bool | None = None
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "quotation_currency", _opt_currency(self.quotation_currency, "quotation_currency"))
        object.__setattr__(self, "contract_currency", _opt_currency(self.contract_currency, "contract_currency"))
        object.__setattr__(self, "settlement_currency", _opt_currency(self.settlement_currency, "settlement_currency"))
        object.__setattr__(self, "payment_currency", _opt_currency(self.payment_currency, "payment_currency"))
        object.__setattr__(self, "fx_reference_id", _opt_text(self.fx_reference_id, "fx_reference_id"))
        if self.is_quanto is not None and not isinstance(self.is_quanto, bool):
            raise TypeError("is_quanto must be a bool or None")
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    @property
    def all_currencies(self) -> frozenset[str]:
        return frozenset(
            c
            for c in (
                self.quotation_currency,
                self.contract_currency,
                self.settlement_currency,
                self.payment_currency,
            )
            if c is not None
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "__term_type__": "currency_terms",
            "quotation_currency": self.quotation_currency,
            "contract_currency": self.contract_currency,
            "settlement_currency": self.settlement_currency,
            "payment_currency": self.payment_currency,
            "fx_reference_id": self.fx_reference_id,
            "is_quanto": self.is_quanto,
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            quotation_currency=data.get("quotation_currency"),
            contract_currency=data.get("contract_currency"),
            settlement_currency=data.get("settlement_currency"),
            payment_currency=data.get("payment_currency"),
            fx_reference_id=data.get("fx_reference_id"),
            is_quanto=data.get("is_quanto"),
            parameters=_decode_value(data.get("parameters") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class FinancingTerms:
    """Contractual financing, carry, and interest accrual terms (Section 11.1)."""

    financing_rate: Decimal | None = None
    rate_index_id: str | None = None
    day_count_convention_id: str | None = None
    compounding: str | None = None
    financing_currency: str | None = None
    spread: Decimal | None = None
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "financing_rate", _coerce_decimal(self.financing_rate, "financing_rate"))
        object.__setattr__(self, "rate_index_id", _opt_text(self.rate_index_id, "rate_index_id"))
        object.__setattr__(
            self,
            "day_count_convention_id",
            _opt_text(self.day_count_convention_id, "day_count_convention_id"),
        )
        object.__setattr__(self, "compounding", _opt_text(self.compounding, "compounding"))
        object.__setattr__(self, "financing_currency", _opt_currency(self.financing_currency, "financing_currency"))
        object.__setattr__(self, "spread", _coerce_decimal(self.spread, "spread"))
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "__term_type__": "financing_terms",
            "financing_rate": _encode_value(self.financing_rate),
            "rate_index_id": self.rate_index_id,
            "day_count_convention_id": self.day_count_convention_id,
            "compounding": self.compounding,
            "financing_currency": self.financing_currency,
            "spread": _encode_value(self.spread),
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            financing_rate=_decode_value(data.get("financing_rate")),
            rate_index_id=data.get("rate_index_id"),
            day_count_convention_id=data.get("day_count_convention_id"),
            compounding=data.get("compounding"),
            financing_currency=data.get("financing_currency"),
            spread=_decode_value(data.get("spread")),
            parameters=_decode_value(data.get("parameters") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class CollateralReferences:
    """Contractual CSA, clearing collateral, and margin convention references (Section 11.1)."""

    agreement_reference: str | None = None
    eligible_collateral_convention_id: str | None = None
    haircut_convention_id: str | None = None
    margin_currency: str | None = None
    threshold: Decimal | None = None
    minimum_transfer_amount: Decimal | None = None
    clearing_house_id: str | None = None
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "agreement_reference", _opt_text(self.agreement_reference, "agreement_reference"))
        object.__setattr__(
            self,
            "eligible_collateral_convention_id",
            _opt_text(self.eligible_collateral_convention_id, "eligible_collateral_convention_id"),
        )
        object.__setattr__(
            self,
            "haircut_convention_id",
            _opt_text(self.haircut_convention_id, "haircut_convention_id"),
        )
        object.__setattr__(self, "margin_currency", _opt_currency(self.margin_currency, "margin_currency"))
        thr = _coerce_decimal(self.threshold, "threshold")
        if thr is not None and thr < Decimal("0"):
            raise ValueError("threshold must be non-negative")
        mta = _coerce_decimal(self.minimum_transfer_amount, "minimum_transfer_amount")
        if mta is not None and mta < Decimal("0"):
            raise ValueError("minimum_transfer_amount must be non-negative")
        object.__setattr__(self, "threshold", thr)
        object.__setattr__(self, "minimum_transfer_amount", mta)
        object.__setattr__(self, "clearing_house_id", _opt_text(self.clearing_house_id, "clearing_house_id"))
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "__term_type__": "collateral_references",
            "agreement_reference": self.agreement_reference,
            "eligible_collateral_convention_id": self.eligible_collateral_convention_id,
            "haircut_convention_id": self.haircut_convention_id,
            "margin_currency": self.margin_currency,
            "threshold": _encode_value(self.threshold),
            "minimum_transfer_amount": _encode_value(self.minimum_transfer_amount),
            "clearing_house_id": self.clearing_house_id,
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            agreement_reference=data.get("agreement_reference"),
            eligible_collateral_convention_id=data.get("eligible_collateral_convention_id"),
            haircut_convention_id=data.get("haircut_convention_id"),
            margin_currency=data.get("margin_currency"),
            threshold=_decode_value(data.get("threshold")),
            minimum_transfer_amount=_decode_value(data.get("minimum_transfer_amount")),
            clearing_house_id=data.get("clearing_house_id"),
            parameters=_decode_value(data.get("parameters") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class DisruptionTerms:
    """Contractual market disruption, fallback, and force majeure references (Section 11.1)."""

    fallback_convention_id: str | None = None
    disruption_policy_id: str | None = None
    force_majeure_clause_ref: str | None = None
    benchmark_cessation_policy_id: str | None = None
    deferral_limit_days: int | None = None
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "fallback_convention_id",
            _opt_text(self.fallback_convention_id, "fallback_convention_id"),
        )
        object.__setattr__(
            self,
            "disruption_policy_id",
            _opt_text(self.disruption_policy_id, "disruption_policy_id"),
        )
        object.__setattr__(
            self,
            "force_majeure_clause_ref",
            _opt_text(self.force_majeure_clause_ref, "force_majeure_clause_ref"),
        )
        object.__setattr__(
            self,
            "benchmark_cessation_policy_id",
            _opt_text(self.benchmark_cessation_policy_id, "benchmark_cessation_policy_id"),
        )
        if self.deferral_limit_days is not None:
            if isinstance(self.deferral_limit_days, bool) or not isinstance(self.deferral_limit_days, int):
                raise TypeError("deferral_limit_days must be an int or None")
            if self.deferral_limit_days < 0:
                raise ValueError("deferral_limit_days must be non-negative")
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "__term_type__": "disruption_terms",
            "fallback_convention_id": self.fallback_convention_id,
            "disruption_policy_id": self.disruption_policy_id,
            "force_majeure_clause_ref": self.force_majeure_clause_ref,
            "benchmark_cessation_policy_id": self.benchmark_cessation_policy_id,
            "deferral_limit_days": self.deferral_limit_days,
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            fallback_convention_id=data.get("fallback_convention_id"),
            disruption_policy_id=data.get("disruption_policy_id"),
            force_majeure_clause_ref=data.get("force_majeure_clause_ref"),
            benchmark_cessation_policy_id=data.get("benchmark_cessation_policy_id"),
            deferral_limit_days=data.get("deferral_limit_days"),
            parameters=_decode_value(data.get("parameters") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class TerminationTerms:
    """Contractual termination, close-out, and notice terms (Section 11.1)."""

    early_termination_permitted: bool | None = None
    mutual_termination_permitted: bool | None = None
    termination_notice_days: int | None = None
    close_out_convention_id: str | None = None
    governing_agreement_reference: str | None = None
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.early_termination_permitted is not None and not isinstance(self.early_termination_permitted, bool):
            raise TypeError("early_termination_permitted must be a bool or None")
        if self.mutual_termination_permitted is not None and not isinstance(self.mutual_termination_permitted, bool):
            raise TypeError("mutual_termination_permitted must be a bool or None")
        if self.termination_notice_days is not None:
            if isinstance(self.termination_notice_days, bool) or not isinstance(self.termination_notice_days, int):
                raise TypeError("termination_notice_days must be an int or None")
            if self.termination_notice_days < 0:
                raise ValueError("termination_notice_days must be non-negative")
        object.__setattr__(
            self,
            "close_out_convention_id",
            _opt_text(self.close_out_convention_id, "close_out_convention_id"),
        )
        object.__setattr__(
            self,
            "governing_agreement_reference",
            _opt_text(self.governing_agreement_reference, "governing_agreement_reference"),
        )
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "__term_type__": "termination_terms",
            "early_termination_permitted": self.early_termination_permitted,
            "mutual_termination_permitted": self.mutual_termination_permitted,
            "termination_notice_days": self.termination_notice_days,
            "close_out_convention_id": self.close_out_convention_id,
            "governing_agreement_reference": self.governing_agreement_reference,
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            early_termination_permitted=data.get("early_termination_permitted"),
            mutual_termination_permitted=data.get("mutual_termination_permitted"),
            termination_notice_days=data.get("termination_notice_days"),
            close_out_convention_id=data.get("close_out_convention_id"),
            governing_agreement_reference=data.get("governing_agreement_reference"),
            parameters=_decode_value(data.get("parameters") or {}),
        )


_TERM_CLASSES: Mapping[str, type] = MappingProxyType(
    {
        "quantity": QuantityTerms,
        "pricing": PricingTerms,
        "delivery": DeliveryTerms,
        "settlement": SettlementTerms,
        "payment": PaymentTerms,
        "underlying": UnderlyingTerms,
        "optionality": OptionalityTerms,
        "lifecycle": LifecycleTerms,
        "currency_terms": CurrencyTerms,
        "financing": FinancingTerms,
        "collateral": CollateralReferences,
        "disruption": DisruptionTerms,
        "termination": TerminationTerms,
    }
)


# ---------------------------------------------------------------------------
# Public helpers for building, inspecting, requiring, and merging terms
# ---------------------------------------------------------------------------


def build_instrument_terms(
    *,
    quantity: QuantityTerms | None = None,
    pricing: PricingTerms | None = None,
    delivery: DeliveryTerms | None = None,
    settlement: SettlementTerms | None = None,
    payment: PaymentTerms | None = None,
    underlying: UnderlyingTerms | None = None,
    optionality: OptionalityTerms | None = None,
    lifecycle: LifecycleTerms | None = None,
    currency: CurrencyTerms | str | None = None,
    financing: FinancingTerms | None = None,
    collateral: CollateralReferences | None = None,
    disruption: DisruptionTerms | None = None,
    termination: TerminationTerms | None = None,
    constraints: tuple[InstrumentConstraint, ...] = (),
    provenance: Mapping[str, TermProvenance] | None = None,
    **extra_kwargs: Any,
) -> InstrumentTerms:
    """Construct a validated :class:`InstrumentTerms` with structured term sections and provenance."""
    type_checks = (
        ("quantity", quantity, QuantityTerms),
        ("pricing", pricing, PricingTerms),
        ("delivery", delivery, DeliveryTerms),
        ("settlement", settlement, SettlementTerms),
        ("payment", payment, PaymentTerms),
        ("underlying", underlying, UnderlyingTerms),
        ("optionality", optionality, OptionalityTerms),
        ("lifecycle", lifecycle, LifecycleTerms),
        ("financing", financing, FinancingTerms),
        ("collateral", collateral, CollateralReferences),
        ("disruption", disruption, DisruptionTerms),
        ("termination", termination, TerminationTerms),
    )
    for name, val, expected_cls in type_checks:
        if val is not None and not isinstance(val, expected_cls):
            raise TypeError(f"{name} must be a {expected_cls.__name__} or None")

    cur_str: str | None = None
    cur_terms: CurrencyTerms | None = None
    if isinstance(currency, CurrencyTerms):
        cur_terms = currency
        cur_str = currency.contract_currency
    elif isinstance(currency, str):
        cur_str = currency
    elif currency is not None:
        raise TypeError("currency must be a CurrencyTerms, currency code string, or None")

    prov_clean: dict[str, TermProvenance] = {}
    if provenance is not None:
        for path, prov in provenance.items():
            if not isinstance(prov, TermProvenance):
                raise TypeError("provenance values must be TermProvenance instances")
            prov_clean[_text(str(path), "provenance key")] = prov

    # Sync structured quantity/settlement definitions if not separately supplied in extra_kwargs
    if quantity is not None and "quantity_definition" not in extra_kwargs:
        if quantity.quantity_definition is not None:
            extra_kwargs["quantity_definition"] = quantity.quantity_definition
        elif quantity.unit is not None:
            extra_kwargs["quantity_definition"] = InstrumentQuantity(
                quantity=quantity.quantity,
                unit=quantity.unit,
                basis=quantity.basis,
                multiplier=quantity.multiplier,
                lot_size=quantity.lot_size,
            )

    if settlement is not None and "settlement_definition" not in extra_kwargs:
        if settlement.settlement_definition is not None:
            extra_kwargs["settlement_definition"] = settlement.settlement_definition
        elif settlement.settlement_method is not None:
            extra_kwargs["settlement_definition"] = SettlementDefinition(
                settlement_method=settlement.settlement_method,
                settlement_currency=settlement.settlement_currency,
                delivery_mechanism=settlement.delivery_mechanism,
                convention_reference=settlement.convention_reference,
            )

    if lifecycle is not None:
        if "effective_date" not in extra_kwargs and lifecycle.effective_date is not None:
            extra_kwargs["effective_date"] = lifecycle.effective_date
        if "maturity_date" not in extra_kwargs and lifecycle.maturity_date is not None:
            extra_kwargs["maturity_date"] = lifecycle.maturity_date

    if optionality is not None and optionality.optionalities and "optionalities" not in extra_kwargs:
        extra_kwargs["optionalities"] = optionality.optionalities

    return InstrumentTerms(
        currency=cur_str,
        constraints=tuple(constraints),
        quantity=quantity,
        pricing=pricing,
        delivery=delivery,
        settlement=settlement,
        payment=payment,
        underlying=underlying,
        optionality=optionality,
        lifecycle=lifecycle,
        currency_terms=cur_terms,
        financing=financing,
        collateral=collateral,
        disruption=disruption,
        termination=termination,
        provenance=prov_clean,
        **extra_kwargs,
    )


def get_term_provenance(terms: InstrumentTerms, field_path: str) -> TermProvenance | None:
    """Return the recorded :class:`TermProvenance` for ``field_path``, or ``None`` if untracked."""
    if not isinstance(terms, InstrumentTerms):
        raise TypeError("terms must be an InstrumentTerms instance")
    key = _text(field_path, "field_path")
    raw = terms.provenance.get(key)
    if raw is None:
        return None
    if isinstance(raw, TermProvenance):
        return raw
    if isinstance(raw, Mapping):
        return TermProvenance.from_dict(raw)
    return None


def _lookup_path(obj: Any, field_path: str) -> Any:
    current = obj
    for part in field_path.split("."):
        if current is None:
            return None
        if isinstance(current, Mapping):
            current = current.get(part)
        elif hasattr(current, part):
            current = getattr(current, part)
        else:
            return None
    return current


def resolve_term_value(
    terms: InstrumentTerms,
    field_path: str,
    *,
    require_present: bool = False,
) -> tuple[Any, TermProvenance | None]:
    """Resolve ``(value, provenance)`` for ``field_path`` without fabricating missing defaults."""
    if not isinstance(terms, InstrumentTerms):
        raise TypeError("terms must be an InstrumentTerms instance")
    key = _text(field_path, "field_path")
    val = _lookup_path(terms, key)
    if val is None and require_present:
        raise ValueError(
            f"Missing required contractual term {key!r}; Commodex will not silently substitute a default assumption"
        )
    return val, get_term_provenance(terms, key)


def require_term(terms: InstrumentTerms, field_path: str) -> Any:
    """Return the explicit contractual value at ``field_path``, raising ``ValueError`` if absent."""
    val, _ = resolve_term_value(terms, field_path, require_present=True)
    return val


def merge_terms(
    base_terms: InstrumentTerms,
    override_terms: InstrumentTerms,
    *,
    override_origin: TermOrigin = TermOrigin.PERMITTED_OVERRIDE,
    source_reference: str | None = None,
    effective_date: date | None = None,
    as_of: datetime | UTCTimestamp | None = None,
) -> InstrumentTerms:
    """Merge non-None contractual overrides onto ``base_terms`` while preserving field-level provenance."""
    if not isinstance(base_terms, InstrumentTerms) or not isinstance(override_terms, InstrumentTerms):
        raise TypeError("base_terms and override_terms must be InstrumentTerms instances")
    orig = (
        override_origin
        if isinstance(override_origin, TermOrigin)
        else TermOrigin(str(override_origin).strip().lower())
    )

    merged_prov: dict[str, Any] = dict(base_terms.provenance)
    updates: dict[str, Any] = {}

    scalar_and_section_fields = (
        "effective_date",
        "maturity_date",
        "currency",
        "quantity_definition",
        "notional_definition",
        "settlement_definition",
        "quantity",
        "pricing",
        "delivery",
        "settlement",
        "payment",
        "underlying",
        "optionality",
        "lifecycle",
        "currency_terms",
        "financing",
        "collateral",
        "disruption",
        "termination",
    )
    for fname in scalar_and_section_fields:
        ov = getattr(override_terms, fname)
        if ov is not None:
            updates[fname] = ov
            merged_prov[fname] = TermProvenance(
                field_path=fname,
                origin=orig,
                source_reference=source_reference,
                effective_date=effective_date,
                as_of=as_of,
            )

    for tuple_field in (
        "convention_references",
        "calendar_references",
        "observation_requirements",
        "payoff_requirements",
        "cashflow_requirements",
        "obligations",
        "constraints",
        "optionalities",
        "parties",
        "legs",
    ):
        ov_tuple = getattr(override_terms, tuple_field)
        if ov_tuple:
            updates[tuple_field] = ov_tuple
            merged_prov[tuple_field] = TermProvenance(
                field_path=tuple_field,
                origin=orig,
                source_reference=source_reference,
                effective_date=effective_date,
                as_of=as_of,
            )

    if override_terms.parameters:
        merged_params = dict(base_terms.parameters)
        for pk, pv in override_terms.parameters.items():
            merged_params[pk] = pv
            merged_prov[f"parameters.{pk}"] = TermProvenance(
                field_path=f"parameters.{pk}",
                origin=orig,
                source_reference=source_reference,
                effective_date=effective_date,
                as_of=as_of,
            )
        updates["parameters"] = merged_params

    # Explicit provenance supplied on override_terms takes precedence
    for k, v in override_terms.provenance.items():
        merged_prov[k] = v
    updates["provenance"] = merged_prov

    return replace(base_terms, **updates)

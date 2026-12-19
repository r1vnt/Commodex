"""Settlement requirement bindings connecting Base instruments to Core Settlement (Section 21).

Binds instrument terms, capabilities, and legs to the existing Core Settlement
convention infrastructure (:class:`SettlementMethod`, :class:`SettlementEvent`,
:class:`SettlementReference`, :class:`FinalSettlementConvention`) and Base
obligation requirements without reproducing Core settlement mathematics.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...core.conventions.settlement.enums import SettlementEvent, SettlementMethod
from ...core.conventions.settlement.final import FinalObligationKind, FinalSettlementConvention, RequiredObligationSpec
from ...core.conventions.settlement.types import SettlementReference
from ..specifications.settlement.method import CASH_METHODS as _CASH_METHODS, PHYSICAL_METHODS
from ..specifications.identifiers import _text
from .base import BaseInstrument, CompositeInstrument
from .context import _coerce_decimal, _opt_text
from .contract import InstrumentContract
from .enums import (
    ClearingType,
    DependencyType,
    InstrumentCapability,
    InstrumentType,
    UnderlyingType,
    ValidationSeverity,
)
from .obligations import ObligationRequirement, get_obligation_requirements
from .types import (
    InstrumentDependency,
    InstrumentLeg,
    InstrumentValidationIssue,
    InstrumentValidationResult,
    _encode_value,
    _freeze_mapping,
)
from .underlying import _classify_unit_dimension

__all__ = (
    # Re-exported Core Settlement types (no competing models or duplicated math)
    "SettlementMethod",
    "SettlementEvent",
    "SettlementReference",
    "FinalSettlementConvention",
    "FinalObligationKind",
    "RequiredObligationSpec",
    # Section 21.1 — Settlement outcomes & requirement descriptors
    "SettlementOutcome",
    "SettlementQuantityBasis",
    "DailySettlementRequirement",
    "FinalSettlementRequirement",
    # Section 21.2 — All 9 required public functions
    "get_settlement_method",
    "get_settlement_reference",
    "get_daily_settlement_requirements",
    "get_final_settlement_requirements",
    "get_supported_settlement_outcomes",
    "get_settlement_currency",
    "get_settlement_quantity_basis",
    "get_settlement_dependencies",
    "validate_settlement_compatibility",
)


# ---------------------------------------------------------------------------
# Section 21.1 — Settlement Outcomes (10 Outcomes)
# ---------------------------------------------------------------------------


class SettlementOutcome(StrEnum):
    """All 10 contractual settlement outcomes supported by Base instruments (Section 21.1)."""

    CASH_PAYMENT = "cash_payment"
    PHYSICAL_DELIVERY = "physical_delivery"
    ENTITLEMENT_TRANSFER = "entitlement_transfer"
    FUTURES_POSITION_CREATION = "futures_position_creation"
    FORWARD_CREATION = "forward_creation"
    SWAP_CREATION = "swap_creation"
    MULTIPLE_OBLIGATIONS = "multiple_obligations"
    CONDITIONAL_OUTCOME = "conditional_outcome"
    PROVISIONAL_SETTLEMENT = "provisional_settlement"
    NO_FURTHER_OBLIGATION = "no_further_obligation"


_METHOD_ALIASES: dict[str, SettlementMethod] = {
    "cash": SettlementMethod.CASH,
    "cash_settled": SettlementMethod.CASH,
    "monetary": SettlementMethod.CASH,
    "physical": SettlementMethod.PHYSICAL,
    "physically_settled": SettlementMethod.PHYSICAL,
    "delivery": SettlementMethod.PHYSICAL,
    "optional": SettlementMethod.OPTIONAL,
    "election": SettlementMethod.OPTIONAL,
    "hybrid": SettlementMethod.HYBRID,
    "mixed": SettlementMethod.HYBRID,
    "in_kind": SettlementMethod.IN_KIND,
    "entitlement": SettlementMethod.IN_KIND,
    "net_cash": SettlementMethod.NET_CASH,
    "gross_cash": SettlementMethod.GROSS_CASH,
    "net_physical": SettlementMethod.NET_PHYSICAL,
    "gross_physical": SettlementMethod.GROSS_PHYSICAL,
    # Position creation exercises still settle via Core SettlementMethod (in_kind/optional/cash)
    "position_creation": SettlementMethod.IN_KIND,
    "futures": SettlementMethod.IN_KIND,
    "futures_position": SettlementMethod.IN_KIND,
}

# In-kind discharge has its own outcome handling here.
_PHYSICAL_METHODS = PHYSICAL_METHODS - {SettlementMethod.IN_KIND}


def _coerce_settlement_method(raw: SettlementMethod | str) -> SettlementMethod:
    if isinstance(raw, SettlementMethod):
        return raw
    key = _text(str(raw), "settlement_method").lower()
    if key in _METHOD_ALIASES:
        return _METHOD_ALIASES[key]
    return SettlementMethod(key)


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementQuantityBasis:
    """Contractual quantity and unit basis governing settlement calculations."""

    unit: str | None = None
    dimension: str | None = None
    quantity_model: str | None = None
    lot_size: Decimal | None = None
    settlement_currency: str | None = None
    delivery_mechanism: str | None = None
    is_provisional_capable: bool = False
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        unit = _opt_text(self.unit, "unit")
        object.__setattr__(self, "unit", unit)
        dim = _opt_text(self.dimension, "dimension")
        if dim is None and unit is not None:
            dim = _classify_unit_dimension(unit)
        object.__setattr__(self, "dimension", dim)
        object.__setattr__(self, "quantity_model", _opt_text(self.quantity_model, "quantity_model"))
        lot = _coerce_decimal(self.lot_size, "lot_size")
        if lot is not None and lot <= 0:
            raise ValueError("lot_size must be positive")
        object.__setattr__(self, "lot_size", lot)
        cur = _opt_text(self.settlement_currency, "settlement_currency")
        object.__setattr__(self, "settlement_currency", cur.upper() if cur is not None else None)
        object.__setattr__(self, "delivery_mechanism", _opt_text(self.delivery_mechanism, "delivery_mechanism"))
        if not isinstance(self.is_provisional_capable, bool):
            raise TypeError("is_provisional_capable must be a bool")
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "unit": self.unit,
            "dimension": self.dimension,
            "quantity_model": self.quantity_model,
            "lot_size": _encode_value(self.lot_size),
            "settlement_currency": self.settlement_currency,
            "delivery_mechanism": self.delivery_mechanism,
            "is_provisional_capable": self.is_provisional_capable,
            "parameters": _encode_value(self.parameters),
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class DailySettlementRequirement:
    """Declarative binding for interim / daily variation settlement (no variation math)."""

    required: bool
    event: SettlementEvent = SettlementEvent.DAILY_VARIATION
    currency: str | None = None
    settlement_reference: SettlementReference | None = None
    calendar_id: str | None = None
    supports_intraday: bool = False
    requires_variation_margin: bool = False
    description: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.required, bool):
            raise TypeError("required must be a bool")
        ev = self.event if isinstance(self.event, SettlementEvent) else SettlementEvent(str(self.event).strip().lower())
        object.__setattr__(self, "event", ev)
        cur = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", cur.upper() if cur is not None else None)
        if self.settlement_reference is not None and not isinstance(self.settlement_reference, SettlementReference):
            raise TypeError("settlement_reference must be a Core SettlementReference or None")
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        if not isinstance(self.supports_intraday, bool):
            raise TypeError("supports_intraday must be a bool")
        if not isinstance(self.requires_variation_margin, bool):
            raise TypeError("requires_variation_margin must be a bool")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

    def to_dict(self) -> dict[str, Any]:
        return {
            "required": self.required,
            "event": self.event.value,
            "currency": self.currency,
            "settlement_reference": (
                {
                    "convention_id": str(self.settlement_reference.convention_id),
                    "version": str(self.settlement_reference.version) if self.settlement_reference.version else None,
                }
                if self.settlement_reference is not None
                else None
            ),
            "calendar_id": self.calendar_id,
            "supports_intraday": self.supports_intraday,
            "requires_variation_margin": self.requires_variation_margin,
            "description": self.description,
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class FinalSettlementRequirement:
    """Declarative binding for final discharge requirements (delegating math to Core Settlement)."""

    method: SettlementMethod
    event: SettlementEvent = SettlementEvent.FINAL_SETTLEMENT
    supported_outcomes: tuple[SettlementOutcome, ...] = ()
    currency: str | None = None
    quantity_basis: SettlementQuantityBasis | None = None
    settlement_reference: SettlementReference | None = None
    calendar_id: str | None = None
    allow_provisional: bool = False
    requires_prior_variation_reference: bool = False
    obligations: tuple[ObligationRequirement, ...] = ()
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "method", _coerce_settlement_method(self.method))
        ev = self.event if isinstance(self.event, SettlementEvent) else SettlementEvent(str(self.event).strip().lower())
        object.__setattr__(self, "event", ev)
        outcomes = tuple(
            o if isinstance(o, SettlementOutcome) else SettlementOutcome(str(o).strip().lower())
            for o in self.supported_outcomes
        )
        object.__setattr__(self, "supported_outcomes", outcomes)
        cur = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", cur.upper() if cur is not None else None)
        if self.quantity_basis is not None and not isinstance(self.quantity_basis, SettlementQuantityBasis):
            raise TypeError("quantity_basis must be a SettlementQuantityBasis or None")
        if self.settlement_reference is not None and not isinstance(self.settlement_reference, SettlementReference):
            raise TypeError("settlement_reference must be a Core SettlementReference or None")
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        if not isinstance(self.allow_provisional, bool):
            raise TypeError("allow_provisional must be a bool")
        if not isinstance(self.requires_prior_variation_reference, bool):
            raise TypeError("requires_prior_variation_reference must be a bool")
        object.__setattr__(self, "obligations", tuple(self.obligations))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

    def to_dict(self) -> dict[str, Any]:
        return {
            "method": self.method.value,
            "event": self.event.value,
            "supported_outcomes": [o.value for o in self.supported_outcomes],
            "currency": self.currency,
            "quantity_basis": self.quantity_basis.to_dict() if self.quantity_basis is not None else None,
            "settlement_reference": (
                {
                    "convention_id": str(self.settlement_reference.convention_id),
                    "version": str(self.settlement_reference.version) if self.settlement_reference.version else None,
                }
                if self.settlement_reference is not None
                else None
            ),
            "calendar_id": self.calendar_id,
            "allow_provisional": self.allow_provisional,
            "requires_prior_variation_reference": self.requires_prior_variation_reference,
            "obligations": [o.to_dict() for o in self.obligations],
            "description": self.description,
        }


# ---------------------------------------------------------------------------
# Internal extraction helpers
# ---------------------------------------------------------------------------


def _unwrap(target: BaseInstrument | InstrumentContract | InstrumentLeg) -> tuple[BaseInstrument | None, Any, InstrumentLeg | None]:
    if isinstance(target, InstrumentLeg):
        return None, None, target
    if isinstance(target, InstrumentContract):
        return target.instrument, target.terms, None
    if isinstance(target, BaseInstrument):
        return target, target.terms, None
    raise TypeError(f"Unsupported settlement target type: {type(target).__name__}")


def _get_settlement_calendar_id(inst: BaseInstrument | None, terms: Any) -> str | None:
    if terms is not None:
        sd = getattr(terms, "settlement_definition", None)
        if sd is not None and sd.parameters.get("settlement_calendar_id"):
            return str(sd.parameters["settlement_calendar_id"])
        st = getattr(terms, "settlement", None)
        if st is not None and getattr(st, "calendar_id", None):
            return str(st.calendar_id)
        for cal in getattr(terms, "calendar_references", ()):
            if (cal.role or "").lower() in {"settlement", "payment"}:
                return cal.calendar_id
        cals = getattr(terms, "calendar_references", ())
        if cals:
            return cals[0].calendar_id
    if inst is not None:
        cals = inst.get_calendar_references()
        for cal in cals:
            if (cal.role or "").lower() in {"settlement", "payment"}:
                return cal.calendar_id
        if cals:
            return cals[0].calendar_id
    return None


def _is_provisional_enabled(inst: BaseInstrument | None, terms: Any) -> bool:
    if inst is not None and InstrumentCapability.PROVISIONALLY_PRICED in inst.capabilities:
        return True
    if terms is not None:
        sd = getattr(terms, "settlement_definition", None)
        if sd is not None and bool(sd.parameters.get("allow_provisional")):
            return True
        st = getattr(terms, "settlement", None)
        if st is not None and bool(getattr(st, "allow_provisional", False)):
            return True
        params = getattr(terms, "parameters", {}) or {}
        if bool(params.get("allow_provisional") or params.get("provisional_settlement")):
            return True
    return False


# ---------------------------------------------------------------------------
# Section 21.2 — All 9 Required Public Functions
# ---------------------------------------------------------------------------


def get_settlement_method(
    target: BaseInstrument | InstrumentContract | InstrumentLeg,
) -> SettlementMethod:
    """Resolve the canonical Core :class:`SettlementMethod` bound to an instrument, contract, or leg."""
    inst, terms, leg = _unwrap(target)

    if leg is not None:
        if leg.settlement_definition is not None:
            return _coerce_settlement_method(leg.settlement_definition.settlement_method)
        if leg.role == "physical" or leg.leg_type == "physical":
            return SettlementMethod.PHYSICAL
        if leg.leg_type == "entitlement":
            return SettlementMethod.IN_KIND
        return SettlementMethod.CASH

    if terms is not None:
        if terms.settlement_definition is not None:
            return _coerce_settlement_method(terms.settlement_definition.settlement_method)
        if terms.settlement is not None and getattr(terms.settlement, "settlement_method", None):
            return _coerce_settlement_method(terms.settlement.settlement_method)
        params = getattr(terms, "parameters", {}) or {}
        if params.get("settlement_method"):
            return _coerce_settlement_method(params["settlement_method"])

    if inst is not None:
        caps = inst.capabilities
        has_cash = InstrumentCapability.CASH_SETTLEABLE in caps
        has_phys = InstrumentCapability.PHYSICALLY_SETTLEABLE in caps
        if has_cash and has_phys:
            has_election = any(
                o.optionality_type in {"settlement", "settlement_election"} or bool(o.settlement_options)
                for o in (getattr(terms, "optionalities", ()) if terms is not None else ())
            )
            return SettlementMethod.OPTIONAL if has_election else SettlementMethod.HYBRID
        if has_phys:
            return SettlementMethod.PHYSICAL
        if has_cash:
            return SettlementMethod.CASH
        if inst.instrument_type is InstrumentType.PHYSICAL:
            return SettlementMethod.PHYSICAL
        if inst.instrument_type is InstrumentType.ENTITLEMENT:
            return SettlementMethod.IN_KIND
        if inst.instrument_type is InstrumentType.HYBRID:
            return SettlementMethod.HYBRID
        if isinstance(inst, CompositeInstrument):
            methods = {get_settlement_method(c) for c in inst.components}
            if len(methods) == 1:
                return next(iter(methods))
            return SettlementMethod.HYBRID

    return SettlementMethod.CASH


def get_settlement_reference(
    target: BaseInstrument | InstrumentContract | InstrumentLeg,
) -> SettlementReference | None:
    """Return the Core :class:`SettlementReference` bound to an instrument, contract, or leg."""
    inst, terms, leg = _unwrap(target)

    if leg is not None:
        if leg.settlement_definition is not None and leg.settlement_definition.convention_reference is not None:
            cr = leg.settlement_definition.convention_reference
            return SettlementReference(
                convention_id=cr.convention_id,
                version=cr.version,
            )
        if leg.settlement_reference is not None:
            return SettlementReference(
                convention_id=leg.settlement_reference.convention_id,
                version=leg.settlement_reference.version,
            )
        return None

    if terms is not None:
        sd = getattr(terms, "settlement_definition", None)
        if sd is not None and sd.convention_reference is not None:
            return SettlementReference(
                convention_id=sd.convention_reference.convention_id,
                version=sd.convention_reference.version,
            )
        st = getattr(terms, "settlement", None)
        if st is not None:
            cr = getattr(st, "convention_reference", None)
            if cr is not None:
                return SettlementReference(convention_id=cr.convention_id, version=cr.version)
            cid = getattr(st, "settlement_convention_id", None)
            if cid:
                return SettlementReference(convention_id=str(cid))
        params = getattr(terms, "parameters", {}) or {}
        if params.get("settlement_convention_id"):
            return SettlementReference(
                convention_id=str(params["settlement_convention_id"]),
                version=params.get("settlement_convention_version"),
            )

    if inst is not None:
        for cr in inst.get_convention_references():
            if "settle" in str(cr.convention_id).lower():
                return SettlementReference(convention_id=cr.convention_id, version=cr.version)
    return None


def get_settlement_currency(
    target: BaseInstrument | InstrumentContract | InstrumentLeg,
) -> str | None:
    """Resolve the contractual settlement currency of an instrument, contract, or leg."""
    inst, terms, leg = _unwrap(target)

    if leg is not None:
        if leg.settlement_definition is not None and leg.settlement_definition.settlement_currency is not None:
            return leg.settlement_definition.settlement_currency
        return leg.currency

    if terms is not None:
        sd = getattr(terms, "settlement_definition", None)
        if sd is not None and sd.settlement_currency is not None:
            return sd.settlement_currency
        ct = getattr(terms, "currency_terms", None)
        if ct is not None:
            sc = getattr(ct, "settlement_currency", None) or getattr(ct, "payment_currency", None)
            if sc:
                return str(sc).upper()
        st = getattr(terms, "settlement", None)
        if st is not None and getattr(st, "settlement_currency", None):
            return str(st.settlement_currency).upper()
        if terms.currency is not None:
            return str(terms.currency).upper()

    if inst is not None and isinstance(inst, CompositeInstrument):
        curs = [get_settlement_currency(c) for c in inst.components]
        unique = {c for c in curs if c is not None}
        if len(unique) == 1:
            return next(iter(unique))
    return None


def get_settlement_quantity_basis(
    target: BaseInstrument | InstrumentContract | InstrumentLeg,
) -> SettlementQuantityBasis:
    """Return the contractual quantity and dimensional unit basis used at settlement."""
    inst, terms, leg = _unwrap(target)
    cur = get_settlement_currency(target)

    if leg is not None:
        unit = leg.quantity.unit if leg.quantity is not None else None
        dm = leg.settlement_definition.delivery_mechanism if leg.settlement_definition is not None else None
        return SettlementQuantityBasis(
            unit=unit,
            quantity_model=getattr(leg.quantity, "quantity_type", None) if leg.quantity is not None else None,
            settlement_currency=cur,
            delivery_mechanism=dm,
            is_provisional_capable=False,
        )

    unit: str | None = None
    qmodel: str | None = None
    lot_size: Decimal | None = None
    dm: str | None = None

    if terms is not None:
        qty = terms.quantity or terms.quantity_definition
        if qty is not None:
            unit = getattr(qty, "unit", None)
            qtype = getattr(qty, "quantity_type", None) or getattr(qty, "model_type", None)
            qmodel = qtype.value if hasattr(qtype, "value") else (str(qtype) if qtype is not None else type(qty).__name__.lower())
            lot_size = (
                getattr(qty, "quantity_per_lot", None)
                or getattr(qty, "quantity_per_contract", None)
                or getattr(qty, "amount", None)
            )
        if terms.settlement_definition is not None:
            dm = terms.settlement_definition.delivery_mechanism
        if dm is None and terms.delivery is not None:
            dm = getattr(terms.delivery, "delivery_mechanism", None)

    if unit is None and inst is not None and inst.underlying_references:
        unit = inst.underlying_references[0].unit

    return SettlementQuantityBasis(
        unit=unit,
        quantity_model=qmodel,
        lot_size=lot_size,
        settlement_currency=cur,
        delivery_mechanism=str(dm) if dm is not None else None,
        is_provisional_capable=_is_provisional_enabled(inst, terms),
    )


def get_supported_settlement_outcomes(
    target: BaseInstrument | InstrumentContract | InstrumentLeg,
) -> tuple[SettlementOutcome, ...]:
    """Return all contractual :class:`SettlementOutcome` possibilities for an instrument (Section 21.1)."""
    inst, terms, leg = _unwrap(target)
    method = get_settlement_method(target)
    outcomes: list[SettlementOutcome] = []

    def _add(outcome: SettlementOutcome) -> None:
        if outcome not in outcomes:
            outcomes.append(outcome)

    params = getattr(terms, "parameters", {}) or {} if terms is not None else {}
    sd_params = (
        terms.settlement_definition.parameters
        if (terms is not None and terms.settlement_definition is not None)
        else (leg.settlement_definition.parameters if (leg is not None and leg.settlement_definition is not None) else {})
    )

    # Explicit outcomes declared in parameters
    for raw_list in (params.get("settlement_outcomes"), sd_params.get("settlement_outcomes")):
        if isinstance(raw_list, (list, tuple, set, frozenset)):
            for item in raw_list:
                _add(item if isinstance(item, SettlementOutcome) else SettlementOutcome(str(item).strip().lower()))

    itype = inst.instrument_type if inst is not None else None
    caps = inst.capabilities if inst is not None else frozenset()

    # Exercise-into-instrument outcomes (options / swaptions / compound contracts)
    exercise_outcome = str(
        params.get("exercise_outcome")
        or sd_params.get("exercise_outcome")
        or ""
    ).strip().lower()
    if exercise_outcome in {"futures", "futures_position", "position_creation", "futures_position_creation"}:
        _add(SettlementOutcome.FUTURES_POSITION_CREATION)
    elif exercise_outcome in {"forward", "forward_creation"}:
        _add(SettlementOutcome.FORWARD_CREATION)
    elif exercise_outcome in {"swap", "swap_creation"}:
        _add(SettlementOutcome.SWAP_CREATION)

    # Entitlement instruments
    if itype is InstrumentType.ENTITLEMENT or InstrumentCapability.ENTITLEMENT in caps or method is SettlementMethod.IN_KIND:
        if not exercise_outcome:
            _add(SettlementOutcome.ENTITLEMENT_TRANSFER)

    # Method-driven core outcomes
    if method in _CASH_METHODS:
        _add(SettlementOutcome.CASH_PAYMENT)
    elif method in _PHYSICAL_METHODS:
        _add(SettlementOutcome.PHYSICAL_DELIVERY)
        if get_settlement_currency(target) is not None:
            _add(SettlementOutcome.CASH_PAYMENT)
    elif method is SettlementMethod.HYBRID:
        _add(SettlementOutcome.CASH_PAYMENT)
        _add(SettlementOutcome.PHYSICAL_DELIVERY)
        _add(SettlementOutcome.MULTIPLE_OBLIGATIONS)
    elif method is SettlementMethod.OPTIONAL:
        _add(SettlementOutcome.CASH_PAYMENT)
        _add(SettlementOutcome.PHYSICAL_DELIVERY)
        _add(SettlementOutcome.CONDITIONAL_OUTCOME)

    # Multi-leg / Composite / Hybrid structures
    if isinstance(inst, CompositeInstrument) or len(getattr(inst, "legs", ())) > 1 or itype is InstrumentType.HYBRID:
        _add(SettlementOutcome.MULTIPLE_OBLIGATIONS)

    # Settlement election optionality -> conditional outcome
    if terms is not None and any(
        o.optionality_type in {"settlement", "settlement_election"} or bool(o.settlement_options)
        for o in getattr(terms, "optionalities", ())
    ):
        _add(SettlementOutcome.CONDITIONAL_OUTCOME)

    # Provisional pricing / settlement
    if _is_provisional_enabled(inst, terms):
        _add(SettlementOutcome.PROVISIONAL_SETTLEMENT)

    # Options & contingent instruments can expire/lapse with no further obligation
    if (
        itype in {InstrumentType.OPTION, InstrumentType.INSURANCE}
        or InstrumentCapability.EXERCISABLE in caps
        or InstrumentCapability.CONTINGENT in caps
    ):
        _add(SettlementOutcome.NO_FURTHER_OBLIGATION)

    return tuple(outcomes)


def get_daily_settlement_requirements(
    target: BaseInstrument | InstrumentContract | InstrumentLeg,
) -> DailySettlementRequirement:
    """Expose daily / intraday variation settlement requirements without computing variation math."""
    inst, terms, leg = _unwrap(target)
    cur = get_settlement_currency(target)
    ref = get_settlement_reference(target)
    cal_id = _get_settlement_calendar_id(inst, terms)
    params = getattr(terms, "parameters", {}) or {} if terms is not None else {}
    sd_params = (
        terms.settlement_definition.parameters
        if (terms is not None and terms.settlement_definition is not None)
        else {}
    )

    explicit_daily = sd_params.get("daily_variation")
    if explicit_daily is None:
        explicit_daily = params.get("daily_variation")
    supports_intraday = bool(sd_params.get("intraday_variation") or params.get("intraday_variation"))

    clearing = str(params.get("clearing_type") or "").strip().lower()
    is_future = inst is not None and inst.instrument_type is InstrumentType.FUTURE
    is_cleared = clearing == ClearingType.CENTRALLY_CLEARED.value
    is_margined = inst is not None and InstrumentCapability.MARGINED in inst.capabilities

    required = bool(explicit_daily) if explicit_daily is not None else (is_future or is_cleared or is_margined)
    event = SettlementEvent.INTRADAY_VARIATION if (required and supports_intraday) else SettlementEvent.DAILY_VARIATION

    return DailySettlementRequirement(
        required=required,
        event=event,
        currency=cur,
        settlement_reference=ref,
        calendar_id=cal_id,
        supports_intraday=supports_intraday,
        requires_variation_margin=required,
        description=(
            "Daily variation settlement applies under clearing/exchange convention"
            if required
            else "No daily variation settlement required"
        ),
    )


def get_final_settlement_requirements(
    target: BaseInstrument | InstrumentContract | InstrumentLeg,
) -> FinalSettlementRequirement:
    """Expose final settlement requirements bound to Core Settlement and Base obligations."""
    inst, terms, _ = _unwrap(target)
    method = get_settlement_method(target)
    outcomes = get_supported_settlement_outcomes(target)
    cur = get_settlement_currency(target)
    qbasis = get_settlement_quantity_basis(target)
    ref = get_settlement_reference(target)
    cal_id = _get_settlement_calendar_id(inst, terms)
    daily = get_daily_settlement_requirements(target)
    obligations = get_obligation_requirements(target)
    allow_prov = _is_provisional_enabled(inst, terms)

    event = SettlementEvent.FINAL_SETTLEMENT
    if method in _PHYSICAL_METHODS and not daily.required:
        event = SettlementEvent.PHYSICAL_DELIVERY
    elif allow_prov:
        event = SettlementEvent.PROVISIONAL_SETTLEMENT

    return FinalSettlementRequirement(
        method=method,
        event=event,
        supported_outcomes=outcomes,
        currency=cur,
        quantity_basis=qbasis,
        settlement_reference=ref,
        calendar_id=cal_id,
        allow_provisional=allow_prov,
        requires_prior_variation_reference=daily.required,
        obligations=obligations,
        description=f"Final settlement via {method.value} ({len(outcomes)} supported outcome(s))",
    )


def get_settlement_dependencies(
    target: BaseInstrument | InstrumentContract | InstrumentLeg,
) -> tuple[InstrumentDependency, ...]:
    """Return upstream :class:`InstrumentDependency` records required to execute settlement."""
    inst, terms, leg = _unwrap(target)
    deps: list[InstrumentDependency] = []
    seen: set[tuple[str, str]] = set()

    def _add(dep: InstrumentDependency) -> None:
        key = (dep.dependency_type, dep.target_id)
        if key not in seen:
            seen.add(key)
            deps.append(dep)

    sref = get_settlement_reference(target)
    if sref is not None:
        _add(
            InstrumentDependency(
                dependency_id=f"CONV:{sref.convention_id}",
                dependency_type=DependencyType.CONVENTION.value,
                target_id=str(sref.convention_id),
                version=str(sref.version) if sref.version is not None else None,
                required=True,
                description="Settlement convention reference",
            )
        )

    cal_id = _get_settlement_calendar_id(inst, terms)
    if cal_id:
        _add(
            InstrumentDependency(
                dependency_id=f"CAL:{cal_id}",
                dependency_type=DependencyType.CALENDAR.value,
                target_id=cal_id,
                required=True,
                description="Settlement/payment calendar",
            )
        )

    params = getattr(terms, "parameters", {}) or {} if terms is not None else {}
    if params.get("fx_reference"):
        _add(
            InstrumentDependency(
                dependency_id=f"FX:{params['fx_reference']}",
                dependency_type=DependencyType.FX.value,
                target_id=str(params["fx_reference"]),
                required=True,
                description="Settlement FX conversion reference",
            )
        )

    method = get_settlement_method(target)
    if method in _PHYSICAL_METHODS or method in {SettlementMethod.HYBRID, SettlementMethod.OPTIONAL}:
        loc = params.get("delivery_location") or params.get("location_reference")
        if loc:
            _add(
                InstrumentDependency(
                    dependency_id=f"LOC:{loc}",
                    dependency_type=DependencyType.LOCATION.value,
                    target_id=str(loc),
                    required=True,
                    description="Physical settlement delivery location",
                )
            )
        qual = params.get("quality_reference") or params.get("grade_id")
        if qual:
            _add(
                InstrumentDependency(
                    dependency_id=f"QUAL:{qual}",
                    dependency_type=DependencyType.QUALITY.value,
                    target_id=str(qual),
                    required=True,
                    description="Physical settlement quality specification",
                )
            )

    outcomes = get_supported_settlement_outcomes(target)
    if any(
        o in outcomes
        for o in (
            SettlementOutcome.FUTURES_POSITION_CREATION,
            SettlementOutcome.FORWARD_CREATION,
            SettlementOutcome.SWAP_CREATION,
        )
    ):
        if inst is not None:
            for u in inst.underlying_references:
                if u.instrument_id is not None:
                    _add(
                        InstrumentDependency(
                            dependency_id=f"INST:{u.instrument_id}",
                            dependency_type=DependencyType.INSTRUMENT.value,
                            target_id=str(u.instrument_id),
                            required=True,
                            description="Target instrument created on exercise settlement",
                        )
                    )
    return tuple(deps)


def validate_settlement_compatibility(
    target: BaseInstrument | InstrumentContract | InstrumentLeg,
) -> InstrumentValidationResult:
    """Validate compatibility of settlement method, outcomes, currency, quantity basis, and capabilities."""
    inst, terms, _ = _unwrap(target)
    method = get_settlement_method(target)
    outcomes = get_supported_settlement_outcomes(target)
    settle_cur = get_settlement_currency(target)
    qbasis = get_settlement_quantity_basis(target)
    issues: list[InstrumentValidationIssue] = []

    # 1. Monetary settlement requires settlement currency
    if SettlementOutcome.CASH_PAYMENT in outcomes and settle_cur is None:
        issues.append(
            InstrumentValidationIssue(
                code="SETTLEMENT_MISSING_CURRENCY",
                message=f"Settlement method {method.value!r} requires a settlement currency",
                severity=ValidationSeverity.ERROR,
                field_path="terms.settlement_definition.settlement_currency",
            )
        )

    # 2. Pure cash settlement should not declare a physical delivery mechanism
    if method in _CASH_METHODS and qbasis.delivery_mechanism is not None:
        issues.append(
            InstrumentValidationIssue(
                code="CASH_SETTLEMENT_WITH_DELIVERY_MECHANISM",
                message=f"Cash-settled instrument declares physical delivery_mechanism={qbasis.delivery_mechanism!r}",
                severity=ValidationSeverity.ERROR,
                field_path="terms.settlement_definition.delivery_mechanism",
            )
        )

    # 3. Physical settlement requires a quantity unit and rejects non-physical financial observables
    if method in _PHYSICAL_METHODS:
        if qbasis.unit is None:
            issues.append(
                InstrumentValidationIssue(
                    code="PHYSICAL_SETTLEMENT_MISSING_UNIT",
                    message="Physically settled instrument requires a quantity unit",
                    severity=ValidationSeverity.ERROR,
                    field_path="terms.quantity.unit",
                )
            )
        if inst is not None:
            for u in inst.underlying_references:
                if u.underlying_type in {
                    UnderlyingType.INTEREST_RATE,
                    UnderlyingType.FX_RATE,
                    UnderlyingType.WEATHER_OBSERVATION,
                    UnderlyingType.WEATHER_INDEX,
                }:
                    issues.append(
                        InstrumentValidationIssue(
                            code="PHYSICAL_SETTLEMENT_INCOMPATIBLE_UNDERLYING",
                            message=(
                                f"Physically settled instrument cannot settle physically on non-physical "
                                f"underlying {u.reference_id!r} ({u.underlying_type.value})"
                            ),
                            severity=ValidationSeverity.ERROR,
                            field_path="underlying_references",
                        )
                    )

    # 4. Capability vs declared settlement method contradictions
    if inst is not None:
        caps = inst.capabilities
        if (
            method in _PHYSICAL_METHODS
            and InstrumentCapability.CASH_SETTLEABLE in caps
            and InstrumentCapability.PHYSICALLY_SETTLEABLE not in caps
        ):
            issues.append(
                InstrumentValidationIssue(
                    code="SETTLEMENT_CAPABILITY_MISMATCH",
                    message="Instrument declares physical settlement_method but capabilities only allow CASH_SETTLEABLE",
                    severity=ValidationSeverity.ERROR,
                    field_path="capabilities",
                )
            )
        if (
            method in _CASH_METHODS
            and InstrumentCapability.PHYSICALLY_SETTLEABLE in caps
            and InstrumentCapability.CASH_SETTLEABLE not in caps
        ):
            issues.append(
                InstrumentValidationIssue(
                    code="SETTLEMENT_CAPABILITY_MISMATCH",
                    message="Instrument declares cash settlement_method but capabilities only allow PHYSICALLY_SETTLEABLE",
                    severity=ValidationSeverity.ERROR,
                    field_path="capabilities",
                )
            )

    # 5. Derivative exercise into underlying contract requires underlying reference
    if any(
        o in outcomes
        for o in (
            SettlementOutcome.FUTURES_POSITION_CREATION,
            SettlementOutcome.FORWARD_CREATION,
            SettlementOutcome.SWAP_CREATION,
        )
    ):
        if inst is not None and not inst.underlying_references:
            issues.append(
                InstrumentValidationIssue(
                    code="POSITION_CREATION_MISSING_UNDERLYING",
                    message="Exercise outcome creates an underlying contract but no underlying_references are declared",
                    severity=ValidationSeverity.ERROR,
                    field_path="underlying_references",
                )
            )

    # 6. Cross-currency settlement without explicit FX reference
    contract_cur = terms.currency if terms is not None else None
    params = getattr(terms, "parameters", {}) or {} if terms is not None else {}
    fx = params.get("fx_reference") or getattr(getattr(terms, "currency_terms", None), "fx_reference_id", None)
    if settle_cur is not None and contract_cur is not None and settle_cur != contract_cur and not fx:
        issues.append(
            InstrumentValidationIssue(
                code="CROSS_CURRENCY_SETTLEMENT_MISSING_FX",
                message=(
                    f"Settlement currency {settle_cur!r} differs from contract currency {contract_cur!r} "
                    "without an explicit FX conversion reference"
                ),
                severity=ValidationSeverity.ERROR,
                field_path="terms.parameters.fx_reference",
            )
        )

    return InstrumentValidationResult(
        is_valid=not any(i.severity is ValidationSeverity.ERROR for i in issues),
        issues=tuple(issues),
    )

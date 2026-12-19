"""Contractual obligation requirements bridging Base instruments to Core & Lifecycle (Section 20).

Connects an instrument's static contractual definition (Base) directly to the
canonical obligation models already implemented in Core Settlement Conventions
(:class:`CashObligation`, :class:`PhysicalObligation`, :class:`RequiredObligationSpec`,
:class:`DocumentaryRequirement`) and Lifecycle (:class:`LinkedObligation`,
:class:`ObligationStatus`, :class:`ObligationState`).

Architectural boundary:
- **Base** identifies the *possible contractual obligations* implied by the
  instrument definition and validates their structural requirements.
- **Lifecycle** determines *which* obligations have arisen and tracks discharge.
- **Core / Cashflows** calculates concrete monetary and physical settlement amounts.

This module deliberately avoids introducing a competing cash or physical
obligation data model.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Self

from ...core.conventions.settlement.final import FinalObligationKind, RequiredObligationSpec
from ...core.conventions.settlement.physical import DocumentaryRequirement, PhysicalDeliveryMechanism
from ...core.conventions.settlement.types import (
    CashObligation,
    PhysicalObligation,
    SettlementObligation,
)
from ..lifecycle.obligations.types import (
    LinkedObligation,
    Obligation,
    ObligationAction,
    ObligationState,
    ObligationStatus,
)
from ..specifications.identifiers import CommodityId, _text
from .base import BaseInstrument, CompositeInstrument
from .context import _opt_text
from .contract import InstrumentContract
from .enums import (
    DependencyType,
    InstrumentCapability,
    InstrumentType,
    ObligationType,
    ValidationSeverity,
)
from .types import (
    InstrumentDependency,
    InstrumentLeg,
    InstrumentValidationIssue,
    InstrumentValidationResult,
    _decode_value,
    _encode_value,
    _freeze_mapping,
)

__all__ = (
    # Re-exported canonical Core & Lifecycle obligation models (no competing types!)
    "CashObligation",
    "PhysicalObligation",
    "SettlementObligation",
    "FinalObligationKind",
    "RequiredObligationSpec",
    "DocumentaryRequirement",
    "PhysicalDeliveryMechanism",
    "Obligation",
    "ObligationStatus",
    "ObligationAction",
    "LinkedObligation",
    "ObligationState",
    # Section 20.1 — Obligation categories & declarative requirement bridge
    "ContractualObligationCategory",
    "ObligationType",
    "ObligationRequirement",
    # Section 20.2 — All 6 required public functions
    "get_obligation_requirements",
    "get_cash_obligation_requirements",
    "get_physical_obligation_requirements",
    "get_contingent_obligations",
    "get_obligation_dependencies",
    "validate_obligation_requirements",
)


# ---------------------------------------------------------------------------
# Section 20.1 — Obligation Coverage (10 Categories)
# ---------------------------------------------------------------------------


class ContractualObligationCategory(StrEnum):
    """All 10 contractual obligation categories covered by Base instruments (Section 20.1)."""

    MONETARY_PAYMENT = "monetary_payment"
    PHYSICAL_DELIVERY = "physical_delivery"
    PREMIUM = "premium"
    ENTITLEMENT_TRANSFER = "entitlement_transfer"
    POSITION_CREATION = "position_creation"
    CAPACITY_PROVISION = "capacity_provision"
    STORAGE_SERVICE = "storage_service"
    DOCUMENTARY_PERFORMANCE = "documentary_performance"
    FINANCING_REPAYMENT = "financing_repayment"
    CONTINGENT_OBLIGATION = "contingent_obligation"


_CATEGORY_TO_OBLIGATION_TYPE: dict[ContractualObligationCategory, ObligationType] = {
    ContractualObligationCategory.MONETARY_PAYMENT: ObligationType.CASH,
    ContractualObligationCategory.PHYSICAL_DELIVERY: ObligationType.PHYSICAL,
    ContractualObligationCategory.PREMIUM: ObligationType.CASH,
    ContractualObligationCategory.ENTITLEMENT_TRANSFER: ObligationType.ENTITLEMENT,
    ContractualObligationCategory.POSITION_CREATION: ObligationType.CASH,
    ContractualObligationCategory.CAPACITY_PROVISION: ObligationType.SERVICE,
    ContractualObligationCategory.STORAGE_SERVICE: ObligationType.SERVICE,
    ContractualObligationCategory.DOCUMENTARY_PERFORMANCE: ObligationType.DOCUMENTARY,
    ContractualObligationCategory.FINANCING_REPAYMENT: ObligationType.CASH,
    ContractualObligationCategory.CONTINGENT_OBLIGATION: ObligationType.CASH,
}

_CATEGORY_TO_CORE_KIND: dict[ContractualObligationCategory, FinalObligationKind] = {
    ContractualObligationCategory.MONETARY_PAYMENT: FinalObligationKind.CASH_PAYMENT,
    ContractualObligationCategory.PHYSICAL_DELIVERY: FinalObligationKind.PHYSICAL_DELIVERY,
    ContractualObligationCategory.PREMIUM: FinalObligationKind.CASH_PAYMENT,
    ContractualObligationCategory.ENTITLEMENT_TRANSFER: FinalObligationKind.PHYSICAL_DELIVERY,
    ContractualObligationCategory.POSITION_CREATION: FinalObligationKind.FUTURES_POSITION_CREATION,
    ContractualObligationCategory.CAPACITY_PROVISION: FinalObligationKind.PHYSICAL_DELIVERY,
    ContractualObligationCategory.STORAGE_SERVICE: FinalObligationKind.PHYSICAL_DELIVERY,
    ContractualObligationCategory.FINANCING_REPAYMENT: FinalObligationKind.REDEMPTION_PAYMENT,
    ContractualObligationCategory.CONTINGENT_OBLIGATION: FinalObligationKind.CASH_PAYMENT,
}

_CASH_CATEGORIES: frozenset[ContractualObligationCategory] = frozenset(
    {
        ContractualObligationCategory.MONETARY_PAYMENT,
        ContractualObligationCategory.PREMIUM,
        ContractualObligationCategory.FINANCING_REPAYMENT,
    }
)

_PHYSICAL_CATEGORIES: frozenset[ContractualObligationCategory] = frozenset(
    {
        ContractualObligationCategory.PHYSICAL_DELIVERY,
        ContractualObligationCategory.ENTITLEMENT_TRANSFER,
        ContractualObligationCategory.CAPACITY_PROVISION,
        ContractualObligationCategory.STORAGE_SERVICE,
        ContractualObligationCategory.DOCUMENTARY_PERFORMANCE,
    }
)


def _coerce_category(value: ContractualObligationCategory | str) -> ContractualObligationCategory:
    if isinstance(value, ContractualObligationCategory):
        return value
    return ContractualObligationCategory(str(value).strip().lower())


def _coerce_obligation_type(value: ObligationType | str) -> ObligationType:
    if isinstance(value, ObligationType):
        return value
    return ObligationType(str(value).strip().lower())


@dataclass(frozen=True, slots=True, kw_only=True)
class ObligationRequirement:
    """Declarative contractual obligation requirement mapped onto Core & Lifecycle models.

    Describes a *possible* obligation implied by the instrument definition
    without asserting that the obligation has arisen or computing its amount.
    """

    requirement_id: str
    category: ContractualObligationCategory
    obligation_type: ObligationType | None = None
    role: str = "contractual_obligation"
    is_contingent: bool = False
    required: bool = True
    direction: str | None = None
    currency: str | None = None
    unit: str | None = None
    commodity_id: CommodityId | None = None
    location_id: str | None = None
    delivery_mechanism: PhysicalDeliveryMechanism | str | None = None
    trigger_event: str | None = None
    condition_expression: str | None = None
    settlement_convention_id: str | None = None
    calendar_id: str | None = None
    underlying_instrument_id: str | None = None
    leg_id: str | None = None
    description: str = ""
    core_spec: RequiredObligationSpec | DocumentaryRequirement | None = None
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "requirement_id", _text(self.requirement_id, "requirement_id"))
        cat = _coerce_category(self.category)
        object.__setattr__(self, "category", cat)
        otype = (
            _CATEGORY_TO_OBLIGATION_TYPE[cat]
            if self.obligation_type is None
            else _coerce_obligation_type(self.obligation_type)
        )
        object.__setattr__(self, "obligation_type", otype)
        object.__setattr__(self, "role", _text(self.role, "role"))
        if not isinstance(self.is_contingent, bool):
            raise TypeError("is_contingent must be a bool")
        if cat is ContractualObligationCategory.CONTINGENT_OBLIGATION and not self.is_contingent:
            object.__setattr__(self, "is_contingent", True)
        if not isinstance(self.required, bool):
            raise TypeError("required must be a bool")
        object.__setattr__(self, "direction", _opt_text(self.direction, "direction"))
        cur = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", cur.upper() if cur is not None else None)
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        if self.commodity_id is not None:
            object.__setattr__(self, "commodity_id", CommodityId(self.commodity_id))
        object.__setattr__(self, "location_id", _opt_text(self.location_id, "location_id"))
        if self.delivery_mechanism is not None and not isinstance(self.delivery_mechanism, PhysicalDeliveryMechanism):
            raw_mech = _text(str(self.delivery_mechanism), "delivery_mechanism").lower()
            try:
                object.__setattr__(self, "delivery_mechanism", PhysicalDeliveryMechanism(raw_mech))
            except ValueError:
                object.__setattr__(self, "delivery_mechanism", raw_mech)
        object.__setattr__(self, "trigger_event", _opt_text(self.trigger_event, "trigger_event"))
        object.__setattr__(self, "condition_expression", _opt_text(self.condition_expression, "condition_expression"))
        object.__setattr__(
            self,
            "settlement_convention_id",
            _opt_text(self.settlement_convention_id, "settlement_convention_id"),
        )
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(
            self,
            "underlying_instrument_id",
            _opt_text(self.underlying_instrument_id, "underlying_instrument_id"),
        )
        object.__setattr__(self, "leg_id", _opt_text(self.leg_id, "leg_id"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        if self.core_spec is not None and not isinstance(self.core_spec, (RequiredObligationSpec, DocumentaryRequirement)):
            raise TypeError("core_spec must be a Core RequiredObligationSpec, DocumentaryRequirement, or None")
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_core_spec(self) -> RequiredObligationSpec | DocumentaryRequirement:
        """Convert to Core Settlement's canonical :class:`RequiredObligationSpec` or :class:`DocumentaryRequirement`."""
        if self.core_spec is not None:
            return self.core_spec
        if self.category is ContractualObligationCategory.DOCUMENTARY_PERFORMANCE:
            doc_type = str(self.parameters.get("document_type") or self.role)
            return DocumentaryRequirement(
                document_type=doc_type,
                mandatory=self.required,
                issuer_role=self.parameters.get("issuer_role"),
                description=self.description or f"Commercial document: {doc_type}",
            )
        kind = _CATEGORY_TO_CORE_KIND.get(self.category, FinalObligationKind.CASH_PAYMENT)
        if self.role == "invoice_payment":
            kind = FinalObligationKind.INVOICE_PAYMENT
        elif self.role == "final_variation":
            kind = FinalObligationKind.FINAL_VARIATION
        return RequiredObligationSpec(
            kind=kind,
            role=self.role,
            required=self.required,
            conditional=self.is_contingent,
            choice_group=self.parameters.get("choice_group"),
            description=self.description,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "requirement_id": self.requirement_id,
            "category": self.category.value,
            "obligation_type": self.obligation_type.value if self.obligation_type is not None else None,
            "role": self.role,
            "is_contingent": self.is_contingent,
            "required": self.required,
            "direction": self.direction,
            "currency": self.currency,
            "unit": self.unit,
            "commodity_id": str(self.commodity_id) if self.commodity_id is not None else None,
            "location_id": self.location_id,
            "delivery_mechanism": (
                self.delivery_mechanism.value
                if isinstance(self.delivery_mechanism, PhysicalDeliveryMechanism)
                else self.delivery_mechanism
            ),
            "trigger_event": self.trigger_event,
            "condition_expression": self.condition_expression,
            "settlement_convention_id": self.settlement_convention_id,
            "calendar_id": self.calendar_id,
            "underlying_instrument_id": self.underlying_instrument_id,
            "leg_id": self.leg_id,
            "description": self.description,
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            requirement_id=str(data["requirement_id"]),
            category=ContractualObligationCategory(str(data["category"])),
            obligation_type=ObligationType(str(data["obligation_type"])) if data.get("obligation_type") else None,
            role=str(data.get("role") or "contractual_obligation"),
            is_contingent=bool(data.get("is_contingent", False)),
            required=bool(data.get("required", True)),
            direction=data.get("direction"),
            currency=data.get("currency"),
            unit=data.get("unit"),
            commodity_id=CommodityId(str(data["commodity_id"])) if data.get("commodity_id") else None,
            location_id=data.get("location_id"),
            delivery_mechanism=data.get("delivery_mechanism"),
            trigger_event=data.get("trigger_event"),
            condition_expression=data.get("condition_expression"),
            settlement_convention_id=data.get("settlement_convention_id"),
            calendar_id=data.get("calendar_id"),
            underlying_instrument_id=data.get("underlying_instrument_id"),
            leg_id=data.get("leg_id"),
            description=str(data.get("description") or ""),
            parameters=_decode_value(data.get("parameters") or {}),
        )


# ---------------------------------------------------------------------------
# Internal derivation helpers
# ---------------------------------------------------------------------------


def _dedupe_requirements(items: Iterable[ObligationRequirement]) -> tuple[ObligationRequirement, ...]:
    seen: set[str] = set()
    ordered: list[ObligationRequirement] = []
    for req in items:
        if req.requirement_id not in seen:
            seen.add(req.requirement_id)
            ordered.append(req)
    return tuple(ordered)


def _derive_from_explicit_params(
    params: Mapping[str, Any],
    *,
    prefix: str,
    currency: str | None,
    unit: str | None,
    commodity_id: CommodityId | None,
    location_id: str | None,
) -> list[ObligationRequirement]:
    out: list[ObligationRequirement] = []
    raw_docs = params.get("documentary_requirements")
    if isinstance(raw_docs, (list, tuple)):
        for idx, doc in enumerate(raw_docs):
            if isinstance(doc, DocumentaryRequirement):
                out.append(
                    ObligationRequirement(
                        requirement_id=f"{prefix}:DOC:{idx}:{doc.document_type}",
                        category=ContractualObligationCategory.DOCUMENTARY_PERFORMANCE,
                        role=doc.document_type,
                        required=doc.mandatory,
                        trigger_event="delivery_start",
                        description=doc.description or f"Required document: {doc.document_type}",
                        core_spec=doc,
                        parameters={"document_type": doc.document_type},
                    )
                )
            elif isinstance(doc, str) and doc.strip():
                out.append(
                    ObligationRequirement(
                        requirement_id=f"{prefix}:DOC:{idx}:{doc.strip()}",
                        category=ContractualObligationCategory.DOCUMENTARY_PERFORMANCE,
                        role=doc.strip(),
                        required=True,
                        trigger_event="delivery_start",
                        description=f"Required commercial document: {doc.strip()}",
                        parameters={"document_type": doc.strip()},
                    )
                )
            elif isinstance(doc, Mapping) and doc.get("document_type"):
                dt = str(doc["document_type"]).strip()
                out.append(
                    ObligationRequirement(
                        requirement_id=f"{prefix}:DOC:{idx}:{dt}",
                        category=ContractualObligationCategory.DOCUMENTARY_PERFORMANCE,
                        role=dt,
                        required=bool(doc.get("required", True)),
                        trigger_event="delivery_start",
                        description=str(doc.get("description") or f"Required commercial document: {dt}"),
                        parameters={"document_type": dt},
                    )
                )

    raw_obs = params.get("obligations") or params.get("obligation_requirements")
    if isinstance(raw_obs, (list, tuple)):
        for idx, item in enumerate(raw_obs):
            if isinstance(item, ObligationRequirement):
                out.append(item)
            elif isinstance(item, RequiredObligationSpec):
                cat_map = {
                    FinalObligationKind.CASH_PAYMENT: ContractualObligationCategory.MONETARY_PAYMENT,
                    FinalObligationKind.FINAL_VARIATION: ContractualObligationCategory.MONETARY_PAYMENT,
                    FinalObligationKind.INVOICE_PAYMENT: ContractualObligationCategory.MONETARY_PAYMENT,
                    FinalObligationKind.PHYSICAL_DELIVERY: ContractualObligationCategory.PHYSICAL_DELIVERY,
                    FinalObligationKind.FUTURES_POSITION_CREATION: ContractualObligationCategory.POSITION_CREATION,
                    FinalObligationKind.REDEMPTION_PAYMENT: ContractualObligationCategory.FINANCING_REPAYMENT,
                }
                out.append(
                    ObligationRequirement(
                        requirement_id=f"{prefix}:CORE:{idx}:{item.role}",
                        category=cat_map.get(item.kind, ContractualObligationCategory.MONETARY_PAYMENT),
                        role=item.role,
                        is_contingent=item.conditional,
                        required=item.required,
                        currency=currency,
                        unit=unit,
                        commodity_id=commodity_id,
                        location_id=location_id,
                        description=item.description,
                        core_spec=item,
                    )
                )
            elif isinstance(item, Mapping) and item.get("requirement_id") and item.get("category"):
                out.append(ObligationRequirement.from_dict(item))
    return out


def _derive_from_leg(leg: InstrumentLeg, *, default_currency: str | None) -> list[ObligationRequirement]:
    out: list[ObligationRequirement] = []
    cur = leg.currency or default_currency
    unit = leg.quantity.unit if leg.quantity is not None else None
    comm = leg.underlying_reference.commodity_id if leg.underlying_reference is not None else None
    role = leg.role
    lt = leg.leg_type or role
    conv_id = str(leg.settlement_reference.convention_id) if leg.settlement_reference is not None else None
    sm = leg.settlement_definition.settlement_method if leg.settlement_definition is not None else None
    dm = leg.settlement_definition.delivery_mechanism if leg.settlement_definition is not None else None

    if role == "premium" or lt == "premium":
        out.append(
            ObligationRequirement(
                requirement_id=f"LEG:{leg.leg_id}:PREMIUM",
                category=ContractualObligationCategory.PREMIUM,
                role="option_premium",
                is_contingent=False,
                currency=cur,
                direction=leg.direction,
                trigger_event="trade_date",
                settlement_convention_id=conv_id,
                leg_id=str(leg.leg_id),
                description=f"Option premium obligation for leg {leg.leg_id}",
            )
        )
    elif role == "physical" or lt == "physical" or sm == "physical":
        out.append(
            ObligationRequirement(
                requirement_id=f"LEG:{leg.leg_id}:PHYSICAL",
                category=ContractualObligationCategory.PHYSICAL_DELIVERY,
                role="physical_delivery",
                is_contingent=False,
                unit=unit,
                commodity_id=comm,
                delivery_mechanism=dm,
                direction=leg.direction,
                trigger_event="delivery_start",
                settlement_convention_id=conv_id,
                leg_id=str(leg.leg_id),
                description=f"Physical delivery obligation for leg {leg.leg_id}",
            )
        )
    elif role == "financing" or lt == "financing":
        out.append(
            ObligationRequirement(
                requirement_id=f"LEG:{leg.leg_id}:FINANCING",
                category=ContractualObligationCategory.FINANCING_REPAYMENT,
                role="financing_repayment",
                is_contingent=False,
                currency=cur,
                direction=leg.direction,
                trigger_event="maturity",
                settlement_convention_id=conv_id,
                leg_id=str(leg.leg_id),
                description=f"Financing repayment obligation for leg {leg.leg_id}",
            )
        )
    elif role == "contingent" or lt in {"contingent", "option"}:
        out.append(
            ObligationRequirement(
                requirement_id=f"LEG:{leg.leg_id}:CONTINGENT",
                category=ContractualObligationCategory.CONTINGENT_OBLIGATION,
                role="contingent_payoff",
                is_contingent=True,
                currency=cur,
                unit=unit,
                commodity_id=comm,
                direction=leg.direction,
                trigger_event="exercise",
                settlement_convention_id=conv_id,
                leg_id=str(leg.leg_id),
                description=f"Contingent payoff obligation for leg {leg.leg_id}",
            )
        )
    elif lt == "entitlement":
        out.append(
            ObligationRequirement(
                requirement_id=f"LEG:{leg.leg_id}:ENTITLEMENT",
                category=ContractualObligationCategory.ENTITLEMENT_TRANSFER,
                role="entitlement_transfer",
                is_contingent=False,
                unit=unit,
                commodity_id=comm,
                direction=leg.direction,
                trigger_event="settlement_due",
                settlement_convention_id=conv_id,
                leg_id=str(leg.leg_id),
                description=f"Entitlement transfer obligation for leg {leg.leg_id}",
            )
        )
    elif lt == "capacity":
        out.append(
            ObligationRequirement(
                requirement_id=f"LEG:{leg.leg_id}:CAPACITY",
                category=ContractualObligationCategory.CAPACITY_PROVISION,
                role="capacity_provision",
                is_contingent=False,
                unit=unit,
                commodity_id=comm,
                direction=leg.direction,
                trigger_event="delivery_start",
                settlement_convention_id=conv_id,
                leg_id=str(leg.leg_id),
                description=f"Capacity provision obligation for leg {leg.leg_id}",
            )
        )
    else:
        out.append(
            ObligationRequirement(
                requirement_id=f"LEG:{leg.leg_id}:CASH",
                category=ContractualObligationCategory.MONETARY_PAYMENT,
                role=f"{role}_payment",
                is_contingent=False,
                currency=cur,
                direction=leg.direction,
                trigger_event="final_settlement",
                settlement_convention_id=conv_id,
                leg_id=str(leg.leg_id),
                description=f"Monetary settlement obligation for leg {leg.leg_id}",
            )
        )
    return out


# ---------------------------------------------------------------------------
# Section 20.2 — All 6 Required Public Functions
# ---------------------------------------------------------------------------


def get_obligation_requirements(
    target: BaseInstrument | InstrumentContract | InstrumentLeg,
) -> tuple[ObligationRequirement, ...]:
    """Identify all possible contractual obligation requirements for an instrument, contract, or leg.

    Returns declarative :class:`ObligationRequirement` records connected to Core
    Settlement and Lifecycle without computing settlement amounts or assuming
    any obligation has arisen.
    """
    if isinstance(target, InstrumentLeg):
        return _dedupe_requirements(_derive_from_leg(target, default_currency=target.currency))

    if isinstance(target, InstrumentContract):
        if target.instrument is not None:
            base_reqs = list(get_obligation_requirements(target.instrument))
        else:
            base_reqs = []
        params = getattr(target.terms, "parameters", {}) or {}
        extra_reqs = _derive_from_explicit_params(
            params,
            prefix=f"CONTRACT:{target.contract_id}",
            currency=target.terms.currency,
            unit=getattr(target.terms.quantity, "unit", None) if target.terms.quantity is not None else None,
            commodity_id=None,
            location_id=params.get("delivery_location") or params.get("location_reference"),
        )
        return _dedupe_requirements([*base_reqs, *extra_reqs])

    if not isinstance(target, BaseInstrument):
        raise TypeError(f"Unsupported target for get_obligation_requirements: {type(target).__name__}")

    prefix = str(target.instrument_id)
    terms = target.terms
    params = getattr(terms, "parameters", {}) or {}
    currency = terms.currency
    unit = getattr(terms.quantity, "unit", None) if terms.quantity is not None else None
    primary_und = target.underlying_references[0] if target.underlying_references else None
    commodity_id = primary_und.commodity_id if primary_und is not None else None
    und_inst_id = str(primary_und.instrument_id) if (primary_und is not None and primary_und.instrument_id is not None) else None
    location_id = (
        params.get("delivery_location")
        or params.get("location_reference")
        or (primary_und.metadata.get("location_id") if primary_und is not None else None)
    )
    conv_refs = target.get_convention_references()
    conv_id = str(conv_refs[0].convention_id) if conv_refs else None
    cal_refs = target.get_calendar_references()
    cal_id = cal_refs[0].calendar_id if cal_refs else None
    sd = terms.settlement_definition
    settlement_method = sd.settlement_method if sd is not None else None
    delivery_mech = sd.delivery_mechanism if sd is not None else None
    caps = target.capabilities
    itype = target.instrument_type

    reqs: list[ObligationRequirement] = []

    # 1. Nested CompositeInstrument delegates to its components + any top-level explicit requirements
    if isinstance(target, CompositeInstrument):
        for comp in target.components:
            reqs.extend(get_obligation_requirements(comp))
        reqs.extend(
            _derive_from_explicit_params(
                params,
                prefix=prefix,
                currency=currency,
                unit=unit,
                commodity_id=commodity_id,
                location_id=str(location_id) if location_id else None,
            )
        )
        return _dedupe_requirements(reqs)

    # 2. Multi-leg instruments derive per-leg obligations
    legs = getattr(target, "legs", ())
    if legs:
        for leg in legs:
            reqs.extend(_derive_from_leg(leg, default_currency=currency))

    # 3. Instrument-type & settlement-method contractual requirements (covering all 10 Section 20.1 categories)
    is_option = itype is InstrumentType.OPTION or InstrumentCapability.EXERCISABLE in caps
    is_contingent_struct = (
        itype in {InstrumentType.STRUCTURED, InstrumentType.INSURANCE}
        or InstrumentCapability.CONTINGENT in caps
        or InstrumentCapability.NON_LINEAR in caps
    )

    if is_option:
        # Unconditional option premium obligation
        if InstrumentCapability.HAS_PREMIUM in caps or terms.currency is not None:
            reqs.append(
                ObligationRequirement(
                    requirement_id=f"{prefix}:PREMIUM",
                    category=ContractualObligationCategory.PREMIUM,
                    role="option_premium",
                    is_contingent=False,
                    currency=currency,
                    trigger_event="trade_date",
                    settlement_convention_id=conv_id,
                    calendar_id=cal_id,
                    description="Option premium payment obligation",
                )
            )
        # Contingent exercise outcome obligation
        exercise_outcome = str(params.get("exercise_outcome") or settlement_method or "cash").strip().lower()
        if exercise_outcome in {"futures", "position_creation", "futures_position"}:
            reqs.append(
                ObligationRequirement(
                    requirement_id=f"{prefix}:POSITION_CREATION",
                    category=ContractualObligationCategory.POSITION_CREATION,
                    role="futures_position_creation",
                    is_contingent=True,
                    currency=currency,
                    unit=unit,
                    commodity_id=commodity_id,
                    underlying_instrument_id=und_inst_id,
                    trigger_event="exercise",
                    condition_expression="option_exercised",
                    settlement_convention_id=conv_id,
                    calendar_id=cal_id,
                    description="Contingent underlying futures position creation upon exercise",
                )
            )
        elif exercise_outcome == "physical":
            reqs.append(
                ObligationRequirement(
                    requirement_id=f"{prefix}:CONTINGENT_PHYSICAL",
                    category=ContractualObligationCategory.PHYSICAL_DELIVERY,
                    role="exercise_physical_delivery",
                    is_contingent=True,
                    unit=unit,
                    commodity_id=commodity_id,
                    location_id=str(location_id) if location_id else None,
                    delivery_mechanism=delivery_mech,
                    trigger_event="exercise",
                    condition_expression="option_exercised",
                    settlement_convention_id=conv_id,
                    calendar_id=cal_id,
                    description="Contingent physical delivery upon option exercise",
                )
            )
            reqs.append(
                ObligationRequirement(
                    requirement_id=f"{prefix}:CONTINGENT_INVOICE",
                    category=ContractualObligationCategory.MONETARY_PAYMENT,
                    role="invoice_payment",
                    is_contingent=True,
                    currency=currency,
                    trigger_event="exercise",
                    condition_expression="option_exercised",
                    settlement_convention_id=conv_id,
                    calendar_id=cal_id,
                    description="Contingent strike invoice payment upon physical option exercise",
                )
            )
        else:
            reqs.append(
                ObligationRequirement(
                    requirement_id=f"{prefix}:CONTINGENT_PAYOFF",
                    category=ContractualObligationCategory.CONTINGENT_OBLIGATION,
                    role="option_cash_payoff",
                    is_contingent=True,
                    currency=currency,
                    trigger_event="exercise",
                    condition_expression="option_in_the_money_or_exercised",
                    settlement_convention_id=conv_id,
                    calendar_id=cal_id,
                    description="Contingent cash payoff upon option exercise",
                )
            )
    elif itype is InstrumentType.ENTITLEMENT or InstrumentCapability.ENTITLEMENT in caps:
        reqs.append(
            ObligationRequirement(
                requirement_id=f"{prefix}:ENTITLEMENT_TRANSFER",
                category=ContractualObligationCategory.ENTITLEMENT_TRANSFER,
                role="entitlement_transfer",
                is_contingent=False,
                unit=unit,
                commodity_id=commodity_id,
                location_id=str(location_id) if location_id else None,
                delivery_mechanism=delivery_mech or PhysicalDeliveryMechanism.BOOK_TRANSFER,
                trigger_event="settlement_due",
                settlement_convention_id=conv_id,
                calendar_id=cal_id,
                description="Transfer of commodity allowance, certificate, or registry entitlement",
            )
        )
        if currency is not None:
            reqs.append(
                ObligationRequirement(
                    requirement_id=f"{prefix}:ENTITLEMENT_PAYMENT",
                    category=ContractualObligationCategory.MONETARY_PAYMENT,
                    role="invoice_payment",
                    is_contingent=False,
                    currency=currency,
                    trigger_event="payment_due",
                    settlement_convention_id=conv_id,
                    calendar_id=cal_id,
                    description="Monetary payment against entitlement transfer",
                )
            )
    elif itype in {InstrumentType.CAPACITY, InstrumentType.TRANSPORTATION}:
        reqs.append(
            ObligationRequirement(
                requirement_id=f"{prefix}:CAPACITY_PROVISION",
                category=ContractualObligationCategory.CAPACITY_PROVISION,
                role="capacity_provision",
                is_contingent=False,
                unit=unit,
                commodity_id=commodity_id,
                location_id=str(location_id) if location_id else None,
                trigger_event="delivery_start",
                settlement_convention_id=conv_id,
                calendar_id=cal_id,
                description="Provision of contractual pipeline, grid, or transportation capacity",
            )
        )
        if currency is not None:
            reqs.append(
                ObligationRequirement(
                    requirement_id=f"{prefix}:CAPACITY_FEE",
                    category=ContractualObligationCategory.MONETARY_PAYMENT,
                    role="capacity_charge",
                    is_contingent=False,
                    currency=currency,
                    trigger_event="payment_due",
                    settlement_convention_id=conv_id,
                    calendar_id=cal_id,
                    description="Monetary capacity reservation or usage payment",
                )
            )
    elif itype is InstrumentType.STORAGE:
        reqs.append(
            ObligationRequirement(
                requirement_id=f"{prefix}:STORAGE_SERVICE",
                category=ContractualObligationCategory.STORAGE_SERVICE,
                role="storage_service",
                is_contingent=False,
                unit=unit,
                commodity_id=commodity_id,
                location_id=str(location_id) if location_id else None,
                trigger_event="delivery_start",
                settlement_convention_id=conv_id,
                calendar_id=cal_id,
                description="Provision of reserved storage space and injection/withdrawal availability",
            )
        )
        if currency is not None:
            reqs.append(
                ObligationRequirement(
                    requirement_id=f"{prefix}:STORAGE_FEE",
                    category=ContractualObligationCategory.MONETARY_PAYMENT,
                    role="storage_fee",
                    is_contingent=False,
                    currency=currency,
                    trigger_event="payment_due",
                    settlement_convention_id=conv_id,
                    calendar_id=cal_id,
                    description="Monetary storage service fee payment",
                )
            )
    elif itype is InstrumentType.FINANCING:
        reqs.append(
            ObligationRequirement(
                requirement_id=f"{prefix}:FINANCING_REPAYMENT",
                category=ContractualObligationCategory.FINANCING_REPAYMENT,
                role="financing_repayment",
                is_contingent=False,
                currency=currency,
                trigger_event="maturity",
                settlement_convention_id=conv_id,
                calendar_id=cal_id,
                description="Commodity-backed financing principal and interest repayment",
            )
        )
    elif is_contingent_struct and not legs:
        reqs.append(
            ObligationRequirement(
                requirement_id=f"{prefix}:CONTINGENT_PAYOFF",
                category=ContractualObligationCategory.CONTINGENT_OBLIGATION,
                role="contingent_payoff",
                is_contingent=True,
                currency=currency,
                unit=unit,
                commodity_id=commodity_id,
                trigger_event=str(params.get("trigger_event") or "observation_trigger"),
                condition_expression=str(params.get("condition_expression") or "contractual_trigger_satisfied"),
                settlement_convention_id=conv_id,
                calendar_id=cal_id,
                description="Conditional structured contractual payoff obligation",
            )
        )
    elif not legs:
        # Standard linear instruments (physical, forward, future, spot, swap, spread, basket, etc.)
        is_phys = (
            itype is InstrumentType.PHYSICAL
            or settlement_method in {"physical", "hybrid", "optional"}
            or InstrumentCapability.PHYSICALLY_SETTLEABLE in caps
        )
        is_cash = (
            settlement_method in {None, "cash", "hybrid", "optional"}
            or InstrumentCapability.CASH_SETTLEABLE in caps
            or itype in {InstrumentType.SWAP, InstrumentType.INDEX_LINKED}
        )
        is_optional_choice = settlement_method == "optional"

        if is_phys:
            reqs.append(
                ObligationRequirement(
                    requirement_id=f"{prefix}:PHYSICAL_DELIVERY",
                    category=ContractualObligationCategory.PHYSICAL_DELIVERY,
                    role="physical_delivery",
                    is_contingent=is_optional_choice,
                    unit=unit,
                    commodity_id=commodity_id,
                    location_id=str(location_id) if location_id else None,
                    delivery_mechanism=delivery_mech,
                    trigger_event="delivery_start",
                    condition_expression="physical_settlement_elected" if is_optional_choice else None,
                    settlement_convention_id=conv_id,
                    calendar_id=cal_id,
                    description="Physical commodity delivery obligation",
                )
            )
            if currency is not None:
                reqs.append(
                    ObligationRequirement(
                        requirement_id=f"{prefix}:INVOICE_PAYMENT",
                        category=ContractualObligationCategory.MONETARY_PAYMENT,
                        role="invoice_payment",
                        is_contingent=is_optional_choice,
                        currency=currency,
                        trigger_event="payment_due",
                        condition_expression="physical_settlement_elected" if is_optional_choice else None,
                        settlement_convention_id=conv_id,
                        calendar_id=cal_id,
                        description="Commercial invoice monetary payment against physical delivery",
                    )
                )
        if is_cash and not (is_phys and settlement_method == "physical"):
            reqs.append(
                ObligationRequirement(
                    requirement_id=f"{prefix}:MONETARY_SETTLEMENT",
                    category=ContractualObligationCategory.MONETARY_PAYMENT,
                    role="final_variation" if itype is InstrumentType.FUTURE else "settlement_payment",
                    is_contingent=is_optional_choice,
                    currency=currency,
                    trigger_event="final_settlement",
                    condition_expression="cash_settlement_elected" if is_optional_choice else None,
                    settlement_convention_id=conv_id,
                    calendar_id=cal_id,
                    description="Contractual monetary settlement obligation",
                )
            )

    # 4. Explicit documentary requirements and custom obligation specs declared in terms.parameters
    reqs.extend(
        _derive_from_explicit_params(
            params,
            prefix=prefix,
            currency=currency,
            unit=unit,
            commodity_id=commodity_id,
            location_id=str(location_id) if location_id else None,
        )
    )

    # 5. Additional required cashflow references declared on BaseInstrument
    cf_fn = getattr(target, "get_cashflow_requirements", None)
    if callable(cf_fn):
        for cf in cf_fn():
            reqs.append(
                ObligationRequirement(
                    requirement_id=f"{prefix}:CF:{cf.cashflow_id}",
                    category=(
                        ContractualObligationCategory.CONTINGENT_OBLIGATION
                        if cf.is_contingent
                        else ContractualObligationCategory.MONETARY_PAYMENT
                    ),
                    role=cf.cashflow_id,
                    is_contingent=cf.is_contingent,
                    currency=cf.currency,
                    direction=cf.direction,
                    settlement_convention_id=cf.payment_convention_id,
                    calendar_id=cf.calendar_id,
                    description=cf.description or f"Contractual cashflow {cf.cashflow_id}",
                )
            )

    return _dedupe_requirements(reqs)


def get_cash_obligation_requirements(
    target: BaseInstrument | InstrumentContract | InstrumentLeg,
    *,
    include_contingent: bool = True,
) -> tuple[ObligationRequirement, ...]:
    """Return monetary/cash contractual obligation requirements (Section 20.2)."""
    reqs = get_obligation_requirements(target)
    out = [
        r
        for r in reqs
        if (
            r.category in _CASH_CATEGORIES
            or (r.category is ContractualObligationCategory.CONTINGENT_OBLIGATION and r.obligation_type is ObligationType.CASH)
        )
        and (include_contingent or not r.is_contingent)
    ]
    return tuple(out)


def get_physical_obligation_requirements(
    target: BaseInstrument | InstrumentContract | InstrumentLeg,
    *,
    include_contingent: bool = True,
    include_entitlements_and_services: bool = True,
) -> tuple[ObligationRequirement, ...]:
    """Return physical delivery, entitlement, service, and documentary obligation requirements (Section 20.2)."""
    reqs = get_obligation_requirements(target)
    allowed = (
        _PHYSICAL_CATEGORIES
        if include_entitlements_and_services
        else frozenset({ContractualObligationCategory.PHYSICAL_DELIVERY})
    )
    out = [
        r
        for r in reqs
        if (r.category in allowed or r.obligation_type is ObligationType.PHYSICAL)
        and (include_contingent or not r.is_contingent)
    ]
    return tuple(out)


def get_contingent_obligations(
    target: BaseInstrument | InstrumentContract | InstrumentLeg,
) -> tuple[ObligationRequirement, ...]:
    """Return all contingent/conditional contractual obligation requirements (Section 20.2)."""
    return tuple(
        r
        for r in get_obligation_requirements(target)
        if r.is_contingent or r.category is ContractualObligationCategory.CONTINGENT_OBLIGATION
    )


def get_obligation_dependencies(
    target: BaseInstrument | InstrumentContract | InstrumentLeg | Iterable[ObligationRequirement],
) -> tuple[InstrumentDependency, ...]:
    """Return upstream :class:`InstrumentDependency` declarations implied by obligation requirements."""
    reqs = (
        get_obligation_requirements(target)
        if isinstance(target, (BaseInstrument, InstrumentContract, InstrumentLeg))
        else tuple(target)
    )
    deps: list[InstrumentDependency] = []
    seen: set[tuple[str, str]] = set()

    def _add(dep: InstrumentDependency) -> None:
        key = (dep.dependency_type, dep.target_id)
        if key not in seen:
            seen.add(key)
            deps.append(dep)

    for req in reqs:
        if req.settlement_convention_id:
            _add(
                InstrumentDependency(
                    dependency_id=f"CONV:{req.settlement_convention_id}",
                    dependency_type=DependencyType.CONVENTION.value,
                    target_id=req.settlement_convention_id,
                    required=req.required,
                    description=f"Settlement convention for obligation {req.requirement_id}",
                )
            )
        if req.calendar_id:
            _add(
                InstrumentDependency(
                    dependency_id=f"CAL:{req.calendar_id}",
                    dependency_type=DependencyType.CALENDAR.value,
                    target_id=req.calendar_id,
                    required=req.required,
                    description=f"Calendar for obligation {req.requirement_id}",
                )
            )
        if req.location_id:
            _add(
                InstrumentDependency(
                    dependency_id=f"LOC:{req.location_id}",
                    dependency_type=DependencyType.LOCATION.value,
                    target_id=req.location_id,
                    required=req.required,
                    description=f"Delivery/service location for obligation {req.requirement_id}",
                )
            )
        if req.underlying_instrument_id:
            _add(
                InstrumentDependency(
                    dependency_id=f"INST:{req.underlying_instrument_id}",
                    dependency_type=DependencyType.INSTRUMENT.value,
                    target_id=req.underlying_instrument_id,
                    required=req.required,
                    description=f"Underlying instrument for position creation {req.requirement_id}",
                )
            )
    return tuple(deps)


def validate_obligation_requirements(
    target: BaseInstrument | InstrumentContract | InstrumentLeg,
    *,
    requirements: Iterable[ObligationRequirement] | None = None,
) -> InstrumentValidationResult:
    """Validate structural completeness and contractual consistency of obligation requirements."""
    reqs = tuple(requirements) if requirements is not None else get_obligation_requirements(target)
    issues: list[InstrumentValidationIssue] = []

    if not reqs:
        issues.append(
            InstrumentValidationIssue(
                code="NO_OBLIGATION_REQUIREMENTS",
                message="Target defines no contractual obligation requirements",
                severity=ValidationSeverity.WARNING,
                field_path="obligations",
            )
        )

    inst = target.instrument if isinstance(target, InstrumentContract) else (target if isinstance(target, BaseInstrument) else None)
    sd = (
        target.terms.settlement_definition
        if isinstance(target, InstrumentContract)
        else (inst.terms.settlement_definition if inst is not None else getattr(target, "settlement_definition", None))
    )
    settlement_method = sd.settlement_method if sd is not None else None

    seen_ids: set[str] = set()
    for req in reqs:
        if req.requirement_id in seen_ids:
            issues.append(
                InstrumentValidationIssue(
                    code="DUPLICATE_OBLIGATION_REQUIREMENT_ID",
                    message=f"Duplicate obligation requirement_id {req.requirement_id!r}",
                    severity=ValidationSeverity.ERROR,
                    field_path=f"obligations.{req.requirement_id}",
                )
            )
        seen_ids.add(req.requirement_id)

        # 1. Monetary obligations require currency
        if req.category in _CASH_CATEGORIES and req.currency is None:
            issues.append(
                InstrumentValidationIssue(
                    code="CASH_OBLIGATION_MISSING_CURRENCY",
                    message=f"Cash obligation {req.requirement_id!r} ({req.category.value}) requires a currency",
                    severity=ValidationSeverity.ERROR,
                    field_path=f"obligations.{req.requirement_id}.currency",
                )
            )

        # 2. Physical delivery obligations require unit and cannot contradict pure cash settlement
        if req.category is ContractualObligationCategory.PHYSICAL_DELIVERY:
            if req.unit is None:
                issues.append(
                    InstrumentValidationIssue(
                        code="PHYSICAL_OBLIGATION_MISSING_UNIT",
                        message=f"Physical delivery obligation {req.requirement_id!r} requires a quantity unit",
                        severity=ValidationSeverity.ERROR,
                        field_path=f"obligations.{req.requirement_id}.unit",
                    )
                )
            if settlement_method == "cash":
                issues.append(
                    InstrumentValidationIssue(
                        code="PHYSICAL_OBLIGATION_ON_CASH_INSTRUMENT",
                        message=f"Physical delivery obligation {req.requirement_id!r} conflicts with pure cash settlement",
                        severity=ValidationSeverity.ERROR,
                        field_path=f"obligations.{req.requirement_id}",
                    )
                )

        # 3. Position-creation obligation requires target underlying instrument reference
        if req.category is ContractualObligationCategory.POSITION_CREATION and not req.underlying_instrument_id:
            issues.append(
                InstrumentValidationIssue(
                    code="POSITION_CREATION_MISSING_UNDERLYING_INSTRUMENT",
                    message=f"Position-creation obligation {req.requirement_id!r} requires underlying_instrument_id",
                    severity=ValidationSeverity.ERROR,
                    field_path=f"obligations.{req.requirement_id}.underlying_instrument_id",
                )
            )

        # 4. Contingent obligations should specify a trigger event or condition
        if req.is_contingent and not (req.trigger_event or req.condition_expression):
            issues.append(
                InstrumentValidationIssue(
                    code="CONTINGENT_OBLIGATION_MISSING_TRIGGER",
                    message=f"Contingent obligation {req.requirement_id!r} should declare trigger_event or condition_expression",
                    severity=ValidationSeverity.WARNING,
                    field_path=f"obligations.{req.requirement_id}.trigger_event",
                )
            )

        # 5. Consistency with attached Core RequiredObligationSpec
        if isinstance(req.core_spec, RequiredObligationSpec) and req.core_spec.conditional != req.is_contingent:
            issues.append(
                InstrumentValidationIssue(
                    code="CORE_SPEC_CONTINGENCY_MISMATCH",
                    message=(
                        f"Obligation {req.requirement_id!r} is_contingent={req.is_contingent} "
                        f"mismatches Core RequiredObligationSpec.conditional={req.core_spec.conditional}"
                    ),
                    severity=ValidationSeverity.ERROR,
                    field_path=f"obligations.{req.requirement_id}.core_spec",
                )
            )

    return InstrumentValidationResult(
        is_valid=not any(i.severity is ValidationSeverity.ERROR for i in issues),
        issues=tuple(issues),
    )

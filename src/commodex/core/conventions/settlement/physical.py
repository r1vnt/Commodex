"""Physical settlement mechanisms, transfer rules, and discharge conventions.

Physical settlement in commodities spans physical movement (pipelines, grids,
vessels, trucks, rail, terminals) as well as transfers of title or entitlement
without moving material (warehouse warrants, vault/account allocations,
warehouse receipts, shipping certificates, book transfers, registry transfers,
and bilateral title transfers). This module models those contractual
conventions without building a warehouse management, logistics, or payment
execution system.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, time
from decimal import Decimal
from enum import StrEnum
from typing import cast

from ...calendar.provenance import freeze_audit_value
from ...calendar.types import DeliveryPeriod
from ..types import (
    ConventionId,
    ConventionMetadata,
    ConventionVersion,
    EffectivePeriod,
)
from .enums import SettlementEvent, SettlementMethod
from .types import (
    CashObligation,
    PhysicalObligation,
    SettlementAdjustment,
    SettlementContext,
    SettlementConvention,
    SettlementCurrencyRule,
    SettlementInstruction,
    SettlementObligation,
    SettlementPeriod,
    SettlementQuantityRule,
    SettlementReference,
    SettlementResult,
)

__all__ = [
    "DeliveryPeriodRule",
    "DocumentaryRequirement",
    "NominationRule",
    "PhysicalDeliveryMechanism",
    "PhysicalDischargeEvidence",
    "PhysicalDischargeMode",
    "PhysicalPaymentRule",
    "PhysicalQualityRule",
    "PhysicalSettlementConvention",
    "TransferRule",
    "evaluate_physical_settlement",
    "validate_documentary_requirements",
]

_PHYSICAL_METHODS = frozenset(
    {
        SettlementMethod.PHYSICAL,
        SettlementMethod.NET_PHYSICAL,
        SettlementMethod.GROSS_PHYSICAL,
        SettlementMethod.HYBRID,
        SettlementMethod.IN_KIND,
    }
)


class PhysicalDischargeMode(StrEnum):
    """Whether physical discharge involves material movement or entitlement/title transfer."""

    PHYSICAL_MOVEMENT = "physical_movement"
    """Delivery via physical flow or transport of material."""

    ENTITLEMENT_OR_TITLE_TRANSFER = "entitlement_or_title_transfer"
    """Discharge via transfer of warrant, receipt, registry entitlement, or title."""

    CUSTOM = "custom"
    """User-defined physical discharge mode."""


class PhysicalDeliveryMechanism(StrEnum):
    """Contractual mechanism by which a physical settlement obligation is discharged."""

    PIPELINE_DELIVERY = "pipeline_delivery"
    """Crude oil and natural gas pipeline delivery."""

    GRID_DELIVERY = "grid_delivery"
    """Electricity grid delivery."""

    WAREHOUSE_WARRANT_TRANSFER = "warehouse_warrant_transfer"
    """Industrial metals warehouse warrant transfer."""

    VAULT_OR_ACCOUNT_TRANSFER = "vault_or_account_transfer"
    """Bullion vault or metal account transfer."""

    WAREHOUSE_RECEIPT = "warehouse_receipt"
    """Agricultural commodities warehouse receipt transfer."""

    SHIPPING_CERTIFICATE = "shipping_certificate"
    """Applicable agricultural delivery shipping certificate."""

    VESSEL_LOADING = "vessel_loading"
    """Oil, LNG, and bulk commodities vessel loading."""

    VESSEL_DISCHARGE = "vessel_discharge"
    """Imported physical commodities vessel discharge."""

    TRUCK_DELIVERY = "truck_delivery"
    """Fuels, agricultural, and industrial products truck delivery."""

    RAIL_DELIVERY = "rail_delivery"
    """Bulk commodity rail shipment delivery."""

    TERMINAL_TRANSFER = "terminal_transfer"
    """Oil products and chemicals terminal transfer."""

    BOOK_TRANSFER = "book_transfer"
    """Commodity entitlement book transfer."""

    REGISTRY_TRANSFER = "registry_transfer"
    """Carbon allowances and environmental certificates registry transfer."""

    BILATERAL_TITLE_TRANSFER = "bilateral_title_transfer"
    """OTC physical transactions bilateral title transfer."""

    CUSTOM_MECHANISM = "custom_mechanism"
    """User-defined physical delivery or title transfer arrangement."""

    @property
    def discharge_mode(self) -> PhysicalDischargeMode:
        """Classify whether this mechanism transfers title/entitlement or moves material."""
        if self in _ENTITLEMENT_MECHANISMS:
            return PhysicalDischargeMode.ENTITLEMENT_OR_TITLE_TRANSFER
        if self is PhysicalDeliveryMechanism.CUSTOM_MECHANISM:
            return PhysicalDischargeMode.CUSTOM
        return PhysicalDischargeMode.PHYSICAL_MOVEMENT

    @property
    def involves_material_transport(self) -> bool:
        """Return ``True`` only when the mechanism represents physical movement/flow."""
        return self.discharge_mode is PhysicalDischargeMode.PHYSICAL_MOVEMENT


_ENTITLEMENT_MECHANISMS = frozenset(
    {
        PhysicalDeliveryMechanism.WAREHOUSE_WARRANT_TRANSFER,
        PhysicalDeliveryMechanism.VAULT_OR_ACCOUNT_TRANSFER,
        PhysicalDeliveryMechanism.WAREHOUSE_RECEIPT,
        PhysicalDeliveryMechanism.SHIPPING_CERTIFICATE,
        PhysicalDeliveryMechanism.BOOK_TRANSFER,
        PhysicalDeliveryMechanism.REGISTRY_TRANSFER,
        PhysicalDeliveryMechanism.BILATERAL_TITLE_TRANSFER,
    }
)


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


def _exact_time(value: object, name: str) -> time:
    if type(value) is not time:
        raise TypeError(f"{name} must be an exact time")
    if value.tzinfo is not None:
        raise ValueError(f"{name} must be a naive wall-clock time")
    return value


def _exact_bool(value: object, name: str) -> bool:
    if type(value) is not bool:
        raise TypeError(f"{name} must be a bool")
    return value


def _exact_int(value: object, name: str, *, allow_negative: bool = True) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if not allow_negative and value < 0:
        raise ValueError(f"{name} cannot be negative")
    return value


def _decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = True,
    allow_zero: bool = True,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    if not allow_zero and result == 0:
        raise ValueError(f"{name} must be non-zero")
    return result


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class DeliveryPeriodRule:
    """Contractual rule governing the applicable physical delivery window."""

    rule_type: str
    calendar_id: str | None = None
    timezone: str | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "rule_type", _text(self.rule_type, "rule_type"))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(self, "timezone", _opt_text(self.timezone, "timezone"))
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class PhysicalQualityRule:
    """Contractual quality/grade reference governing deliverable material or entitlement."""

    specification_id: str
    basis: str = "contractual"
    allow_off_spec_with_adjustment: bool = False
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "specification_id", _text(self.specification_id, "specification_id")
        )
        object.__setattr__(self, "basis", _text(self.basis, "basis"))
        _exact_bool(self.allow_off_spec_with_adjustment, "allow_off_spec_with_adjustment")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class NominationRule:
    """Contractual nomination and notice requirements for physical delivery."""

    notice_days: int = 0
    nominating_party: str = "seller"
    calendar_id: str | None = None
    cutoff_time: time | None = None
    timezone: str | None = None
    allow_renomination: bool = False
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _exact_int(self.notice_days, "notice_days", allow_negative=False)
        object.__setattr__(
            self, "nominating_party", _text(self.nominating_party, "nominating_party")
        )
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        if self.cutoff_time is not None:
            _exact_time(self.cutoff_time, "cutoff_time")
        object.__setattr__(self, "timezone", _opt_text(self.timezone, "timezone"))
        _exact_bool(self.allow_renomination, "allow_renomination")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class TransferRule:
    """Contractual point and trigger at which title or risk passes between parties."""

    transfer_point: str
    trigger: str = "delivery"
    incoterm: str | None = None
    registry_or_custodian: str | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "transfer_point", _text(self.transfer_point, "transfer_point"))
        object.__setattr__(self, "trigger", _text(self.trigger, "trigger"))
        object.__setattr__(self, "incoterm", _opt_text(self.incoterm, "incoterm"))
        object.__setattr__(
            self,
            "registry_or_custodian",
            _opt_text(self.registry_or_custodian, "registry_or_custodian"),
        )
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class PhysicalPaymentRule:
    """Contractual payment convention associated with physical settlement."""

    payment_timing: str
    currency: str | None = None
    payment_lag_days: int = 0
    calendar_id: str | None = None
    allow_provisional_invoice: bool = False
    delivery_versus_payment: bool = False
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "payment_timing", _text(self.payment_timing, "payment_timing"))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        _exact_int(self.payment_lag_days, "payment_lag_days", allow_negative=False)
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        _exact_bool(self.allow_provisional_invoice, "allow_provisional_invoice")
        _exact_bool(self.delivery_versus_payment, "delivery_versus_payment")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class DocumentaryRequirement:
    """Contractual document or registry confirmation required to evidence discharge."""

    document_type: str
    mandatory: bool = True
    issuer_role: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "document_type", _text(self.document_type, "document_type"))
        _exact_bool(self.mandatory, "mandatory")
        object.__setattr__(self, "issuer_role", _opt_text(self.issuer_role, "issuer_role"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True)
class PhysicalDischargeEvidence:
    """Documentary or entitlement confirmation supplied to evidence physical discharge."""

    provided_documents: Iterable[str] = ()
    entitlement_reference: str | None = None
    transferred_at: date | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if isinstance(self.provided_documents, str):
            raise TypeError("provided_documents must be a collection of document type strings")
        docs = frozenset(_text(doc, "provided_documents") for doc in self.provided_documents)
        object.__setattr__(self, "provided_documents", docs)
        object.__setattr__(
            self,
            "entitlement_reference",
            _opt_text(self.entitlement_reference, "entitlement_reference"),
        )
        if self.transferred_at is not None:
            _exact_date(self.transferred_at, "transferred_at")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class PhysicalSettlementConvention:
    """Declarative physical settlement convention covering delivery, title, risk, and documents."""

    mechanism: PhysicalDeliveryMechanism | str
    delivery_location: str
    delivery_calendar_id: str | None = None
    delivery_period_rule: DeliveryPeriodRule | None = None
    quantity_rule: SettlementQuantityRule | None = None
    quality_rule: PhysicalQualityRule | None = None
    nomination_rule: NominationRule | None = None
    title_transfer_rule: TransferRule | None = None
    risk_transfer_rule: TransferRule | None = None
    payment_rule: PhysicalPaymentRule | None = None
    documentary_requirements: Iterable[DocumentaryRequirement | str] = ()
    convention_id: ConventionId | str | None = None
    version: ConventionVersion | str | None = None
    settlement_method: SettlementMethod | str = SettlementMethod.PHYSICAL
    custom_mechanism_name: str | None = None
    effective_period: EffectivePeriod = EffectivePeriod()
    metadata: ConventionMetadata = ConventionMetadata()
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        mech = PhysicalDeliveryMechanism(self.mechanism)
        object.__setattr__(self, "mechanism", mech)
        object.__setattr__(
            self, "delivery_location", _text(self.delivery_location, "delivery_location")
        )
        object.__setattr__(
            self,
            "delivery_calendar_id",
            _opt_text(self.delivery_calendar_id, "delivery_calendar_id"),
        )
        if self.delivery_period_rule is not None and not isinstance(
            self.delivery_period_rule, DeliveryPeriodRule
        ):
            raise TypeError("delivery_period_rule must be a DeliveryPeriodRule")
        if self.quantity_rule is not None and not isinstance(
            self.quantity_rule, SettlementQuantityRule
        ):
            raise TypeError("quantity_rule must be a SettlementQuantityRule")
        if self.quality_rule is not None and not isinstance(self.quality_rule, PhysicalQualityRule):
            raise TypeError("quality_rule must be a PhysicalQualityRule")
        if self.nomination_rule is not None and not isinstance(
            self.nomination_rule, NominationRule
        ):
            raise TypeError("nomination_rule must be a NominationRule")
        if self.title_transfer_rule is not None and not isinstance(
            self.title_transfer_rule, TransferRule
        ):
            raise TypeError("title_transfer_rule must be a TransferRule")
        if self.risk_transfer_rule is not None and not isinstance(
            self.risk_transfer_rule, TransferRule
        ):
            raise TypeError("risk_transfer_rule must be a TransferRule")
        if self.payment_rule is not None and not isinstance(
            self.payment_rule, PhysicalPaymentRule
        ):
            raise TypeError("payment_rule must be a PhysicalPaymentRule")

        if isinstance(self.documentary_requirements, str):
            raise TypeError("documentary_requirements must be an iterable of requirements")
        reqs: list[DocumentaryRequirement] = []
        seen_docs: set[str] = set()
        for item in self.documentary_requirements:
            req = (
                DocumentaryRequirement(item)
                if isinstance(item, str)
                else item
            )
            if not isinstance(req, DocumentaryRequirement):
                raise TypeError(
                    "documentary_requirements must contain DocumentaryRequirement or str items"
                )
            if req.document_type in seen_docs:
                raise ValueError(f"Duplicate documentary requirement {req.document_type!r}")
            seen_docs.add(req.document_type)
            reqs.append(req)
        object.__setattr__(self, "documentary_requirements", tuple(reqs))

        if self.convention_id is not None:
            object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        if self.version is not None:
            object.__setattr__(self, "version", ConventionVersion(self.version))

        method = SettlementMethod(self.settlement_method)
        if method not in _PHYSICAL_METHODS:
            raise ValueError(
                f"settlement_method {method.value!r} is incompatible with physical settlement"
            )
        object.__setattr__(self, "settlement_method", method)

        custom_name = _opt_text(self.custom_mechanism_name, "custom_mechanism_name")
        if custom_name is not None and mech is not PhysicalDeliveryMechanism.CUSTOM_MECHANISM:
            raise ValueError(
                "custom_mechanism_name may only be supplied when mechanism='custom_mechanism'"
            )
        object.__setattr__(self, "custom_mechanism_name", custom_name)

        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        if not isinstance(self.metadata, ConventionMetadata):
            raise TypeError("metadata must be ConventionMetadata")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def discharge_mode(self) -> PhysicalDischargeMode:
        """Return whether discharge moves physical material or transfers title/entitlement."""
        return cast(PhysicalDeliveryMechanism, self.mechanism).discharge_mode

    @property
    def involves_material_transport(self) -> bool:
        """Return ``True`` only when the mechanism represents physical transport/flow."""
        return cast(PhysicalDeliveryMechanism, self.mechanism).involves_material_transport

    @property
    def reference(self) -> SettlementReference | None:
        """Return the :class:`SettlementReference` when ``convention_id`` is set."""
        if self.convention_id is None:
            return None
        return SettlementReference(self.convention_id, self.version)

    def to_settlement_convention(
        self,
        *,
        convention_id: ConventionId | str | None = None,
        version: ConventionVersion | str | None = None,
        event: SettlementEvent | str = SettlementEvent.PHYSICAL_DELIVERY,
    ) -> SettlementConvention:
        """Project to a core :class:`SettlementConvention` for registry interoperability."""
        cid = convention_id if convention_id is not None else self.convention_id
        ver = version if version is not None else self.version
        if cid is None or ver is None:
            raise ValueError(
                "convention_id and version are required to project to SettlementConvention"
            )
        currency_rule = (
            SettlementCurrencyRule(settlement_currency=self.payment_rule.currency)
            if self.payment_rule is not None and self.payment_rule.currency is not None
            else None
        )
        merged_params: dict[str, object] = dict(self.parameters)
        merged_params.update(
            {
                "physical_mechanism": cast(PhysicalDeliveryMechanism, self.mechanism).value,
                "discharge_mode": self.discharge_mode.value,
                "involves_material_transport": self.involves_material_transport,
                "delivery_location": self.delivery_location,
                "mandatory_documents": tuple(
                    req.document_type
                    for req in self.documentary_requirements
                    if req.mandatory
                ),
            }
        )
        if self.custom_mechanism_name is not None:
            merged_params["custom_mechanism_name"] = self.custom_mechanism_name
        return SettlementConvention(
            convention_id=cid,
            version=ver,
            method=self.settlement_method,
            event=event,
            quantity_rule=self.quantity_rule,
            currency_rule=currency_rule,
            calendar_id=self.delivery_calendar_id,
            settlement_lag_days=(
                self.payment_rule.payment_lag_days if self.payment_rule is not None else 0
            ),
            allow_provisional=(
                self.payment_rule.allow_provisional_invoice
                if self.payment_rule is not None
                else False
            ),
            effective_period=self.effective_period,
            metadata=self.metadata,
            parameters=merged_params,
        )


def validate_documentary_requirements(
    convention: PhysicalSettlementConvention,
    evidence: PhysicalDischargeEvidence,
) -> None:
    """Verify that all mandatory documentary requirements on ``convention`` are satisfied."""
    if not isinstance(convention, PhysicalSettlementConvention):
        raise TypeError("convention must be a PhysicalSettlementConvention")
    if not isinstance(evidence, PhysicalDischargeEvidence):
        raise TypeError("evidence must be a PhysicalDischargeEvidence")

    provided = cast(frozenset[str], evidence.provided_documents)
    missing = sorted(
        req.document_type
        for req in convention.documentary_requirements
        if req.mandatory and req.document_type not in provided
    )
    if missing:
        raise ValueError(
            f"Missing mandatory physical discharge documents: {', '.join(missing)}"
        )


def evaluate_physical_settlement(
    convention: PhysicalSettlementConvention,
    *,
    contract_id: str,
    seller_id: str,
    buyer_id: str,
    commodity_id: str,
    quantity: Decimal | int,
    delivery_period: SettlementPeriod | DeliveryPeriod,
    due_date: date,
    quantity_unit: str | None = None,
    delivery_location: str | None = None,
    convention_id: ConventionId | str | None = None,
    reference_version: ConventionVersion | str | None = None,
    event: SettlementEvent | str = SettlementEvent.PHYSICAL_DELIVERY,
    cash_obligation: CashObligation | None = None,
    evidence: PhysicalDischargeEvidence | None = None,
    adjustments: Iterable[SettlementAdjustment] = (),
    obligation_id: str | None = None,
    instruction_id: str | None = None,
    context: SettlementContext | None = None,
    is_provisional: bool = False,
) -> SettlementResult:
    """Create typed physical settlement obligations and discharge instructions from a convention."""
    if not isinstance(convention, PhysicalSettlementConvention):
        raise TypeError("convention must be a PhysicalSettlementConvention")
    if context is not None and not isinstance(context, SettlementContext):
        raise TypeError("context must be a SettlementContext")
    if cash_obligation is not None and not isinstance(cash_obligation, CashObligation):
        raise TypeError("cash_obligation must be a CashObligation")
    _exact_bool(is_provisional, "is_provisional")

    allow_provisional = (
        convention.payment_rule.allow_provisional_invoice
        if convention.payment_rule is not None
        else False
    )
    if is_provisional and not allow_provisional:
        raise ValueError("PhysicalSettlementConvention does not permit provisional settlement")

    if evidence is not None:
        validate_documentary_requirements(convention, evidence)

    cid = convention_id if convention_id is not None else convention.convention_id
    ver = reference_version if reference_version is not None else convention.version
    if cid is None or ver is None:
        raise ValueError(
            "convention_id and reference_version must be set on the convention or passed explicitly"
        )

    contract = _text(contract_id, "contract_id")
    seller = _text(seller_id, "seller_id")
    buyer = _text(buyer_id, "buyer_id")
    commodity = _text(commodity_id, "commodity_id")
    qty = _decimal(quantity, "quantity", allow_negative=False)
    due = _exact_date(due_date, "due_date")
    resolved_event = SettlementEvent(event)
    unit = (
        _opt_text(quantity_unit, "quantity_unit")
        or (convention.quantity_rule.quantity_unit if convention.quantity_rule is not None else None)
    )
    if unit is None:
        raise ValueError("quantity_unit must be supplied or configured on convention.quantity_rule")

    location = _opt_text(delivery_location, "delivery_location") or convention.delivery_location
    ob_id = (
        _text(obligation_id, "obligation_id")
        if obligation_id is not None
        else f"{contract}:{resolved_event.value}:{due.isoformat()}:physical"
    )
    inst_id = (
        _text(instruction_id, "instruction_id")
        if instruction_id is not None
        else f"{ob_id}:instruction"
    )

    physical_ob = PhysicalObligation(
        obligation_id=ob_id,
        contract_id=contract,
        payer_id=seller,
        receiver_id=buyer,
        due_date=due,
        convention_id=cid,
        reference_version=ver,
        quantity=qty,
        quantity_unit=unit,
        commodity_id=commodity,
        delivery_location=location,
        delivery_period=delivery_period,
    )

    inst_params: dict[str, object] = {
        "physical_mechanism": cast(PhysicalDeliveryMechanism, convention.mechanism).value,
        "discharge_mode": convention.discharge_mode.value,
        "involves_material_transport": convention.involves_material_transport,
    }
    if convention.custom_mechanism_name is not None:
        inst_params["custom_mechanism_name"] = convention.custom_mechanism_name
    if convention.title_transfer_rule is not None:
        inst_params["title_transfer_point"] = convention.title_transfer_rule.transfer_point
    if convention.risk_transfer_rule is not None:
        inst_params["risk_transfer_point"] = convention.risk_transfer_rule.transfer_point
    if evidence is not None and evidence.entitlement_reference is not None:
        inst_params["entitlement_reference"] = evidence.entitlement_reference

    instruction = SettlementInstruction(
        instruction_id=inst_id,
        obligation_id=ob_id,
        contract_id=contract,
        method=convention.settlement_method,
        event=resolved_event,
        due_date=due,
        payer_id=seller,
        receiver_id=buyer,
        convention_id=cid,
        reference_version=ver,
        delivery_location=location,
        currency=(
            cash_obligation.currency
            if cash_obligation is not None
            else (convention.payment_rule.currency if convention.payment_rule else None)
        ),
        parameters=inst_params,
    )

    obligations: tuple[SettlementObligation, ...] = (
        (physical_ob, cash_obligation) if cash_obligation is not None else (physical_ob,)
    )
    metadata: dict[str, object] = {
        "physical_mechanism": cast(PhysicalDeliveryMechanism, convention.mechanism).value,
        "discharge_mode": convention.discharge_mode.value,
        "involves_material_transport": convention.involves_material_transport,
        "delivery_location": location,
    }
    if convention.custom_mechanism_name is not None:
        metadata["custom_mechanism_name"] = convention.custom_mechanism_name
    if evidence is not None:
        metadata["provided_documents"] = tuple(sorted(evidence.provided_documents))
        if evidence.entitlement_reference is not None:
            metadata["entitlement_reference"] = evidence.entitlement_reference

    return SettlementResult(
        convention_id=cid,
        reference_version=ver,
        event=resolved_event,
        method=convention.settlement_method,
        settlement_date=due,
        obligations=obligations,
        adjustments=tuple(adjustments),
        instructions=(instruction,),
        is_provisional=is_provisional,
        settlement_period=(
            delivery_period
            if isinstance(delivery_period, SettlementPeriod)
            else (context.settlement_period if context is not None else None)
        ),
        metadata=metadata,
    )

"""Lossless JSON and dictionary serialisation/deserialisation for CashFlow and all nested structures."""

from __future__ import annotations

from . import exceptions as errors

import json
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ...core.conventions.enums import RoundingMode
from .amounts import (
    AmountAssumption,
    AmountPrecisionPolicy,
    AmountProvenance,
    CashFlowAmount,
    ConditionalAmount,
    EstimatedAmount,
    FormulaAmount,
    KnownAmount,
    PartialAmount,
    ProjectedAmount,
    ScenarioAmount,
    UnresolvedAmount,
    ZeroAmount,
)
from .base import CashFlow
from .components import CashFlowComponent
from .enums import (
    AmountCertainty,
    CalculationStatus,
    CashFlowCategory,
    CashFlowComponentKind,
    CashFlowDirection,
    CashFlowStatus,
    CashFlowType,
    CustomCashFlowType,
    EconomicPurpose,
    InvoiceStatus,
    NettingEligibility,
    ObligationStatus,
    PaymentStatus,
    RecordStatus,
    SettlementMethod,
)
from .identifiers import (
    AgreementId,
    CashFlowId,
    ClearingHouseId,
    CommodityId,
    CurrencyCode,
    InstrumentId,
    InvoiceId,
    LegId,
    LifecycleEventId,
    LocationId,
    ObligationId,
    ProductId,
    SettlementId,
    SpecificationVersion,
    TradeId,
    TransactionId,
    VenueId,
)
from .metadata import CashFlowMetadata, DateWindow, RevisionLink
from .references import (
    AgreementReference,
    InvoiceReference,
    PartyReference,
    PayoffReference,
    SettlementReference,
)
from .status import CashFlowState

__all__ = (
    "CASHFLOW_SCHEMA_VERSION",
    "serialise_amount",
    "deserialise_amount",
    "serialise_cashflow",
    "deserialise_cashflow",
    "cashflow_to_json",
    "cashflow_from_json",
    "serialise_cashflows",
    "deserialise_cashflows",
)

CASHFLOW_SCHEMA_VERSION = "1.0.0"


def _enc_val(v: Any) -> Any:
    if isinstance(v, Decimal):
        return {"__decimal__": str(v)}
    if isinstance(v, datetime):
        return {"__datetime__": v.isoformat()}
    if isinstance(v, date):
        return {"__date__": v.isoformat()}
    if isinstance(v, Mapping):
        return {str(k): _enc_val(val) for k, val in sorted(v.items(), key=lambda kv: str(kv[0]))}
    if isinstance(v, (list, tuple)):
        return [_enc_val(x) for x in v]
    if isinstance(v, (set, frozenset)):
        return {"__set__": [_enc_val(x) for x in sorted(v, key=str)]}
    return v


def _dec_val(v: Any) -> Any:
    if isinstance(v, dict):
        if list(v.keys()) == ["__decimal__"]:
            return Decimal(v["__decimal__"])
        if list(v.keys()) == ["__datetime__"]:
            return datetime.fromisoformat(v["__datetime__"])
        if list(v.keys()) == ["__date__"]:
            return date.fromisoformat(v["__date__"])
        if list(v.keys()) == ["__set__"]:
            return frozenset(_dec_val(x) for x in v["__set__"])
        return {k: _dec_val(val) for k, val in v.items()}
    if isinstance(v, list):
        return [_dec_val(x) for x in v]
    return v


def _ser_party(p: PartyReference | None) -> dict[str, Any] | None:
    if p is None:
        return None
    return {
        "party_id": p.party_id,
        "role": p.role,
        "legal_entity_identifier": p.legal_entity_identifier,
        "account_id": p.account_id,
        "jurisdiction": p.jurisdiction,
    }


def _deser_party(d: Mapping[str, Any] | None) -> PartyReference | None:
    if d is None:
        return None
    return PartyReference(
        party_id=d["party_id"],
        role=d.get("role"),
        legal_entity_identifier=d.get("legal_entity_identifier"),
        account_id=d.get("account_id"),
        jurisdiction=d.get("jurisdiction"),
    )


def _ser_payoff_ref(r: PayoffReference | None) -> dict[str, Any] | None:
    if r is None:
        return None
    return {
        "payoff_id": r.payoff_id,
        "payoff_type": r.payoff_type,
        "version": r.version,
        "currency": r.currency,
    }


def _deser_payoff_ref(d: Mapping[str, Any] | None) -> PayoffReference | None:
    if d is None:
        return None
    return PayoffReference(
        payoff_id=d["payoff_id"],
        payoff_type=d.get("payoff_type"),
        version=d.get("version"),
        currency=d.get("currency"),
    )


def _ser_date_window(w: DateWindow | None) -> dict[str, str] | None:
    if w is None:
        return None
    return {"start_date": w.start_date.isoformat(), "end_date": w.end_date.isoformat()}


def _deser_date_window(d: Mapping[str, Any] | None) -> DateWindow | None:
    if d is None:
        return None
    return DateWindow(date.fromisoformat(d["start_date"]), date.fromisoformat(d["end_date"]))


def _codec_boundary(fn):
    from functools import wraps

    @wraps(fn)
    def checked(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except errors.CashFlowSerialisationError:
            raise
        except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
            raise errors.CashFlowSerialisationError(f"Invalid cashflow data in {fn.__name__}") from exc
    return checked


@_codec_boundary
def serialise_amount(amount: CashFlowAmount) -> dict[str, Any]:
    """Losslessly serialise any :class:`CashFlowAmount` subclass with exact Decimal and assumption preservation."""
    payload: dict[str, Any] = {
        "kind": type(amount).__name__,
        "currency": str(amount.currency),
        "certainty": amount.certainty.value,
        "value": str(amount.value) if amount.value is not None else None,
        "formula": amount.formula,
        "payoff_reference": _ser_payoff_ref(amount.payoff_reference),
        "known_inputs": _enc_val(dict(amount.known_inputs)),
        "outstanding_inputs": list(amount.outstanding_inputs),
        "assumptions": [
            {
                "name": a.name,
                "value": _enc_val(a.value),
                "description": a.description,
                "source": a.source,
            }
            for a in amount.assumptions
        ],
        "observation_versions": dict(amount.observation_versions),
        "precision_policy": (
            {
                "decimal_places": amount.precision_policy.decimal_places,
                "rounding_mode": amount.precision_policy.rounding_mode.value,
                "working_precision": amount.precision_policy.working_precision,
                "round_final_only": amount.precision_policy.round_final_only,
            }
            if amount.precision_policy is not None
            else None
        ),
        "provenance": (
            {
                "source": amount.provenance.source,
                "methodology": amount.provenance.methodology,
                "calculated_at": amount.provenance.calculated_at.isoformat() if amount.provenance.calculated_at else None,
                "provider_id": amount.provenance.provider_id,
                "input_references": list(amount.provenance.input_references),
                "notes": amount.provenance.notes,
            }
            if amount.provenance is not None
            else None
        ),
        "gross_amount": str(amount.gross_amount) if amount.gross_amount is not None else None,
        "tax_amount": str(amount.tax_amount) if amount.tax_amount is not None else None,
        "fee_amount": str(amount.fee_amount) if amount.fee_amount is not None else None,
        "unresolved_reason": amount.unresolved_reason,
    }
    if isinstance(amount, ZeroAmount):
        payload["reason"] = amount.reason
    elif isinstance(amount, ProjectedAmount):
        payload["projection_date"] = amount.projection_date.isoformat() if amount.projection_date else None
        payload["projection_basis"] = amount.projection_basis
    elif isinstance(amount, PartialAmount):
        payload["known_value"] = str(amount.known_value)
        payload["resolved_component_ids"] = list(amount.resolved_component_ids)
        payload["unresolved_component_ids"] = list(amount.unresolved_component_ids)
    elif isinstance(amount, ConditionalAmount):
        payload["condition_expression"] = amount.condition_expression
        payload["if_true_amount"] = serialise_amount(amount.if_true_amount) if amount.if_true_amount else None
        payload["if_false_amount"] = serialise_amount(amount.if_false_amount) if amount.if_false_amount else None
    elif isinstance(amount, ScenarioAmount):
        payload["scenario_id"] = amount.scenario_id
        payload["scenario_name"] = amount.scenario_name
    return payload


@_codec_boundary
def deserialise_amount(data: Mapping[str, Any]) -> CashFlowAmount:
    """Reconstruct the exact :class:`CashFlowAmount` subclass from a serialised dictionary."""
    kind = data["kind"]
    curr = CurrencyCode(data["currency"])
    pp_d = data.get("precision_policy")
    pp = (
        AmountPrecisionPolicy(
            decimal_places=pp_d["decimal_places"],
            rounding_mode=RoundingMode(pp_d["rounding_mode"]),
            working_precision=pp_d["working_precision"],
            round_final_only=pp_d["round_final_only"],
        )
        if pp_d is not None
        else None
    )
    prov_d = data.get("provenance")
    prov = (
        AmountProvenance(
            source=prov_d.get("source"),
            methodology=prov_d.get("methodology"),
            calculated_at=datetime.fromisoformat(prov_d["calculated_at"]) if prov_d.get("calculated_at") else None,
            provider_id=prov_d.get("provider_id"),
            input_references=tuple(prov_d.get("input_references", ())),
            notes=prov_d.get("notes"),
        )
        if prov_d is not None
        else None
    )
    assumptions = tuple(
        AmountAssumption(
            name=a["name"],
            value=_dec_val(a["value"]),
            description=a.get("description"),
            source=a.get("source"),
        )
        for a in data.get("assumptions", ())
    )
    common: dict[str, Any] = {
        "currency": curr,
        "formula": data.get("formula"),
        "payoff_reference": _deser_payoff_ref(data.get("payoff_reference")),
        "known_inputs": _dec_val(data.get("known_inputs", {})),
        "outstanding_inputs": tuple(data.get("outstanding_inputs", ())),
        "assumptions": assumptions,
        "observation_versions": dict(data.get("observation_versions", {})),
        "precision_policy": pp,
        "provenance": prov,
        "gross_amount": Decimal(data["gross_amount"]) if data.get("gross_amount") is not None else None,
        "tax_amount": Decimal(data["tax_amount"]) if data.get("tax_amount") is not None else None,
        "fee_amount": Decimal(data["fee_amount"]) if data.get("fee_amount") is not None else None,
        "unresolved_reason": data.get("unresolved_reason"),
    }

    if kind == "KnownAmount":
        return KnownAmount(value=Decimal(data["value"]), **common)
    if kind == "ZeroAmount":
        return ZeroAmount(reason=data.get("reason"), **common)
    if kind == "EstimatedAmount":
        return EstimatedAmount(value=Decimal(data["value"]), **common)
    if kind == "ProjectedAmount":
        return ProjectedAmount(
            value=Decimal(data["value"]),
            projection_date=date.fromisoformat(data["projection_date"]) if data.get("projection_date") else None,
            projection_basis=data.get("projection_basis"),
            **common,
        )
    if kind == "PartialAmount":
        return PartialAmount(
            known_value=Decimal(data["known_value"]),
            resolved_component_ids=tuple(data.get("resolved_component_ids", ())),
            unresolved_component_ids=tuple(data.get("unresolved_component_ids", ())),
            **common,
        )
    if kind == "FormulaAmount":
        return FormulaAmount(**common)
    if kind == "ConditionalAmount":
        return ConditionalAmount(
            condition_expression=data["condition_expression"],
            if_true_amount=deserialise_amount(data["if_true_amount"]) if data.get("if_true_amount") else None,
            if_false_amount=deserialise_amount(data["if_false_amount"]) if data.get("if_false_amount") else None,
            **common,
        )
    if kind == "ScenarioAmount":
        return ScenarioAmount(
            scenario_id=data["scenario_id"],
            scenario_name=data.get("scenario_name"),
            value=Decimal(data["value"]),
            **common,
        )
    if kind == "UnresolvedAmount":
        return UnresolvedAmount(**common)
    return CashFlowAmount(
        value=Decimal(data["value"]) if data.get("value") is not None else None,
        certainty=AmountCertainty(data["certainty"]),
        **common,
    )


@_codec_boundary
def serialise_cashflow(cashflow: CashFlow) -> dict[str, Any]:
    """Losslessly serialise a :class:`CashFlow` into a JSON-compatible dictionary."""
    if not isinstance(cashflow, CashFlow):
        raise TypeError(f"Expected CashFlow, got {type(cashflow).__name__}")

    if isinstance(cashflow.cashflow_type, CustomCashFlowType):
        cf_type_ser: dict[str, Any] = {
            "custom": True,
            "code": cashflow.cashflow_type.code,
            "category": cashflow.cashflow_type.category.value,
            "default_economic_purpose": cashflow.cashflow_type.default_economic_purpose.value,
            "description": cashflow.cashflow_type.description,
        }
    else:
        cf_type_ser = {"custom": False, "value": cashflow.cashflow_type.value}

    meta = cashflow.metadata
    return {
        "schema_version": CASHFLOW_SCHEMA_VERSION,
        "cashflow_id": str(cashflow.cashflow_id),
        "instrument_id": str(cashflow.instrument_id),
        "cashflow_type": cf_type_ser,
        "amount": serialise_amount(cashflow.amount),
        "currency": str(cashflow.currency),
        "direction": cashflow.direction.value,
        "payment_date": cashflow.payment_date.isoformat() if cashflow.payment_date else None,
        "determination_date": cashflow.determination_date.isoformat() if cashflow.determination_date else None,
        "accrual_start": cashflow.accrual_start.isoformat() if cashflow.accrual_start else None,
        "accrual_end": cashflow.accrual_end.isoformat() if cashflow.accrual_end else None,
        "payer": _ser_party(cashflow.payer),
        "receiver": _ser_party(cashflow.receiver),
        "leg_id": str(cashflow.leg_id) if cashflow.leg_id else None,
        "obligation_id": str(cashflow.obligation_id) if cashflow.obligation_id else None,
        "payoff_reference": _ser_payoff_ref(cashflow.payoff_reference),
        "lifecycle_event_id": str(cashflow.lifecycle_event_id) if cashflow.lifecycle_event_id else None,
        "settlement_reference": (
            {
                "settlement_id": str(cashflow.settlement_reference.settlement_id),
                "settlement_system": cashflow.settlement_reference.settlement_system,
                "clearing_house_id": (
                    str(cashflow.settlement_reference.clearing_house_id)
                    if cashflow.settlement_reference.clearing_house_id
                    else None
                ),
                "venue_id": str(cashflow.settlement_reference.venue_id) if cashflow.settlement_reference.venue_id else None,
                "external_reference": cashflow.settlement_reference.external_reference,
            }
            if cashflow.settlement_reference is not None
            else None
        ),
        "economic_purpose": cashflow.economic_purpose.value if cashflow.economic_purpose else None,
        "status": cashflow.status.value,
        "state": (
            {
                "calculation_status": cashflow.state.calculation_status.value,
                "obligation_status": cashflow.state.obligation_status.value,
                "invoice_status": cashflow.state.invoice_status.value,
                "payment_status": cashflow.state.payment_status.value,
                "record_status": cashflow.state.record_status.value,
            }
            if cashflow.state is not None
            else None
        ),
        "components": [
            {
                "component_id": c.component_id,
                "kind": c.kind.value,
                "amount": str(c.amount),
                "currency": str(c.currency),
                "direction": c.direction.value,
                "description": c.description,
                "reference_id": c.reference_id,
                "taxable": c.taxable,
                "attributes": _enc_val(dict(c.attributes)),
            }
            for c in cashflow.components
        ],
        "metadata": {
            "trade_id": str(meta.trade_id) if meta.trade_id else None,
            "transaction_id": str(meta.transaction_id) if meta.transaction_id else None,
            "commodity_id": str(meta.commodity_id) if meta.commodity_id else None,
            "product_id": str(meta.product_id) if meta.product_id else None,
            "clearing_house_id": str(meta.clearing_house_id) if meta.clearing_house_id else None,
            "settlement_venue_id": str(meta.settlement_venue_id) if meta.settlement_venue_id else None,
            "delivery_location_id": str(meta.delivery_location_id) if meta.delivery_location_id else None,
            "delivery_period": _ser_date_window(meta.delivery_period),
            "invoice_reference": (
                {
                    "invoice_id": str(meta.invoice_reference.invoice_id),
                    "invoice_kind": meta.invoice_reference.invoice_kind,
                    "line_item_id": meta.invoice_reference.line_item_id,
                    "external_invoice_number": meta.invoice_reference.external_invoice_number,
                }
                if meta.invoice_reference is not None
                else None
            ),
            "payment_window": _ser_date_window(meta.payment_window),
            "original_payment_date": meta.original_payment_date.isoformat() if meta.original_payment_date else None,
            "adjusted_payment_date": meta.adjusted_payment_date.isoformat() if meta.adjusted_payment_date else None,
            "pricing_period": _ser_date_window(meta.pricing_period),
            "fixing_period": _ser_date_window(meta.fixing_period),
            "netting_eligibility": meta.netting_eligibility.value,
            "agreement_reference": (
                {
                    "agreement_id": str(meta.agreement_reference.agreement_id),
                    "agreement_type": meta.agreement_reference.agreement_type,
                    "version": meta.agreement_reference.version,
                }
                if meta.agreement_reference is not None
                else None
            ),
            "settlement_method": meta.settlement_method.value if meta.settlement_method else None,
            "calculated_at": meta.calculated_at.isoformat() if meta.calculated_at else None,
            "revision": (
                {
                    "prior_cashflow_id": str(meta.revision.prior_cashflow_id) if meta.revision.prior_cashflow_id else None,
                    "superseded_by_id": str(meta.revision.superseded_by_id) if meta.revision.superseded_by_id else None,
                    "revision_reason": meta.revision.revision_reason,
                }
                if meta.revision is not None
                else None
            ),
            "source_specification_version": (
                str(meta.source_specification_version) if meta.source_specification_version else None
            ),
            "tags": sorted(meta.tags),
            "attributes": _enc_val(dict(meta.attributes)),
        },
        "version": cashflow.version,
    }


@_codec_boundary
def deserialise_cashflow(data: Mapping[str, Any]) -> CashFlow:
    """Reconstruct a lossless :class:`CashFlow` from a dictionary produced by :func:`serialise_cashflow`."""
    cft_d = data["cashflow_type"]
    if cft_d.get("custom"):
        cf_type: CashFlowType | CustomCashFlowType = CustomCashFlowType(
            code=cft_d["code"],
            category=CashFlowCategory(cft_d["category"]),
            default_economic_purpose=EconomicPurpose(cft_d["default_economic_purpose"]),
            description=cft_d.get("description"),
        )
    else:
        cf_type = CashFlowType(cft_d["value"])

    sr_d = data.get("settlement_reference")
    settlement_ref = (
        SettlementReference(
            settlement_id=SettlementId(sr_d["settlement_id"]),
            settlement_system=sr_d.get("settlement_system"),
            clearing_house_id=ClearingHouseId(sr_d["clearing_house_id"]) if sr_d.get("clearing_house_id") else None,
            venue_id=VenueId(sr_d["venue_id"]) if sr_d.get("venue_id") else None,
            external_reference=sr_d.get("external_reference"),
        )
        if sr_d is not None
        else None
    )

    st_d = data.get("state")
    state = (
        CashFlowState(
            calculation_status=CalculationStatus(st_d["calculation_status"]),
            obligation_status=ObligationStatus(st_d["obligation_status"]),
            invoice_status=InvoiceStatus(st_d["invoice_status"]),
            payment_status=PaymentStatus(st_d["payment_status"]),
            record_status=RecordStatus(st_d["record_status"]),
        )
        if st_d is not None
        else None
    )

    components = tuple(
        CashFlowComponent(
            component_id=c["component_id"],
            kind=CashFlowComponentKind(c["kind"]),
            amount=Decimal(c["amount"]),
            currency=CurrencyCode(c["currency"]),
            direction=CashFlowDirection(c["direction"]),
            description=c.get("description"),
            reference_id=c.get("reference_id"),
            taxable=c.get("taxable", True),
            attributes=_dec_val(c.get("attributes", {})),
        )
        for c in data.get("components", ())
    )

    md = data.get("metadata", {})
    inv_d = md.get("invoice_reference")
    agr_d = md.get("agreement_reference")
    rev_d = md.get("revision")
    metadata = CashFlowMetadata(
        trade_id=TradeId(md["trade_id"]) if md.get("trade_id") else None,
        transaction_id=TransactionId(md["transaction_id"]) if md.get("transaction_id") else None,
        commodity_id=CommodityId(md["commodity_id"]) if md.get("commodity_id") else None,
        product_id=ProductId(md["product_id"]) if md.get("product_id") else None,
        clearing_house_id=ClearingHouseId(md["clearing_house_id"]) if md.get("clearing_house_id") else None,
        settlement_venue_id=VenueId(md["settlement_venue_id"]) if md.get("settlement_venue_id") else None,
        delivery_location_id=LocationId(md["delivery_location_id"]) if md.get("delivery_location_id") else None,
        delivery_period=_deser_date_window(md.get("delivery_period")),
        invoice_reference=(
            InvoiceReference(
                invoice_id=InvoiceId(inv_d["invoice_id"]),
                invoice_kind=inv_d.get("invoice_kind", "commercial"),
                line_item_id=inv_d.get("line_item_id"),
                external_invoice_number=inv_d.get("external_invoice_number"),
            )
            if inv_d is not None
            else None
        ),
        payment_window=_deser_date_window(md.get("payment_window")),
        original_payment_date=date.fromisoformat(md["original_payment_date"]) if md.get("original_payment_date") else None,
        adjusted_payment_date=date.fromisoformat(md["adjusted_payment_date"]) if md.get("adjusted_payment_date") else None,
        pricing_period=_deser_date_window(md.get("pricing_period")),
        fixing_period=_deser_date_window(md.get("fixing_period")),
        netting_eligibility=NettingEligibility(md.get("netting_eligibility", "eligible")),
        agreement_reference=(
            AgreementReference(
                agreement_id=AgreementId(agr_d["agreement_id"]),
                agreement_type=agr_d.get("agreement_type"),
                version=agr_d.get("version"),
            )
            if agr_d is not None
            else None
        ),
        settlement_method=SettlementMethod(md["settlement_method"]) if md.get("settlement_method") else None,
        calculated_at=datetime.fromisoformat(md["calculated_at"]) if md.get("calculated_at") else None,
        revision=(
            RevisionLink(
                prior_cashflow_id=CashFlowId(rev_d["prior_cashflow_id"]) if rev_d.get("prior_cashflow_id") else None,
                superseded_by_id=CashFlowId(rev_d["superseded_by_id"]) if rev_d.get("superseded_by_id") else None,
                revision_reason=rev_d.get("revision_reason"),
            )
            if rev_d is not None
            else None
        ),
        source_specification_version=(
            SpecificationVersion(md["source_specification_version"]) if md.get("source_specification_version") else None
        ),
        tags=frozenset(md.get("tags", ())),
        attributes=_dec_val(md.get("attributes", {})),
    )

    return CashFlow(
        cashflow_id=CashFlowId(data["cashflow_id"]),
        instrument_id=InstrumentId(data["instrument_id"]),
        cashflow_type=cf_type,
        amount=deserialise_amount(data["amount"]),
        currency=CurrencyCode(data["currency"]),
        direction=CashFlowDirection(data["direction"]),
        payment_date=date.fromisoformat(data["payment_date"]) if data.get("payment_date") else None,
        determination_date=date.fromisoformat(data["determination_date"]) if data.get("determination_date") else None,
        accrual_start=date.fromisoformat(data["accrual_start"]) if data.get("accrual_start") else None,
        accrual_end=date.fromisoformat(data["accrual_end"]) if data.get("accrual_end") else None,
        payer=_deser_party(data.get("payer")),
        receiver=_deser_party(data.get("receiver")),
        leg_id=LegId(data["leg_id"]) if data.get("leg_id") else None,
        obligation_id=ObligationId(data["obligation_id"]) if data.get("obligation_id") else None,
        payoff_reference=_deser_payoff_ref(data.get("payoff_reference")),
        lifecycle_event_id=LifecycleEventId(data["lifecycle_event_id"]) if data.get("lifecycle_event_id") else None,
        settlement_reference=settlement_ref,
        economic_purpose=EconomicPurpose(data["economic_purpose"]) if data.get("economic_purpose") else None,
        status=CashFlowStatus(data["status"]),
        state=state,
        components=components,
        metadata=metadata,
        version=int(data.get("version", 1)),
    )


@_codec_boundary
def cashflow_to_json(cashflow: CashFlow, *, indent: int | None = None) -> str:
    """Serialise a :class:`CashFlow` into canonical lossless JSON."""
    return json.dumps(serialise_cashflow(cashflow), sort_keys=True, indent=indent)


@_codec_boundary
def cashflow_from_json(raw: str) -> CashFlow:
    """Deserialise a :class:`CashFlow` from lossless JSON."""
    return deserialise_cashflow(json.loads(raw))


def serialise_cashflows(cashflows: Sequence[CashFlow]) -> list[dict[str, Any]]:
    return [serialise_cashflow(cf) for cf in cashflows]


def deserialise_cashflows(items: Sequence[Mapping[str, Any]]) -> tuple[CashFlow, ...]:
    return tuple(deserialise_cashflow(item) for item in items)

"""Validate external mappings against packaged schemas and construct domain objects.

The caller selects the record type. No provider, file path or executable
implementation is selected from the payload. Keep the original mapping for
source attribution when the corresponding domain type has no metadata field.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from importlib.resources import files
from typing import Any

from ....core.units.currencies import FXFixing
from ..aggregation.netting import NettingAgreementRule
from ..base import CashFlow
from ..charges.exchange_fees import VenueFeeSchedule
from ..charges.fees import ChargeCalculationRule
from ..exceptions import CashFlowValidationError
from ..invoicing.allocations import PaymentRecord
from ..invoicing.models import Invoice, InvoiceLineItem
from ..margin.collateral import CollateralTransferSpec
from ..references import PartyReference
from ..schedules.base import CashFlowSchedule, ScheduleDateBundle, ScheduledCashFlowEntry
from ..schedules.payment_dates import PaymentDateRule
from ..schedules.payment_lags import PaymentLag
from ..serialisation import deserialise_cashflow

ExternalRecord = (
    CashFlow | CashFlowSchedule | PaymentDateRule | PaymentRecord | Invoice
    | VenueFeeSchedule | FXFixing | NettingAgreementRule | CollateralTransferSpec
)

_RECORD_TYPES = (
    "cashflow", "payment_schedule", "payment_conventions", "payment_record",
    "invoice", "fee_schedule", "fx_fixing", "netting_agreement", "collateral_transfer",
)


def get_schema(record_type: str) -> dict[str, Any]:
    """Return a fresh, standalone Draft 2020-12 schema."""
    if record_type not in _RECORD_TYPES:
        raise CashFlowValidationError(f"Unknown reference record type {record_type!r}")
    path = files("commodex.instruments.cashflows").joinpath("reference_data", "schemas", f"{record_type}.schema.json")
    return json.loads(path.read_text(encoding="utf-8"))


def _fields(data: Mapping[str, Any]) -> dict[str, Any]:
    fields = dict(data)
    for name, value in fields.items():
        if value is None:
            continue
        if name.endswith("_date") or name in {"effective_from", "effective_to", "accrual_start", "accrual_end"}:
            fields[name] = date.fromisoformat(value)
        elif name in {"timestamp", "valid_until"}:
            fields[name] = datetime.fromisoformat(value)
        elif name in {"payer", "receiver", "seller", "buyer", "party_a", "party_b", "deliverer"}:
            fields[name] = PartyReference(**value)
        elif name in {
            "amount", "rate", "fixed_amount", "amount_or_supplied_value", "quantity_or_par_value",
            "commodity_quantity", "unit_price", "gross_amount",
        }:
            fields[name] = Decimal(value)
    return fields


def _entry(item: Mapping[str, Any]) -> ScheduledCashFlowEntry:
    fields = _fields(item)
    fields["dates"] = ScheduleDateBundle(**_fields(item["dates"]))
    return ScheduledCashFlowEntry(**fields)


def parse_record(record_type: str, data: Mapping[str, Any]) -> ExternalRecord:
    """Parse one customer record using the optional Commodex schemas extra."""
    try:
        from jsonschema import Draft202012Validator, FormatChecker, ValidationError
    except ImportError as exc:
        raise ImportError("Cash-flow record validation requires the 'schemas' extra") from exc

    schema = get_schema(record_type)
    if not isinstance(data, Mapping):
        raise CashFlowValidationError("Expected a reference record object")
    try:
        payload = dict(data)
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(payload)
        if record_type == "cashflow":
            return deserialise_cashflow(payload)
        payload.pop("schema_version")
        payload.pop("source_type", None)
        fields = _fields(payload)
        if record_type == "payment_schedule":
            fields["entries"] = tuple(_entry(item) for item in fields["entries"])
            return CashFlowSchedule(**fields)
        if record_type == "payment_conventions":
            fields["lag"] = PaymentLag(**fields["lag"])
            return PaymentDateRule(**fields)
        if record_type == "payment_record":
            return PaymentRecord(**fields)
        if record_type == "invoice":
            fields["line_items"] = tuple(
                InvoiceLineItem(currency=fields["currency"], **_fields(line)) for line in fields["line_items"]
            )
            return Invoice(**fields)
        if record_type == "fee_schedule":
            fields["rules_by_kind"] = {
                kind: ChargeCalculationRule(**_fields(rule)) for kind, rule in fields["rules_by_kind"].items()
            }
            return VenueFeeSchedule(**fields)
        if record_type == "fx_fixing":
            return FXFixing(**fields)
        if record_type == "netting_agreement":
            return NettingAgreementRule(**fields)
        if record_type == "collateral_transfer":
            return CollateralTransferSpec(**fields)
        raise AssertionError(record_type)
    except ValidationError as exc:
        raise CashFlowValidationError(f"Invalid {record_type} at {exc.json_path} ({exc.validator})") from exc
    except (ValueError, TypeError, KeyError, ArithmeticError, AttributeError) as exc:
        raise CashFlowValidationError(f"Invalid {record_type} record") from exc


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate reference record field")
    return fields


def _reject_constant(value: str) -> None:
    raise ValueError("Non-finite JSON number")


def load_record(record_type: str, raw: str | bytes) -> ExternalRecord:
    """Read JSON text or bytes supplied by the caller."""
    try:
        data = json.loads(raw, object_pairs_hook=_unique_fields, parse_constant=_reject_constant)
    except ValueError as exc:
        raise CashFlowValidationError("Invalid reference record JSON") from exc
    return parse_record(record_type, data)

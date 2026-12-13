"""Commercial invoice settlement conventions for physical commodity discharge.

Supports both simple physical invoices:

    V = Q_accepted * P_invoice

and general contractual invoices with explicit components:

    V = Q_accepted * P_adjusted + C_contractual + T_applicable - D_applicable

where quality, location, freight, handling, storage, external tax, deduction,
FX conversion, and rounding inputs are supplied by applicable contractual
rules. This module does not implement a general tax or accounting engine.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import cast

from ...calendar.provenance import freeze_audit_value
from ..enums import RoundingMode
from .enums import SettlementEvent, SettlementMethod
from .types import (
    CashObligation,
    SettlementAdjustment,
    SettlementContext,
    SettlementConvention,
    SettlementResult,
)

__all__ = [
    "ExternalTaxItem",
    "InvoiceCalculation",
    "InvoiceCharge",
    "InvoiceComponentKind",
    "InvoiceDeduction",
    "InvoiceFxConversion",
    "InvoicePriceAdjustment",
    "InvoicePriceBasis",
    "InvoiceRoundingRule",
    "InvoiceType",
    "calculate_commercial_invoice",
    "invoice_to_settlement_result",
    "simple_invoice_value",
]


class InvoiceType(StrEnum):
    """Contractual classification of a commercial settlement invoice."""

    PROVISIONAL = "provisional"
    """Initial estimated or preliminary invoice subject to final revision."""

    FINAL = "final"
    """Revised confirmed commercial invoice."""

    CREDIT_NOTE = "credit_note"
    """Reduction or reversal credited back to the buyer."""

    DEBIT_NOTE = "debit_note"
    """Additional monetary amount payable by the buyer."""


class InvoicePriceBasis(StrEnum):
    """Pricing basis of the contractual invoice unit price."""

    FIXED = "fixed"
    FLOATING = "floating"
    FORMULA = "formula"


class InvoiceComponentKind(StrEnum):
    """Contractual category of an invoice price adjustment or charge."""

    QUALITY_ADJUSTMENT = "quality_adjustment"
    LOCATION_ADJUSTMENT = "location_adjustment"
    FREIGHT_ADJUSTMENT = "freight_adjustment"
    HANDLING_CHARGE = "handling_charge"
    STORAGE_CHARGE = "storage_charge"
    CONTRACTUAL_CHARGE = "contractual_charge"


_PRICE_ADJUSTMENT_KINDS = frozenset(
    {
        InvoiceComponentKind.QUALITY_ADJUSTMENT,
        InvoiceComponentKind.LOCATION_ADJUSTMENT,
        InvoiceComponentKind.FREIGHT_ADJUSTMENT,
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


def _round_decimal(
    value: Decimal,
    rounding_mode: RoundingMode | str | None,
    decimal_places: int | None,
) -> Decimal:
    if decimal_places is None:
        return value
    places = _exact_int(decimal_places, "decimal_places", allow_negative=False)
    mode = RoundingMode.HALF_UP if rounding_mode is None else RoundingMode(rounding_mode)
    quantum = Decimal(1) if places == 0 else Decimal(1).scaleb(-places)
    return value.quantize(quantum, rounding=mode.decimal_rounding)


@dataclass(frozen=True, slots=True)
class InvoiceRoundingRule:
    """Explicit quantity, unit-price, and monetary rounding conventions for invoicing."""

    quantity_decimal_places: int | None = None
    quantity_rounding_mode: RoundingMode | str = RoundingMode.HALF_UP
    price_decimal_places: int | None = None
    price_rounding_mode: RoundingMode | str = RoundingMode.HALF_UP
    monetary_decimal_places: int | None = None
    monetary_rounding_mode: RoundingMode | str = RoundingMode.HALF_UP

    def __post_init__(self) -> None:
        if self.quantity_decimal_places is not None:
            _exact_int(self.quantity_decimal_places, "quantity_decimal_places", allow_negative=False)
        object.__setattr__(
            self, "quantity_rounding_mode", RoundingMode(self.quantity_rounding_mode)
        )
        if self.price_decimal_places is not None:
            _exact_int(self.price_decimal_places, "price_decimal_places", allow_negative=False)
        object.__setattr__(self, "price_rounding_mode", RoundingMode(self.price_rounding_mode))
        if self.monetary_decimal_places is not None:
            _exact_int(self.monetary_decimal_places, "monetary_decimal_places", allow_negative=False)
        object.__setattr__(
            self, "monetary_rounding_mode", RoundingMode(self.monetary_rounding_mode)
        )


@dataclass(frozen=True, slots=True)
class InvoiceFxConversion:
    """Explicit FX conversion reference from invoice currency to settlement currency."""

    invoice_currency: str
    settlement_currency: str
    fx_rate: Decimal
    fx_reference_id: str | None = None
    fx_date: date | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "invoice_currency", _text(self.invoice_currency, "invoice_currency")
        )
        object.__setattr__(
            self, "settlement_currency", _text(self.settlement_currency, "settlement_currency")
        )
        object.__setattr__(
            self, "fx_rate", _decimal(self.fx_rate, "fx_rate", allow_negative=False, allow_zero=False)
        )
        object.__setattr__(self, "fx_reference_id", _opt_text(self.fx_reference_id, "fx_reference_id"))
        if self.fx_date is not None:
            _exact_date(self.fx_date, "fx_date")

    def convert(self, amount: Decimal) -> Decimal:
        """Convert an invoice-currency amount into settlement currency without rounding."""
        return _decimal(amount, "amount") * self.fx_rate


@dataclass(frozen=True, slots=True)
class InvoicePriceAdjustment:
    """Per-unit quality, location, or freight differential entering ``P_adjusted``."""

    kind: InvoiceComponentKind | str
    rate: Decimal
    description: str = ""
    reference: str | None = None

    def __post_init__(self) -> None:
        kind = InvoiceComponentKind(self.kind)
        if kind not in _PRICE_ADJUSTMENT_KINDS:
            raise ValueError(
                f"InvoicePriceAdjustment kind must be quality, location, or freight, got {kind.value!r}"
            )
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "rate", _decimal(self.rate, "rate"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        object.__setattr__(self, "reference", _opt_text(self.reference, "reference"))


@dataclass(frozen=True, slots=True)
class InvoiceCharge:
    """Contractual monetary charge entering ``C_contractual`` (lump-sum or per-unit)."""

    kind: InvoiceComponentKind | str
    amount: Decimal | None = None
    rate_per_unit: Decimal | None = None
    currency: str | None = None
    description: str = ""
    reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", InvoiceComponentKind(self.kind))
        if (self.amount is None) == (self.rate_per_unit is None):
            raise ValueError("InvoiceCharge must specify exactly one of amount or rate_per_unit")
        if self.amount is not None:
            object.__setattr__(self, "amount", _decimal(self.amount, "amount"))
        if self.rate_per_unit is not None:
            object.__setattr__(
                self, "rate_per_unit", _decimal(self.rate_per_unit, "rate_per_unit")
            )
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        object.__setattr__(self, "reference", _opt_text(self.reference, "reference"))

    def evaluate(self, accepted_quantity: Decimal) -> Decimal:
        """Return the charge monetary amount in invoice currency."""
        if self.amount is not None:
            return self.amount
        assert self.rate_per_unit is not None
        return self.rate_per_unit * accepted_quantity


@dataclass(frozen=True, slots=True)
class ExternalTaxItem:
    """Externally supplied applicable tax amount or explicit rate (not a tax engine)."""

    tax_name: str
    amount: Decimal | None = None
    rate: Decimal | None = None
    taxable_amount: Decimal | None = None
    currency: str | None = None
    rule_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "tax_name", _text(self.tax_name, "tax_name"))
        if (self.amount is None) == (self.rate is None):
            raise ValueError("ExternalTaxItem must specify exactly one of amount or rate")
        if self.amount is not None:
            object.__setattr__(self, "amount", _decimal(self.amount, "amount", allow_negative=False))
            if self.taxable_amount is not None:
                raise ValueError("taxable_amount only applies when rate is specified")
        if self.rate is not None:
            object.__setattr__(self, "rate", _decimal(self.rate, "rate", allow_negative=False))
        if self.taxable_amount is not None:
            object.__setattr__(
                self, "taxable_amount", _decimal(self.taxable_amount, "taxable_amount", allow_negative=False)
            )
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "rule_reference", _opt_text(self.rule_reference, "rule_reference"))

    def evaluate(self, default_taxable_base: Decimal) -> Decimal:
        """Return the externally supplied tax amount."""
        if self.amount is not None:
            return self.amount
        assert self.rate is not None
        base = self.taxable_amount if self.taxable_amount is not None else max(default_taxable_base, Decimal(0))
        return base * self.rate


@dataclass(frozen=True, slots=True)
class InvoiceDeduction:
    """Contractual deduction entering ``-D_applicable`` on a commercial invoice."""

    deduction_type: str
    amount: Decimal
    currency: str | None = None
    description: str = ""
    reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "deduction_type", _text(self.deduction_type, "deduction_type"))
        object.__setattr__(self, "amount", _decimal(self.amount, "amount", allow_negative=False))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        object.__setattr__(self, "reference", _opt_text(self.reference, "reference"))


@dataclass(frozen=True, slots=True)
class InvoiceCalculation:
    """Auditable breakdown of a physical commodity commercial invoice."""

    invoice_id: str
    invoice_type: InvoiceType
    contract_id: str
    seller_id: str
    buyer_id: str
    due_date: date
    accepted_quantity: Decimal
    unrounded_quantity: Decimal
    quantity_unit: str
    base_price: Decimal
    price_basis: InvoicePriceBasis
    price_adjustment_total: Decimal
    adjusted_price: Decimal
    unrounded_adjusted_price: Decimal
    goods_value: Decimal
    contractual_charges_total: Decimal
    taxes_total: Decimal
    deductions_total: Decimal
    invoice_currency: str
    invoice_total: Decimal
    settlement_currency: str
    settlement_total: Decimal
    unrounded_settlement_total: Decimal
    fx_conversion: InvoiceFxConversion | None = None
    is_provisional: bool = False
    reference_invoice_id: str | None = None
    prior_provisional_amount: Decimal | None = None
    net_payable_delta: Decimal | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "invoice_id", _text(self.invoice_id, "invoice_id"))
        object.__setattr__(self, "invoice_type", InvoiceType(self.invoice_type))
        object.__setattr__(self, "contract_id", _text(self.contract_id, "contract_id"))
        object.__setattr__(self, "seller_id", _text(self.seller_id, "seller_id"))
        object.__setattr__(self, "buyer_id", _text(self.buyer_id, "buyer_id"))
        _exact_date(self.due_date, "due_date")
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(self, "price_basis", InvoicePriceBasis(self.price_basis))
        object.__setattr__(
            self, "invoice_currency", _text(self.invoice_currency, "invoice_currency")
        )
        object.__setattr__(
            self, "settlement_currency", _text(self.settlement_currency, "settlement_currency")
        )
        _exact_bool(self.is_provisional, "is_provisional")
        object.__setattr__(
            self, "reference_invoice_id", _opt_text(self.reference_invoice_id, "reference_invoice_id")
        )
        object.__setattr__(self, "metadata", _freeze(self.metadata))


def simple_invoice_value(
    accepted_quantity: Decimal | int,
    invoice_price: Decimal | int,
    *,
    rounding_rule: InvoiceRoundingRule | None = None,
) -> Decimal:
    """Compute a simple physical invoice ``V = Q_accepted * P_invoice``."""
    if rounding_rule is not None and not isinstance(rounding_rule, InvoiceRoundingRule):
        raise TypeError("rounding_rule must be an InvoiceRoundingRule")
    qty = _decimal(accepted_quantity, "accepted_quantity", allow_negative=False)
    price = _decimal(invoice_price, "invoice_price")
    if rounding_rule is not None:
        qty = _round_decimal(
            qty, rounding_rule.quantity_rounding_mode, rounding_rule.quantity_decimal_places
        )
        price = _round_decimal(
            price, rounding_rule.price_rounding_mode, rounding_rule.price_decimal_places
        )
        return _round_decimal(
            qty * price,
            rounding_rule.monetary_rounding_mode,
            rounding_rule.monetary_decimal_places,
        )
    return qty * price


def calculate_commercial_invoice(
    *,
    invoice_id: str,
    contract_id: str,
    seller_id: str,
    buyer_id: str,
    due_date: date,
    accepted_quantity: Decimal | int,
    quantity_unit: str,
    base_price: Decimal | int,
    invoice_currency: str,
    invoice_type: InvoiceType | str = InvoiceType.FINAL,
    price_basis: InvoicePriceBasis | str = InvoicePriceBasis.FIXED,
    price_adjustments: Iterable[InvoicePriceAdjustment] = (),
    charges: Iterable[InvoiceCharge] = (),
    taxes: Iterable[ExternalTaxItem] = (),
    deductions: Iterable[InvoiceDeduction] = (),
    fx_conversion: InvoiceFxConversion | None = None,
    rounding_rule: InvoiceRoundingRule | None = None,
    reference_invoice_id: str | None = None,
    prior_provisional_amount: Decimal | int | None = None,
    metadata: Mapping[str, object] | None = None,
) -> InvoiceCalculation:
    """Calculate a full contractual commercial invoice with explicit components.

    Computes ``V = Q_accepted * P_adjusted + C_contractual + T_applicable - D_applicable``
    in ``invoice_currency``, applies optional FX conversion into ``settlement_currency``,
    and applies quantity, price, and monetary rounding rules.
    """
    inv_type = InvoiceType(invoice_type)
    basis = InvoicePriceBasis(price_basis)
    inv_ccy = _text(invoice_currency, "invoice_currency")
    due = _exact_date(due_date, "due_date")
    if rounding_rule is not None and not isinstance(rounding_rule, InvoiceRoundingRule):
        raise TypeError("rounding_rule must be an InvoiceRoundingRule")
    if fx_conversion is not None:
        if not isinstance(fx_conversion, InvoiceFxConversion):
            raise TypeError("fx_conversion must be an InvoiceFxConversion")
        if fx_conversion.invoice_currency != inv_ccy:
            raise ValueError(
                f"fx_conversion.invoice_currency {fx_conversion.invoice_currency!r} does not "
                f"match invoice_currency {inv_ccy!r}"
            )
    if prior_provisional_amount is not None and inv_type is not InvoiceType.FINAL:
        raise ValueError("prior_provisional_amount applies only to FINAL invoices")

    raw_qty = _decimal(accepted_quantity, "accepted_quantity", allow_negative=False)
    raw_base_price = _decimal(base_price, "base_price")

    if rounding_rule is not None:
        qty = _round_decimal(
            raw_qty, rounding_rule.quantity_rounding_mode, rounding_rule.quantity_decimal_places
        )
    else:
        qty = raw_qty

    adj_tuple = tuple(price_adjustments)
    if not all(isinstance(item, InvoicePriceAdjustment) for item in adj_tuple):
        raise TypeError("price_adjustments must contain InvoicePriceAdjustment instances")
    price_adj_total = sum((item.rate for item in adj_tuple), Decimal(0))
    unrounded_adj_price = raw_base_price + price_adj_total

    if rounding_rule is not None:
        adj_price = _round_decimal(
            unrounded_adj_price,
            rounding_rule.price_rounding_mode,
            rounding_rule.price_decimal_places,
        )
    else:
        adj_price = unrounded_adj_price

    goods_value = qty * adj_price

    charge_tuple = tuple(charges)
    if not all(isinstance(item, InvoiceCharge) for item in charge_tuple):
        raise TypeError("charges must contain InvoiceCharge instances")
    charges_total = Decimal(0)
    for ch in charge_tuple:
        if ch.currency is not None and ch.currency != inv_ccy:
            raise ValueError(
                f"Charge currency {ch.currency!r} does not match invoice_currency {inv_ccy!r}"
            )
        charges_total += ch.evaluate(qty)

    ded_tuple = tuple(deductions)
    if not all(isinstance(item, InvoiceDeduction) for item in ded_tuple):
        raise TypeError("deductions must contain InvoiceDeduction instances")
    deductions_total = Decimal(0)
    for ded in ded_tuple:
        if ded.currency is not None and ded.currency != inv_ccy:
            raise ValueError(
                f"Deduction currency {ded.currency!r} does not match invoice_currency {inv_ccy!r}"
            )
        deductions_total += ded.amount

    tax_tuple = tuple(taxes)
    if not all(isinstance(item, ExternalTaxItem) for item in tax_tuple):
        raise TypeError("taxes must contain ExternalTaxItem instances")
    default_tax_base = goods_value + charges_total - deductions_total
    taxes_total = Decimal(0)
    for tax in tax_tuple:
        if tax.currency is not None and tax.currency != inv_ccy:
            raise ValueError(
                f"Tax currency {tax.currency!r} does not match invoice_currency {inv_ccy!r}"
            )
        taxes_total += tax.evaluate(default_tax_base)

    unrounded_invoice_total = goods_value + charges_total + taxes_total - deductions_total

    if fx_conversion is not None:
        settle_ccy = fx_conversion.settlement_currency
        unrounded_settle_total = fx_conversion.convert(unrounded_invoice_total)
        invoice_total = unrounded_invoice_total
    else:
        settle_ccy = inv_ccy
        unrounded_settle_total = unrounded_invoice_total
        invoice_total = unrounded_invoice_total

    if rounding_rule is not None:
        settlement_total = _round_decimal(
            unrounded_settle_total,
            rounding_rule.monetary_rounding_mode,
            rounding_rule.monetary_decimal_places,
        )
        if fx_conversion is None:
            invoice_total = settlement_total
    else:
        settlement_total = unrounded_settle_total

    prior_prov: Decimal | None = None
    net_delta: Decimal | None = None
    if prior_provisional_amount is not None:
        prior_prov = _decimal(prior_provisional_amount, "prior_provisional_amount")
        net_delta = settlement_total - prior_prov

    meta: dict[str, object] = {} if metadata is None else dict(metadata)
    meta.update(
        {
            "price_adjustment_count": len(adj_tuple),
            "charge_count": len(charge_tuple),
            "tax_count": len(tax_tuple),
            "deduction_count": len(ded_tuple),
        }
    )
    if fx_conversion is not None:
        meta["fx_rate"] = fx_conversion.fx_rate
        if fx_conversion.fx_reference_id is not None:
            meta["fx_reference_id"] = fx_conversion.fx_reference_id

    return InvoiceCalculation(
        invoice_id=invoice_id,
        invoice_type=inv_type,
        contract_id=contract_id,
        seller_id=seller_id,
        buyer_id=buyer_id,
        due_date=due,
        accepted_quantity=qty,
        unrounded_quantity=raw_qty,
        quantity_unit=quantity_unit,
        base_price=raw_base_price,
        price_basis=basis,
        price_adjustment_total=price_adj_total,
        adjusted_price=adj_price,
        unrounded_adjusted_price=unrounded_adj_price,
        goods_value=goods_value,
        contractual_charges_total=charges_total,
        taxes_total=taxes_total,
        deductions_total=deductions_total,
        invoice_currency=inv_ccy,
        invoice_total=invoice_total,
        settlement_currency=settle_ccy,
        settlement_total=settlement_total,
        unrounded_settlement_total=unrounded_settle_total,
        fx_conversion=fx_conversion,
        is_provisional=inv_type is InvoiceType.PROVISIONAL,
        reference_invoice_id=reference_invoice_id,
        prior_provisional_amount=prior_prov,
        net_payable_delta=net_delta,
        metadata=meta,
    )


def invoice_to_settlement_result(
    invoice: InvoiceCalculation,
    convention: SettlementConvention,
    *,
    event: SettlementEvent | str | None = None,
    obligation_id: str | None = None,
    context: SettlementContext | None = None,
    emit_zero_obligation: bool = False,
) -> SettlementResult:
    """Convert an :class:`InvoiceCalculation` into a typed :class:`SettlementResult`."""
    if not isinstance(invoice, InvoiceCalculation):
        raise TypeError("invoice must be an InvoiceCalculation")
    if not isinstance(convention, SettlementConvention):
        raise TypeError("convention must be a SettlementConvention")
    if context is not None and not isinstance(context, SettlementContext):
        raise TypeError("context must be a SettlementContext")
    _exact_bool(emit_zero_obligation, "emit_zero_obligation")

    if invoice.is_provisional and not convention.allow_provisional:
        raise ValueError("Convention does not permit provisional invoices")

    if event is not None:
        resolved_event = SettlementEvent(event)
    elif invoice.invoice_type is InvoiceType.PROVISIONAL:
        resolved_event = SettlementEvent.PROVISIONAL_SETTLEMENT
    elif invoice.invoice_type is InvoiceType.FINAL and invoice.net_payable_delta is not None:
        resolved_event = SettlementEvent.TRUE_UP
    elif invoice.invoice_type in {InvoiceType.CREDIT_NOTE, InvoiceType.DEBIT_NOTE}:
        resolved_event = SettlementEvent.CORRECTION_SETTLEMENT
    else:
        resolved_event = SettlementEvent.INVOICE_SETTLEMENT

    # Signed amount from buyer-to-seller perspective (positive => buyer pays seller)
    if invoice.invoice_type is InvoiceType.CREDIT_NOTE:
        signed_buyer_payable = -invoice.settlement_total
    elif invoice.net_payable_delta is not None:
        signed_buyer_payable = invoice.net_payable_delta
    else:
        signed_buyer_payable = invoice.settlement_total

    obligations: tuple[CashObligation, ...]
    if signed_buyer_payable == 0 and not emit_zero_obligation:
        obligations = ()
    else:
        ob_id = (
            _text(obligation_id, "obligation_id")
            if obligation_id is not None
            else f"{invoice.invoice_id}:cash"
        )
        if signed_buyer_payable >= 0:
            payer, receiver, magnitude = invoice.buyer_id, invoice.seller_id, signed_buyer_payable
        else:
            payer, receiver, magnitude = invoice.seller_id, invoice.buyer_id, -signed_buyer_payable
        obligations = (
            CashObligation(
                obligation_id=ob_id,
                contract_id=invoice.contract_id,
                payer_id=payer,
                receiver_id=receiver,
                due_date=invoice.due_date,
                convention_id=convention.convention_id,
                reference_version=convention.version,
                amount=magnitude,
                currency=invoice.settlement_currency,
            ),
        )

    adjustments: list[SettlementAdjustment] = []
    if invoice.invoice_type in {InvoiceType.CREDIT_NOTE, InvoiceType.DEBIT_NOTE}:
        adjustments.append(
            SettlementAdjustment(
                adjustment_id=f"{invoice.invoice_id}:{invoice.invoice_type.value}",
                adjustment_type=invoice.invoice_type.value,
                amount=signed_buyer_payable,
                currency=invoice.settlement_currency,
                effective_date=invoice.due_date,
                reference_obligation_id=invoice.reference_invoice_id,
            )
        )
    elif invoice.net_payable_delta is not None:
        adjustments.append(
            SettlementAdjustment(
                adjustment_id=f"{invoice.invoice_id}:true_up",
                adjustment_type="true_up",
                amount=invoice.net_payable_delta,
                currency=invoice.settlement_currency,
                effective_date=invoice.due_date,
                reference_obligation_id=invoice.reference_invoice_id,
            )
        )

    result_method = (
        convention.method
        if convention.method in {SettlementMethod.CASH, SettlementMethod.NET_CASH, SettlementMethod.GROSS_CASH}
        else SettlementMethod.CASH
    )

    meta: dict[str, object] = {
        "invoice_id": invoice.invoice_id,
        "invoice_type": invoice.invoice_type.value,
        "price_basis": invoice.price_basis.value,
        "accepted_quantity": invoice.accepted_quantity,
        "quantity_unit": invoice.quantity_unit,
        "adjusted_price": invoice.adjusted_price,
        "goods_value": invoice.goods_value,
        "contractual_charges_total": invoice.contractual_charges_total,
        "taxes_total": invoice.taxes_total,
        "deductions_total": invoice.deductions_total,
        "invoice_currency": invoice.invoice_currency,
        "settlement_currency": invoice.settlement_currency,
        "settlement_total": invoice.settlement_total,
        "signed_buyer_payable": signed_buyer_payable,
    }
    if invoice.reference_invoice_id is not None:
        meta["reference_invoice_id"] = invoice.reference_invoice_id

    return SettlementResult(
        convention_id=convention.convention_id,
        reference_version=convention.version,
        event=resolved_event,
        method=result_method,
        settlement_date=invoice.due_date,
        obligations=obligations,
        adjustments=adjustments,
        is_provisional=invoice.is_provisional,
        settlement_period=context.settlement_period if context is not None else None,
        metadata=meta,
    )

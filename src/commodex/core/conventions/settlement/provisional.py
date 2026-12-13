"""Provisional settlement conventions, finalisation, and true-up settlement.

Provisional pricing is standard in metals, concentrates, crude oil, and other
physical commodity markets where final weight, assay/quality, quotational
period price, or FX rate is only confirmed after delivery.

For a simplified arrangement:

    C_true_up = V_final - V_provisional

Original provisional settlement records are strictly immutable and preserved
unchanged alongside the final settlement and true-up records to guarantee
auditability and accurate historical point-in-time valuation.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import cast

from ...calendar.provenance import freeze_audit_value
from ...calendar.types import UTCTimestamp
from ..enums import RoundingMode
from .enums import SettlementEvent, SettlementMethod
from .invoice import (
    ExternalTaxItem,
    InvoiceCalculation,
    InvoiceCharge,
    InvoiceComponentKind,
    InvoiceDeduction,
    InvoiceFxConversion,
    InvoicePriceAdjustment,
    InvoicePriceBasis,
    InvoiceRoundingRule,
    InvoiceType,
    calculate_commercial_invoice,
    invoice_to_settlement_result,
)
from .types import (
    CashObligation,
    SettlementAdjustment,
    SettlementContext,
    SettlementConvention,
    SettlementResult,
)

__all__ = [
    "AssaySnapshot",
    "PriceSnapshot",
    "ProvisionalFxSnapshot",
    "ProvisionalSettlementRecord",
    "ProvisionalStage",
    "QuantitySnapshot",
    "FinalSettlementRecord",
    "TrueUpSettlementRecord",
    "create_provisional_settlement",
    "finalise_provisional_settlement",
    "historical_settlement_as_of",
    "true_up_amount",
]


class ProvisionalStage(StrEnum):
    """Lifecycle stage of a quantity, assay, price, or settlement snapshot."""

    PROVISIONAL = "provisional"
    FINAL = "final"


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
class QuantitySnapshot:
    """Provisional or final confirmed physical quantity measurement."""

    stage: ProvisionalStage | str
    quantity: Decimal
    quantity_unit: str
    basis: str = "contracted"
    measurement_date: date | None = None
    certificate_reference: str | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "stage", ProvisionalStage(self.stage))
        object.__setattr__(
            self, "quantity", _decimal(self.quantity, "quantity", allow_negative=False)
        )
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(self, "basis", _text(self.basis, "basis"))
        if self.measurement_date is not None:
            _exact_date(self.measurement_date, "measurement_date")
        object.__setattr__(
            self,
            "certificate_reference",
            _opt_text(self.certificate_reference, "certificate_reference"),
        )
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class AssaySnapshot:
    """Provisional quality or final assay measurements and resulting quality differential."""

    stage: ProvisionalStage | str
    measurements: Mapping[str, Decimal] = field(default_factory=dict)
    quality_differential: Decimal = Decimal(0)
    specification_id: str | None = None
    assay_date: date | None = None
    certificate_reference: str | None = None
    laboratory: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "stage", ProvisionalStage(self.stage))
        if not isinstance(self.measurements, Mapping):
            raise TypeError("measurements must be a mapping of parameter name to Decimal")
        cleaned: dict[str, Decimal] = {}
        for k, v in self.measurements.items():
            cleaned[_text(k, "measurement name")] = _decimal(v, f"measurements[{k!r}]")
        object.__setattr__(self, "measurements", MappingProxyType(cleaned))
        object.__setattr__(
            self,
            "quality_differential",
            _decimal(self.quality_differential, "quality_differential"),
        )
        object.__setattr__(
            self, "specification_id", _opt_text(self.specification_id, "specification_id")
        )
        if self.assay_date is not None:
            _exact_date(self.assay_date, "assay_date")
        object.__setattr__(
            self,
            "certificate_reference",
            _opt_text(self.certificate_reference, "certificate_reference"),
        )
        object.__setattr__(self, "laboratory", _opt_text(self.laboratory, "laboratory"))


@dataclass(frozen=True, slots=True)
class PriceSnapshot:
    """Provisional or final unit price observation/calculation."""

    stage: ProvisionalStage | str
    price: Decimal
    currency: str
    price_unit: str | None = None
    price_basis: InvoicePriceBasis | str = InvoicePriceBasis.FLOATING
    benchmark_id: str | None = None
    pricing_date: date | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "stage", ProvisionalStage(self.stage))
        object.__setattr__(self, "price", _decimal(self.price, "price"))
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _opt_text(self.price_unit, "price_unit"))
        object.__setattr__(self, "price_basis", InvoicePriceBasis(self.price_basis))
        object.__setattr__(self, "benchmark_id", _opt_text(self.benchmark_id, "benchmark_id"))
        if self.pricing_date is not None:
            _exact_date(self.pricing_date, "pricing_date")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class ProvisionalFxSnapshot:
    """Provisional or final FX rate snapshot for currency conversion."""

    stage: ProvisionalStage | str
    invoice_currency: str
    settlement_currency: str
    fx_rate: Decimal
    fx_reference_id: str | None = None
    fx_date: date | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "stage", ProvisionalStage(self.stage))
        object.__setattr__(
            self, "invoice_currency", _text(self.invoice_currency, "invoice_currency")
        )
        object.__setattr__(
            self, "settlement_currency", _text(self.settlement_currency, "settlement_currency")
        )
        object.__setattr__(
            self,
            "fx_rate",
            _decimal(self.fx_rate, "fx_rate", allow_negative=False, allow_zero=False),
        )
        object.__setattr__(
            self, "fx_reference_id", _opt_text(self.fx_reference_id, "fx_reference_id")
        )
        if self.fx_date is not None:
            _exact_date(self.fx_date, "fx_date")

    def to_invoice_fx(self) -> InvoiceFxConversion:
        """Convert to :class:`InvoiceFxConversion` for commercial invoice valuation."""
        return InvoiceFxConversion(
            invoice_currency=self.invoice_currency,
            settlement_currency=self.settlement_currency,
            fx_rate=self.fx_rate,
            fx_reference_id=self.fx_reference_id,
            fx_date=self.fx_date,
        )


@dataclass(frozen=True, slots=True)
class ProvisionalSettlementRecord:
    """Immutable original provisional settlement record preserved for audit and replay."""

    record_id: str
    contract_id: str
    seller_id: str
    buyer_id: str
    provisional_date: date
    provisional_quantity: QuantitySnapshot
    provisional_price: PriceSnapshot
    provisional_invoice: InvoiceCalculation
    settlement_result: SettlementResult
    provisional_quality: AssaySnapshot | None = None
    provisional_fx: ProvisionalFxSnapshot | None = None
    provisional_payment_fraction: Decimal = Decimal(1)
    recorded_at: datetime | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "record_id", _text(self.record_id, "record_id"))
        object.__setattr__(self, "contract_id", _text(self.contract_id, "contract_id"))
        object.__setattr__(self, "seller_id", _text(self.seller_id, "seller_id"))
        object.__setattr__(self, "buyer_id", _text(self.buyer_id, "buyer_id"))
        _exact_date(self.provisional_date, "provisional_date")
        if not isinstance(self.provisional_quantity, QuantitySnapshot):
            raise TypeError("provisional_quantity must be a QuantitySnapshot")
        if self.provisional_quantity.stage is not ProvisionalStage.PROVISIONAL:
            raise ValueError("provisional_quantity must have stage='provisional'")
        if not isinstance(self.provisional_price, PriceSnapshot):
            raise TypeError("provisional_price must be a PriceSnapshot")
        if self.provisional_price.stage is not ProvisionalStage.PROVISIONAL:
            raise ValueError("provisional_price must have stage='provisional'")
        if not isinstance(self.provisional_invoice, InvoiceCalculation):
            raise TypeError("provisional_invoice must be an InvoiceCalculation")
        if self.provisional_invoice.invoice_type is not InvoiceType.PROVISIONAL:
            raise ValueError("provisional_invoice must have invoice_type='provisional'")
        if not isinstance(self.settlement_result, SettlementResult):
            raise TypeError("settlement_result must be a SettlementResult")
        if self.provisional_quality is not None:
            if not isinstance(self.provisional_quality, AssaySnapshot):
                raise TypeError("provisional_quality must be an AssaySnapshot")
            if self.provisional_quality.stage is not ProvisionalStage.PROVISIONAL:
                raise ValueError("provisional_quality must have stage='provisional'")
        if self.provisional_fx is not None:
            if not isinstance(self.provisional_fx, ProvisionalFxSnapshot):
                raise TypeError("provisional_fx must be a ProvisionalFxSnapshot")
            if self.provisional_fx.stage is not ProvisionalStage.PROVISIONAL:
                raise ValueError("provisional_fx must have stage='provisional'")
        frac = _decimal(
            self.provisional_payment_fraction,
            "provisional_payment_fraction",
            allow_negative=False,
            allow_zero=False,
        )
        if frac > Decimal(1):
            raise ValueError("provisional_payment_fraction cannot exceed 1")
        object.__setattr__(self, "provisional_payment_fraction", frac)
        if self.recorded_at is not None:
            object.__setattr__(self, "recorded_at", UTCTimestamp(self.recorded_at).value)
        object.__setattr__(self, "metadata", _freeze(self.metadata))

    @property
    def provisional_value(self) -> Decimal:
        """Return the originally settled provisional monetary value ``V_provisional``."""
        return self.provisional_invoice.settlement_total

    @property
    def settlement_currency(self) -> str:
        return self.provisional_invoice.settlement_currency


@dataclass(frozen=True, slots=True)
class FinalSettlementRecord:
    """Immutable confirmed final settlement record linked to an earlier provisional record."""

    record_id: str
    provisional_record_id: str
    contract_id: str
    finalisation_date: date
    final_quantity: QuantitySnapshot
    final_price: PriceSnapshot
    final_invoice: InvoiceCalculation
    final_assay: AssaySnapshot | None = None
    final_fx: ProvisionalFxSnapshot | None = None
    recorded_at: datetime | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "record_id", _text(self.record_id, "record_id"))
        object.__setattr__(
            self,
            "provisional_record_id",
            _text(self.provisional_record_id, "provisional_record_id"),
        )
        object.__setattr__(self, "contract_id", _text(self.contract_id, "contract_id"))
        _exact_date(self.finalisation_date, "finalisation_date")
        if not isinstance(self.final_quantity, QuantitySnapshot):
            raise TypeError("final_quantity must be a QuantitySnapshot")
        if self.final_quantity.stage is not ProvisionalStage.FINAL:
            raise ValueError("final_quantity must have stage='final'")
        if not isinstance(self.final_price, PriceSnapshot):
            raise TypeError("final_price must be a PriceSnapshot")
        if self.final_price.stage is not ProvisionalStage.FINAL:
            raise ValueError("final_price must have stage='final'")
        if not isinstance(self.final_invoice, InvoiceCalculation):
            raise TypeError("final_invoice must be an InvoiceCalculation")
        if self.final_invoice.invoice_type is not InvoiceType.FINAL:
            raise ValueError("final_invoice must have invoice_type='final'")
        if self.final_assay is not None:
            if not isinstance(self.final_assay, AssaySnapshot):
                raise TypeError("final_assay must be an AssaySnapshot")
            if self.final_assay.stage is not ProvisionalStage.FINAL:
                raise ValueError("final_assay must have stage='final'")
        if self.final_fx is not None:
            if not isinstance(self.final_fx, ProvisionalFxSnapshot):
                raise TypeError("final_fx must be a ProvisionalFxSnapshot")
            if self.final_fx.stage is not ProvisionalStage.FINAL:
                raise ValueError("final_fx must have stage='final'")
        if self.recorded_at is not None:
            object.__setattr__(self, "recorded_at", UTCTimestamp(self.recorded_at).value)
        object.__setattr__(self, "metadata", _freeze(self.metadata))

    @property
    def final_value(self) -> Decimal:
        """Return the confirmed final monetary value ``V_final``."""
        return self.final_invoice.settlement_total


@dataclass(frozen=True, slots=True)
class TrueUpSettlementRecord:
    """Immutable true-up record preserving both original provisional and confirmed final records."""

    provisional_record: ProvisionalSettlementRecord
    final_record: FinalSettlementRecord
    true_up_value: Decimal
    settlement_currency: str
    true_up_date: date
    settlement_result: SettlementResult
    recorded_at: datetime | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.provisional_record, ProvisionalSettlementRecord):
            raise TypeError("provisional_record must be a ProvisionalSettlementRecord")
        if not isinstance(self.final_record, FinalSettlementRecord):
            raise TypeError("final_record must be a FinalSettlementRecord")
        if self.final_record.provisional_record_id != self.provisional_record.record_id:
            raise ValueError("final_record does not reference provisional_record")
        object.__setattr__(self, "true_up_value", _decimal(self.true_up_value, "true_up_value"))
        object.__setattr__(
            self, "settlement_currency", _text(self.settlement_currency, "settlement_currency")
        )
        _exact_date(self.true_up_date, "true_up_date")
        if not isinstance(self.settlement_result, SettlementResult):
            raise TypeError("settlement_result must be a SettlementResult")
        if self.recorded_at is not None:
            object.__setattr__(self, "recorded_at", UTCTimestamp(self.recorded_at).value)
        object.__setattr__(self, "metadata", _freeze(self.metadata))


def true_up_amount(
    final_value: Decimal | int,
    provisional_value: Decimal | int,
    *,
    rounding_mode: RoundingMode | str | None = None,
    decimal_places: int | None = None,
) -> Decimal:
    """Compute signed true-up amount ``C_true_up = V_final - V_provisional``.

    Positive values indicate an additional payment owed by the buyer to the
    seller; negative values indicate a refund owed by the seller to the buyer.
    """
    v_final = _decimal(final_value, "final_value")
    v_prov = _decimal(provisional_value, "provisional_value")
    return _round_decimal(v_final - v_prov, rounding_mode, decimal_places)


def create_provisional_settlement(
    convention: SettlementConvention,
    *,
    record_id: str,
    invoice_id: str,
    contract_id: str,
    seller_id: str,
    buyer_id: str,
    due_date: date,
    provisional_quantity: QuantitySnapshot,
    provisional_price: PriceSnapshot,
    provisional_quality: AssaySnapshot | None = None,
    provisional_fx: ProvisionalFxSnapshot | None = None,
    provisional_payment_fraction: Decimal | int = Decimal(1),
    price_adjustments: Iterable[InvoicePriceAdjustment] = (),
    charges: Iterable[InvoiceCharge] = (),
    taxes: Iterable[ExternalTaxItem] = (),
    deductions: Iterable[InvoiceDeduction] = (),
    rounding_rule: InvoiceRoundingRule | None = None,
    recorded_at: datetime | None = None,
    context: SettlementContext | None = None,
    metadata: Mapping[str, object] | None = None,
) -> ProvisionalSettlementRecord:
    """Create an immutable :class:`ProvisionalSettlementRecord` and its provisional invoice."""
    if not isinstance(convention, SettlementConvention):
        raise TypeError("convention must be a SettlementConvention")
    if not convention.allow_provisional:
        raise ValueError("SettlementConvention does not permit provisional settlement")
    if not isinstance(provisional_quantity, QuantitySnapshot):
        raise TypeError("provisional_quantity must be a QuantitySnapshot")
    if not isinstance(provisional_price, PriceSnapshot):
        raise TypeError("provisional_price must be a PriceSnapshot")
    if provisional_quality is not None and not isinstance(provisional_quality, AssaySnapshot):
        raise TypeError("provisional_quality must be an AssaySnapshot")
    if provisional_fx is not None and not isinstance(provisional_fx, ProvisionalFxSnapshot):
        raise TypeError("provisional_fx must be a ProvisionalFxSnapshot")

    frac = _decimal(
        provisional_payment_fraction,
        "provisional_payment_fraction",
        allow_negative=False,
        allow_zero=False,
    )
    if frac > Decimal(1):
        raise ValueError("provisional_payment_fraction cannot exceed 1")

    adjs = list(price_adjustments)
    if provisional_quality is not None and provisional_quality.quality_differential != 0:
        adjs.append(
            InvoicePriceAdjustment(
                kind=InvoiceComponentKind.QUALITY_ADJUSTMENT,
                rate=provisional_quality.quality_differential,
                description="Provisional quality differential",
                reference=provisional_quality.certificate_reference,
            )
        )

    full_provisional = calculate_commercial_invoice(
        invoice_id=invoice_id,
        contract_id=contract_id,
        seller_id=seller_id,
        buyer_id=buyer_id,
        due_date=due_date,
        accepted_quantity=provisional_quantity.quantity,
        quantity_unit=provisional_quantity.quantity_unit,
        base_price=provisional_price.price,
        invoice_currency=provisional_price.currency,
        invoice_type=InvoiceType.PROVISIONAL,
        price_basis=provisional_price.price_basis,
        price_adjustments=adjs,
        charges=charges,
        taxes=taxes,
        deductions=deductions,
        fx_conversion=provisional_fx.to_invoice_fx() if provisional_fx is not None else None,
        rounding_rule=rounding_rule,
        metadata={"provisional_payment_fraction": frac},
    )

    # Apply provisional payment percentage (e.g. 90% on concentrates) via explicit deduction if < 1
    if frac < Decimal(1):
        retention = full_provisional.invoice_total * (Decimal(1) - frac)
        provisional_invoice = calculate_commercial_invoice(
            invoice_id=invoice_id,
            contract_id=contract_id,
            seller_id=seller_id,
            buyer_id=buyer_id,
            due_date=due_date,
            accepted_quantity=provisional_quantity.quantity,
            quantity_unit=provisional_quantity.quantity_unit,
            base_price=provisional_price.price,
            invoice_currency=provisional_price.currency,
            invoice_type=InvoiceType.PROVISIONAL,
            price_basis=provisional_price.price_basis,
            price_adjustments=adjs,
            charges=charges,
            taxes=taxes,
            deductions=(
                *deductions,
                InvoiceDeduction(
                    deduction_type="provisional_retention",
                    amount=retention,
                    currency=provisional_price.currency,
                    description=f"Provisional billing at {frac * 100}%",
                ),
            ),
            fx_conversion=provisional_fx.to_invoice_fx() if provisional_fx is not None else None,
            rounding_rule=rounding_rule,
            metadata={"provisional_payment_fraction": frac},
        )
    else:
        provisional_invoice = full_provisional

    result = invoice_to_settlement_result(
        provisional_invoice,
        convention,
        event=SettlementEvent.PROVISIONAL_SETTLEMENT,
        context=context,
    )

    return ProvisionalSettlementRecord(
        record_id=record_id,
        contract_id=contract_id,
        seller_id=seller_id,
        buyer_id=buyer_id,
        provisional_date=due_date,
        provisional_quantity=provisional_quantity,
        provisional_price=provisional_price,
        provisional_invoice=provisional_invoice,
        settlement_result=result,
        provisional_quality=provisional_quality,
        provisional_fx=provisional_fx,
        provisional_payment_fraction=frac,
        recorded_at=recorded_at,
        metadata={} if metadata is None else metadata,
    )


def finalise_provisional_settlement(
    provisional_record: ProvisionalSettlementRecord,
    convention: SettlementConvention,
    *,
    final_record_id: str,
    final_invoice_id: str,
    due_date: date,
    final_quantity: QuantitySnapshot,
    final_price: PriceSnapshot,
    final_assay: AssaySnapshot | None = None,
    final_fx: ProvisionalFxSnapshot | None = None,
    price_adjustments: Iterable[InvoicePriceAdjustment] = (),
    charges: Iterable[InvoiceCharge] = (),
    taxes: Iterable[ExternalTaxItem] = (),
    deductions: Iterable[InvoiceDeduction] = (),
    rounding_rule: InvoiceRoundingRule | None = None,
    recorded_at: datetime | None = None,
    context: SettlementContext | None = None,
    emit_zero_obligation: bool = False,
    metadata: Mapping[str, object] | None = None,
) -> TrueUpSettlementRecord:
    """Confirm final quantity/assay/price/FX and emit a true-up without overwriting the original record."""
    if not isinstance(provisional_record, ProvisionalSettlementRecord):
        raise TypeError("provisional_record must be a ProvisionalSettlementRecord")
    if not isinstance(convention, SettlementConvention):
        raise TypeError("convention must be a SettlementConvention")
    if not isinstance(final_quantity, QuantitySnapshot):
        raise TypeError("final_quantity must be a QuantitySnapshot")
    if not isinstance(final_price, PriceSnapshot):
        raise TypeError("final_price must be a PriceSnapshot")
    if final_assay is not None and not isinstance(final_assay, AssaySnapshot):
        raise TypeError("final_assay must be an AssaySnapshot")
    if final_fx is not None and not isinstance(final_fx, ProvisionalFxSnapshot):
        raise TypeError("final_fx must be a ProvisionalFxSnapshot")

    adjs = list(price_adjustments)
    if final_assay is not None and final_assay.quality_differential != 0:
        adjs.append(
            InvoicePriceAdjustment(
                kind=InvoiceComponentKind.QUALITY_ADJUSTMENT,
                rate=final_assay.quality_differential,
                description="Final assay quality differential",
                reference=final_assay.certificate_reference,
            )
        )

    final_invoice = calculate_commercial_invoice(
        invoice_id=final_invoice_id,
        contract_id=provisional_record.contract_id,
        seller_id=provisional_record.seller_id,
        buyer_id=provisional_record.buyer_id,
        due_date=due_date,
        accepted_quantity=final_quantity.quantity,
        quantity_unit=final_quantity.quantity_unit,
        base_price=final_price.price,
        invoice_currency=final_price.currency,
        invoice_type=InvoiceType.FINAL,
        price_basis=final_price.price_basis,
        price_adjustments=adjs,
        charges=charges,
        taxes=taxes,
        deductions=deductions,
        fx_conversion=final_fx.to_invoice_fx() if final_fx is not None else None,
        rounding_rule=rounding_rule,
        reference_invoice_id=provisional_record.provisional_invoice.invoice_id,
        prior_provisional_amount=provisional_record.provisional_value,
    )

    if final_invoice.settlement_currency != provisional_record.settlement_currency:
        raise ValueError(
            f"Final settlement currency {final_invoice.settlement_currency!r} does not match "
            f"provisional settlement currency {provisional_record.settlement_currency!r}"
        )

    delta = true_up_amount(
        final_invoice.settlement_total,
        provisional_record.provisional_value,
        rounding_mode=(
            rounding_rule.monetary_rounding_mode if rounding_rule is not None else None
        ),
        decimal_places=(
            rounding_rule.monetary_decimal_places if rounding_rule is not None else None
        ),
    )

    final_record = FinalSettlementRecord(
        record_id=final_record_id,
        provisional_record_id=provisional_record.record_id,
        contract_id=provisional_record.contract_id,
        finalisation_date=due_date,
        final_quantity=final_quantity,
        final_price=final_price,
        final_invoice=final_invoice,
        final_assay=final_assay,
        final_fx=final_fx,
        recorded_at=recorded_at,
        metadata={} if metadata is None else metadata,
    )

    true_up_result = invoice_to_settlement_result(
        final_invoice,
        convention,
        event=SettlementEvent.TRUE_UP,
        context=context,
        emit_zero_obligation=emit_zero_obligation,
    )

    true_up_meta: dict[str, object] = {} if metadata is None else dict(metadata)
    true_up_meta.update(
        {
            "provisional_record_id": provisional_record.record_id,
            "final_record_id": final_record.record_id,
            "provisional_value": provisional_record.provisional_value,
            "final_value": final_record.final_value,
            "true_up_value": delta,
            "quantity_delta": (
                final_quantity.quantity - provisional_record.provisional_quantity.quantity
                if final_quantity.quantity_unit == provisional_record.provisional_quantity.quantity_unit
                else None
            ),
            "price_delta": (
                final_price.price - provisional_record.provisional_price.price
                if final_price.currency == provisional_record.provisional_price.currency
                else None
            ),
        }
    )

    return TrueUpSettlementRecord(
        provisional_record=provisional_record,
        final_record=final_record,
        true_up_value=delta,
        settlement_currency=final_invoice.settlement_currency,
        true_up_date=due_date,
        settlement_result=true_up_result,
        recorded_at=recorded_at,
        metadata=true_up_meta,
    )


def historical_settlement_as_of(
    true_up_record: TrueUpSettlementRecord,
    as_of: datetime | date,
) -> ProvisionalSettlementRecord | TrueUpSettlementRecord:
    """Return the settlement record known at ``as_of`` without look-ahead bias.

    Before the finalisation timestamp/date, returns the preserved original
    :class:`ProvisionalSettlementRecord`. On or after finalisation, returns the
    :class:`TrueUpSettlementRecord`.
    """
    if not isinstance(true_up_record, TrueUpSettlementRecord):
        raise TypeError("true_up_record must be a TrueUpSettlementRecord")

    if isinstance(as_of, datetime):
        cutoff_utc = UTCTimestamp(as_of).value
        if true_up_record.recorded_at is not None:
            return (
                true_up_record.provisional_record
                if cutoff_utc < true_up_record.recorded_at
                else true_up_record
            )
        return (
            true_up_record.provisional_record
            if cutoff_utc.date() < true_up_record.true_up_date
            else true_up_record
        )

    if type(as_of) is not date:
        raise TypeError("as_of must be a date or timezone-aware datetime")
    return (
        true_up_record.provisional_record
        if as_of < true_up_record.true_up_date
        else true_up_record
    )

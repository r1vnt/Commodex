"""Unified immutable multi-role currency specification for commodity products.

Distinguishes quotation, contract, settlement, invoice, payment, premium, margin,
clearing, and FX reference roles. Reporting currency belongs to portfolio or
valuation context rather than the permanent product specification.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import cast

from ....core.calendar.provenance import freeze_audit_value
from ..identifiers import _text
from .clearing_currency import ClearingCurrencySpecification
from .fx_reference import FxReferenceSpecification
from .payment_currency import PaymentCurrencySpecification
from .quanto import QuantoSpecification
from .quotation_currency import QuotationCurrencySpecification
from .roles import ConversionRegime, CurrencyRole, normalise_iso_currency
from .settlement_currency import SettlementCurrencySpecification
from .validation import validate_currency_specification

__all__ = [
    "CurrencySpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True, kw_only=True)
class CurrencySpecification:
    """Declarative multi-role currency specification for a commodity instrument or product."""

    quotation: QuotationCurrencySpecification
    settlement: SettlementCurrencySpecification
    contract_currency: str | None = None
    invoice_currency: str | None = None
    payment: PaymentCurrencySpecification | None = None
    clearing: ClearingCurrencySpecification | None = None
    premium_currency: str | None = None
    margin_currency: str | None = None
    fx_references: tuple[FxReferenceSpecification, ...] = ()
    quanto: QuantoSpecification | None = None
    external_conversion_rule_id: str | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for attr in ("contract_currency", "invoice_currency", "premium_currency", "margin_currency"):
            val = getattr(self, attr)
            if val is not None:
                object.__setattr__(self, attr, normalise_iso_currency(val, attr))
        object.__setattr__(self, "fx_references", tuple(self.fx_references))
        object.__setattr__(
            self,
            "external_conversion_rule_id",
            _opt_text(self.external_conversion_rule_id, "external_conversion_rule_id"),
        )
        if not isinstance(self.metadata, Mapping):
            raise TypeError("metadata must be a Mapping")
        object.__setattr__(self, "metadata", cast(Mapping[str, object], freeze_audit_value(self.metadata)))
        self.validate()

    def validate(self) -> None:
        validate_currency_specification(self)

    @classmethod
    def same_currency(
        cls,
        currency: str,
        *,
        minor_unit_code: str | None = None,
        minor_unit_factor: int = 1,
        clearing_house_id: str | None = None,
        payment_calendar_id: str | None = None,
    ) -> CurrencySpecification:
        """Convenience constructor for single-currency commodity products."""
        ccy = normalise_iso_currency(currency, "currency")
        return cls(
            quotation=QuotationCurrencySpecification(
                currency=ccy,
                minor_unit_code=minor_unit_code,
                minor_unit_factor=minor_unit_factor,
            ),
            settlement=SettlementCurrencySpecification(
                currency=ccy,
                conversion_regime=ConversionRegime.SAME_CURRENCY,
            ),
            payment=(
                PaymentCurrencySpecification(payment_currency=ccy, payment_calendar_id=payment_calendar_id)
                if payment_calendar_id is not None
                else None
            ),
            clearing=(
                ClearingCurrencySpecification(clearing_currency=ccy, clearing_house_id=clearing_house_id)
                if clearing_house_id is not None
                else None
            ),
        )

    @property
    def effective_contract_currency(self) -> str:
        return self.contract_currency or self.quotation.effective_contract_currency

    @property
    def effective_invoice_currency(self) -> str:
        if self.invoice_currency is not None:
            return self.invoice_currency
        if self.payment is not None and self.payment.invoice_currency is not None:
            return self.payment.invoice_currency
        if self.settlement.invoice_currency is not None:
            return self.settlement.invoice_currency
        return self.settlement.currency

    @property
    def effective_payment_currency(self) -> str:
        if self.payment is not None:
            return self.payment.payment_currency
        return self.effective_invoice_currency

    @property
    def effective_premium_currency(self) -> str | None:
        return self.premium_currency or self.settlement.premium_currency

    @property
    def effective_margin_currency(self) -> str | None:
        if self.margin_currency is not None:
            return self.margin_currency
        if self.clearing is not None:
            return self.clearing.margin_currency
        return None

    @property
    def role_currencies(self) -> Mapping[CurrencyRole, str]:
        """Resolved immutable map from each populated :class:`CurrencyRole` to its ISO currency."""
        roles: dict[CurrencyRole, str] = {
            CurrencyRole.QUOTATION: self.quotation.currency,
            CurrencyRole.CONTRACT: self.effective_contract_currency,
            CurrencyRole.SETTLEMENT: self.settlement.currency,
            CurrencyRole.INVOICE: self.effective_invoice_currency,
            CurrencyRole.PAYMENT: self.effective_payment_currency,
        }
        if self.effective_premium_currency is not None:
            roles[CurrencyRole.PREMIUM] = self.effective_premium_currency
        if self.effective_margin_currency is not None:
            roles[CurrencyRole.MARGIN] = self.effective_margin_currency
        if self.clearing is not None:
            roles[CurrencyRole.CLEARING] = self.clearing.clearing_currency
        return MappingProxyType(roles)

    @property
    def distinct_currencies(self) -> frozenset[str]:
        return frozenset(self.role_currencies.values())

    @property
    def is_cross_currency(self) -> bool:
        return len(self.distinct_currencies) > 1

    @property
    def conversion_regime(self) -> ConversionRegime:
        if not self.is_cross_currency:
            return ConversionRegime.SAME_CURRENCY
        if self.quanto is not None:
            return ConversionRegime.QUANTO
        if self.external_conversion_rule_id is not None or self.settlement.external_conversion_rule_id is not None:
            return ConversionRegime.EXTERNAL_RULE
        return ConversionRegime.CROSS_CURRENCY

    @property
    def all_fx_references(self) -> tuple[FxReferenceSpecification, ...]:
        refs: list[FxReferenceSpecification] = list(self.fx_references)
        if self.settlement.fx_reference is not None:
            refs.append(self.settlement.fx_reference)
        if self.payment is not None and self.payment.fx_reference is not None:
            refs.append(self.payment.fx_reference)
        if self.clearing is not None and self.clearing.fx_reference is not None:
            refs.append(self.clearing.fx_reference)
        return tuple(dict.fromkeys(refs))

    @property
    def referenced_fx_benchmarks(self) -> tuple[str, ...]:
        benchmarks: list[str] = []
        for fx in self.all_fx_references:
            if fx.fx_benchmark_id is not None:
                benchmarks.append(fx.fx_benchmark_id)
            if fx.fallback_benchmark_id is not None:
                benchmarks.append(fx.fallback_benchmark_id)
        return tuple(dict.fromkeys(benchmarks))

    @property
    def referenced_calendars(self) -> tuple[str, ...]:
        cals: list[str] = []
        for fx in self.all_fx_references:
            if fx.fixing_calendar_id is not None:
                cals.append(fx.fixing_calendar_id)
        if self.payment is not None and self.payment.payment_calendar_id is not None:
            cals.append(self.payment.payment_calendar_id)
        return tuple(dict.fromkeys(cals))

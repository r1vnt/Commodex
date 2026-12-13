"""Validation rules for multi-role commodity currency specifications."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .clearing_currency import ClearingCurrencySpecification
from .fx_reference import FxReferenceSpecification
from .payment_currency import PaymentCurrencySpecification
from .quanto import QuantoSpecification
from .quotation_currency import QuotationCurrencySpecification
from .roles import ConversionRegime
from .settlement_currency import SettlementCurrencySpecification

if TYPE_CHECKING:
    from .types import CurrencySpecification

__all__ = [
    "validate_currency_specification",
]

_DISALLOWED_REPORTING_KEYS = frozenset({"reporting_currency", "reporting", "reporting_ccy"})


def _has_conversion_path(
    spec: CurrencySpecification,
    source_currency: str,
    target_currency: str,
) -> bool:
    if source_currency == target_currency:
        return True
    if spec.external_conversion_rule_id is not None:
        return True
    if spec.settlement.external_conversion_rule_id is not None:
        return True
    if spec.payment is not None and spec.payment.external_conversion_rule_id is not None:
        return True
    if spec.clearing is not None and spec.clearing.external_conversion_rule_id is not None:
        return True
    if spec.quanto is not None and spec.quanto.covers_pair(source_currency, target_currency):
        return True

    all_fx: list[FxReferenceSpecification] = list(spec.fx_references)
    if spec.settlement.fx_reference is not None:
        all_fx.append(spec.settlement.fx_reference)
    if spec.payment is not None and spec.payment.fx_reference is not None:
        all_fx.append(spec.payment.fx_reference)
    if spec.clearing is not None and spec.clearing.fx_reference is not None:
        all_fx.append(spec.clearing.fx_reference)

    return any(fx.covers_pair(source_currency, target_currency) for fx in all_fx)


def validate_currency_specification(spec: CurrencySpecification) -> None:
    """Validate structural, role, cross-currency conversion, and product-scope invariants."""
    if not isinstance(spec.quotation, QuotationCurrencySpecification):
        raise TypeError("quotation must be a QuotationCurrencySpecification")
    if not isinstance(spec.settlement, SettlementCurrencySpecification):
        raise TypeError("settlement must be a SettlementCurrencySpecification")
    if spec.payment is not None and not isinstance(spec.payment, PaymentCurrencySpecification):
        raise TypeError("payment must be a PaymentCurrencySpecification")
    if spec.clearing is not None and not isinstance(spec.clearing, ClearingCurrencySpecification):
        raise TypeError("clearing must be a ClearingCurrencySpecification")
    if spec.quanto is not None and not isinstance(spec.quanto, QuantoSpecification):
        raise TypeError("quanto must be a QuantoSpecification")
    for fx in spec.fx_references:
        if not isinstance(fx, FxReferenceSpecification):
            raise TypeError("fx_references must contain FxReferenceSpecification instances")

    # Guard against embedding portfolio/valuation reporting currency in product specs
    for key in spec.metadata:
        if str(key).strip().lower() in _DISALLOWED_REPORTING_KEYS:
            raise ValueError(
                "Reporting currency belongs to the portfolio or valuation context, "
                "not the permanent product CurrencySpecification"
            )

    # Cross-field consistency checks across roles
    if (
        spec.contract_currency is not None
        and spec.quotation.contract_currency is not None
        and spec.contract_currency != spec.quotation.contract_currency
    ):
        raise ValueError(
            f"contract_currency ({spec.contract_currency!r}) conflicts with "
            f"quotation.contract_currency ({spec.quotation.contract_currency!r})"
        )

    if (
        spec.invoice_currency is not None
        and spec.settlement.invoice_currency is not None
        and spec.invoice_currency != spec.settlement.invoice_currency
    ):
        raise ValueError(
            f"invoice_currency ({spec.invoice_currency!r}) conflicts with "
            f"settlement.invoice_currency ({spec.settlement.invoice_currency!r})"
        )

    if (
        spec.invoice_currency is not None
        and spec.payment is not None
        and spec.payment.invoice_currency is not None
        and spec.invoice_currency != spec.payment.invoice_currency
    ):
        raise ValueError(
            f"invoice_currency ({spec.invoice_currency!r}) conflicts with "
            f"payment.invoice_currency ({spec.payment.invoice_currency!r})"
        )

    if (
        spec.premium_currency is not None
        and spec.settlement.premium_currency is not None
        and spec.premium_currency != spec.settlement.premium_currency
    ):
        raise ValueError(
            f"premium_currency ({spec.premium_currency!r}) conflicts with "
            f"settlement.premium_currency ({spec.settlement.premium_currency!r})"
        )

    if (
        spec.margin_currency is not None
        and spec.clearing is not None
        and spec.margin_currency not in spec.clearing.eligible_margin_currencies
    ):
        raise ValueError(
            f"margin_currency ({spec.margin_currency!r}) is not in clearing.eligible_margin_currencies "
            f"{spec.clearing.eligible_margin_currencies!r}"
        )

    # Explicit conversion mechanism required whenever monetary roles cross currencies
    quote_ccy = spec.quotation.currency
    contract_ccy = spec.effective_contract_currency
    settle_ccy = spec.settlement.currency
    invoice_ccy = spec.effective_invoice_currency
    payment_ccy = spec.effective_payment_currency

    pairs_to_verify: list[tuple[str, str, str]] = [
        ("quotation->contract", quote_ccy, contract_ccy),
        ("contract->settlement", contract_ccy, settle_ccy),
        ("settlement->invoice", settle_ccy, invoice_ccy),
        ("invoice->payment", invoice_ccy, payment_ccy),
    ]
    if spec.clearing is not None:
        pairs_to_verify.append(("settlement->clearing", settle_ccy, spec.clearing.clearing_currency))

    for label, src, dst in pairs_to_verify:
        if src != dst and not _has_conversion_path(spec, src, dst):
            raise ValueError(
                f"Cross-currency role transition {label} ({src} -> {dst}) requires a matching "
                "FxReferenceSpecification, QuantoSpecification, or external_conversion_rule_id"
            )

    # Validate explicit settlement.conversion_regime against actual configuration
    if spec.settlement.conversion_regime is ConversionRegime.SAME_CURRENCY and quote_ccy != settle_ccy:
        raise ValueError(
            f"settlement.conversion_regime='same_currency' conflicts with quotation={quote_ccy!r} and settlement={settle_ccy!r}"
        )
    if spec.settlement.conversion_regime is ConversionRegime.QUANTO and spec.quanto is None:
        raise ValueError("settlement.conversion_regime='quanto' requires a QuantoSpecification")
    if spec.settlement.conversion_regime is ConversionRegime.EXTERNAL_RULE:
        if spec.external_conversion_rule_id is None and spec.settlement.external_conversion_rule_id is None:
            raise ValueError(
                "settlement.conversion_regime='external_rule' requires external_conversion_rule_id"
            )

    if spec.quanto is not None:
        distinct = spec.distinct_currencies
        if spec.quanto.source_currency not in distinct or spec.quanto.target_currency not in distinct:
            raise ValueError(
                f"QuantoSpecification pair {spec.quanto.source_currency}/{spec.quanto.target_currency} "
                f"does not match currencies present on the specification {sorted(distinct)}"
            )

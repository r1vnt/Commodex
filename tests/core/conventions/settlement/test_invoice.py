from datetime import date
from decimal import Decimal

import pytest

from commodex.core.conventions import RoundingMode, settlement
from commodex.core.conventions.settlement import (
    ExternalTaxItem,
    InvoiceCharge,
    InvoiceComponentKind,
    InvoiceDeduction,
    InvoiceFxConversion,
    InvoicePriceAdjustment,
    InvoicePriceBasis,
    InvoiceRoundingRule,
    InvoiceType,
    SettlementConvention,
    SettlementEvent,
    SettlementMethod,
    calculate_commercial_invoice,
    invoice,
    invoice_to_settlement_result,
    simple_invoice_value,
)


@pytest.mark.parametrize("name", invoice.__all__)
def test_public_exports(name):
    assert name in settlement.__all__
    assert getattr(settlement, name) is getattr(invoice, name)


def test_simple_invoice_value_with_and_without_rounding():
    assert simple_invoice_value(Decimal("1000"), Decimal("75.25")) == Decimal("75250.00")

    rule = InvoiceRoundingRule(
        quantity_decimal_places=0,
        price_decimal_places=2,
        monetary_decimal_places=2,
        monetary_rounding_mode=RoundingMode.HALF_UP,
    )
    # 1000.6 -> 1001; 75.254 -> 75.25; 1001 * 75.25 = 75325.25
    assert simple_invoice_value(Decimal("1000.6"), Decimal("75.254"), rounding_rule=rule) == Decimal("75325.25")


def test_general_commercial_invoice_all_components_and_fx():
    rounding = InvoiceRoundingRule(
        quantity_decimal_places=2,
        price_decimal_places=3,
        monetary_decimal_places=2,
        monetary_rounding_mode=RoundingMode.HALF_UP,
    )
    fx = InvoiceFxConversion(
        invoice_currency="USD",
        settlement_currency="EUR",
        fx_rate=Decimal("0.92"),
        fx_reference_id="ECB-REF",
        fx_date=date(2026, 6, 15),
    )

    calc = calculate_commercial_invoice(
        invoice_id="INV-2026-001",
        contract_id="CARGO-WTI-01",
        seller_id="exporter",
        buyer_id="refiner",
        due_date=date(2026, 6, 30),
        accepted_quantity=Decimal("10000.004"),
        quantity_unit="bbl",
        base_price=Decimal("75.000"),
        invoice_currency="USD",
        invoice_type=InvoiceType.FINAL,
        price_basis=InvoicePriceBasis.FORMULA,
        price_adjustments=[
            InvoicePriceAdjustment(InvoiceComponentKind.QUALITY_ADJUSTMENT, Decimal("1.250"), "API premium"),
            InvoicePriceAdjustment(InvoiceComponentKind.LOCATION_ADJUSTMENT, Decimal("-0.500"), "Port differential"),
            InvoicePriceAdjustment(InvoiceComponentKind.FREIGHT_ADJUSTMENT, Decimal("2.250"), "CIF freight"),
        ],
        charges=[
            InvoiceCharge(InvoiceComponentKind.HANDLING_CHARGE, amount=Decimal("2500.00"), currency="USD"),
            InvoiceCharge(InvoiceComponentKind.STORAGE_CHARGE, rate_per_unit=Decimal("0.10"), currency="USD"),
        ],
        taxes=[
            ExternalTaxItem("CustomsFee", amount=Decimal("1500.00"), currency="USD", rule_reference="EXT-TAX-1"),
            ExternalTaxItem("VAT", rate=Decimal("0.05"), taxable_amount=Decimal("10000.00"), currency="USD"),
        ],
        deductions=[
            InvoiceDeduction("early_payment_discount", Decimal("500.00"), currency="USD"),
        ],
        fx_conversion=fx,
        rounding_rule=rounding,
    )

    # Q = 10000.00; P_adj = 75.000 + 1.250 - 0.500 + 2.250 = 78.000
    # goods = 780,000.00
    # C = 2500 + (0.10 * 10000) = 3500.00
    # D = 500.00
    # T = 1500 + (0.05 * 10000) = 2000.00
    # V_USD = 780,000 + 3,500 + 2,000 - 500 = 785,000.00
    # V_EUR = 785,000 * 0.92 = 722,200.00
    assert calc.accepted_quantity == Decimal("10000.00")
    assert calc.adjusted_price == Decimal("78.000")
    assert calc.goods_value == Decimal("780000.00000")
    assert calc.contractual_charges_total == Decimal("3500.000")
    assert calc.taxes_total == Decimal("2000.0000")
    assert calc.deductions_total == Decimal("500.00")
    assert calc.invoice_total == Decimal("785000.00000")
    assert calc.settlement_currency == "EUR"
    assert calc.settlement_total == Decimal("722200.00")
    assert calc.is_provisional is False


def test_provisional_final_true_up_credit_note_and_debit_note():
    conv = SettlementConvention(
        convention_id="PHYS-INV-CONV",
        version="1",
        method=SettlementMethod.PHYSICAL,
        allow_provisional=True,
    )

    # 1. Provisional invoice
    prov = calculate_commercial_invoice(
        invoice_id="INV-PROV-1",
        contract_id="C-1",
        seller_id="seller",
        buyer_id="buyer",
        due_date=date(2026, 6, 10),
        accepted_quantity=Decimal("1000"),
        quantity_unit="mt",
        base_price=Decimal("500.00"),
        invoice_currency="USD",
        invoice_type=InvoiceType.PROVISIONAL,
        price_basis=InvoicePriceBasis.FLOATING,
    )
    res_prov = invoice_to_settlement_result(prov, conv)
    assert res_prov.event is SettlementEvent.PROVISIONAL_SETTLEMENT
    assert res_prov.is_provisional is True
    assert res_prov.cash_obligations[0].amount == Decimal("500000.00")
    assert res_prov.cash_obligations[0].payer_id == "buyer"
    assert res_prov.cash_obligations[0].receiver_id == "seller"

    # 2. Final invoice revising downwards -> seller refunds buyer the true-up delta
    final_inv = calculate_commercial_invoice(
        invoice_id="INV-FIN-1",
        contract_id="C-1",
        seller_id="seller",
        buyer_id="buyer",
        due_date=date(2026, 6, 25),
        accepted_quantity=Decimal("1000"),
        quantity_unit="mt",
        base_price=Decimal("490.00"),
        invoice_currency="USD",
        invoice_type=InvoiceType.FINAL,
        reference_invoice_id="INV-PROV-1",
        prior_provisional_amount=Decimal("500000.00"),
    )
    assert final_inv.net_payable_delta == Decimal("-10000.00")
    res_final = invoice_to_settlement_result(final_inv, conv)
    assert res_final.event is SettlementEvent.TRUE_UP
    assert res_final.cash_obligations[0].amount == Decimal("10000.00")
    assert res_final.cash_obligations[0].payer_id == "seller"
    assert res_final.cash_obligations[0].receiver_id == "buyer"
    assert res_final.adjustments[0].adjustment_type == "true_up"

    # 3. Credit note -> seller credits buyer
    cn = calculate_commercial_invoice(
        invoice_id="CN-1",
        contract_id="C-1",
        seller_id="seller",
        buyer_id="buyer",
        due_date=date(2026, 7, 1),
        accepted_quantity=Decimal("100"),
        quantity_unit="mt",
        base_price=Decimal("10.00"),
        invoice_currency="USD",
        invoice_type=InvoiceType.CREDIT_NOTE,
        reference_invoice_id="INV-FIN-1",
    )
    res_cn = invoice_to_settlement_result(cn, conv)
    assert res_cn.event is SettlementEvent.CORRECTION_SETTLEMENT
    assert res_cn.cash_obligations[0].payer_id == "seller"
    assert res_cn.cash_obligations[0].receiver_id == "buyer"
    assert res_cn.cash_obligations[0].amount == Decimal("1000.00")
    assert res_cn.adjustments[0].adjustment_type == "credit_note"

    # 4. Debit note -> buyer pays seller additional amount
    dn = calculate_commercial_invoice(
        invoice_id="DN-1",
        contract_id="C-1",
        seller_id="seller",
        buyer_id="buyer",
        due_date=date(2026, 7, 2),
        accepted_quantity=Decimal("0"),
        quantity_unit="mt",
        base_price=Decimal("0"),
        invoice_currency="USD",
        invoice_type=InvoiceType.DEBIT_NOTE,
        charges=[InvoiceCharge(InvoiceComponentKind.STORAGE_CHARGE, amount=Decimal("750.00"), currency="USD")],
        reference_invoice_id="INV-FIN-1",
    )
    res_dn = invoice_to_settlement_result(dn, conv)
    assert res_dn.event is SettlementEvent.CORRECTION_SETTLEMENT
    assert res_dn.cash_obligations[0].payer_id == "buyer"
    assert res_dn.cash_obligations[0].receiver_id == "seller"
    assert res_dn.cash_obligations[0].amount == Decimal("750.00")
    assert res_dn.adjustments[0].adjustment_type == "debit_note"


def test_invoice_validation_rejects_mismatched_currencies_and_invalid_inputs():
    with pytest.raises(ValueError, match="does not match invoice_currency"):
        calculate_commercial_invoice(
            invoice_id="INV-BAD",
            contract_id="C-1",
            seller_id="s",
            buyer_id="b",
            due_date=date(2026, 6, 1),
            accepted_quantity=Decimal("10"),
            quantity_unit="mt",
            base_price=Decimal("100"),
            invoice_currency="USD",
            charges=[InvoiceCharge(InvoiceComponentKind.HANDLING_CHARGE, amount=Decimal("50"), currency="EUR")],
        )

    with pytest.raises(ValueError, match="exactly one of amount or rate"):
        ExternalTaxItem("VAT", amount=Decimal("10"), rate=Decimal("0.1"))

    with pytest.raises(ValueError, match="quality, location, or freight"):
        InvoicePriceAdjustment(InvoiceComponentKind.STORAGE_CHARGE, Decimal("1"))

from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from commodex.core.conventions import RoundingMode, settlement
from commodex.core.conventions.settlement import (
    AssaySnapshot,
    InvoiceRoundingRule,
    PriceSnapshot,
    ProvisionalFxSnapshot,
    ProvisionalSettlementRecord,
    ProvisionalStage,
    QuantitySnapshot,
    SettlementConvention,
    SettlementEvent,
    SettlementMethod,
    TrueUpSettlementRecord,
    create_provisional_settlement,
    finalise_provisional_settlement,
    historical_settlement_as_of,
    provisional,
    true_up_amount,
)


@pytest.mark.parametrize("name", provisional.__all__)
def test_public_exports(name):
    assert name in settlement.__all__
    assert getattr(settlement, name) is getattr(provisional, name)


def test_true_up_formula():
    assert true_up_amount(Decimal("105000.00"), Decimal("90000.00")) == Decimal("15000.00")
    assert true_up_amount(Decimal("85000.00"), Decimal("90000.00")) == Decimal("-5000.00")


def test_copper_concentrate_provisional_to_final_preserves_original_record():
    conv = SettlementConvention(
        convention_id="CU-CONC-PROV",
        version="1",
        method=SettlementMethod.PHYSICAL,
        allow_provisional=True,
    )
    rounding = InvoiceRoundingRule(
        quantity_decimal_places=3,
        price_decimal_places=2,
        monetary_decimal_places=2,
        monetary_rounding_mode=RoundingMode.HALF_UP,
    )

    t_prov = datetime(2026, 6, 10, 12, 0, tzinfo=UTC)
    t_final = datetime(2026, 7, 20, 15, 0, tzinfo=UTC)

    # 1. Provisional shipment record: 90% provisional billing, provisional weight/assay/price/FX
    prov_record = create_provisional_settlement(
        conv,
        record_id="PROV-CU-001",
        invoice_id="INV-PROV-001",
        contract_id="CONC-2026-Q2",
        seller_id="miner",
        buyer_id="smelter",
        due_date=date(2026, 6, 15),
        provisional_quantity=QuantitySnapshot(
            stage=ProvisionalStage.PROVISIONAL,
            quantity=Decimal("1000"),
            quantity_unit="dmt",
            basis="bill_of_lading_dry_estimate",
            measurement_date=date(2026, 6, 10),
        ),
        provisional_quality=AssaySnapshot(
            stage=ProvisionalStage.PROVISIONAL,
            measurements={"copper_pct": Decimal("28.0"), "moisture_pct": Decimal("8.5")},
            quality_differential=Decimal("-50.00"),
            specification_id="CU-CONC-STD",
            certificate_reference="PROV-ASSAY-01",
        ),
        provisional_price=PriceSnapshot(
            stage=ProvisionalStage.PROVISIONAL,
            price=Decimal("2500.00"),
            currency="USD",
            price_unit="USD/dmt",
            benchmark_id="LME-CU-CASH",
            pricing_date=date(2026, 6, 10),
        ),
        provisional_fx=ProvisionalFxSnapshot(
            stage=ProvisionalStage.PROVISIONAL,
            invoice_currency="USD",
            settlement_currency="EUR",
            fx_rate=Decimal("0.90"),
            fx_reference_id="ECB-PROV",
            fx_date=date(2026, 6, 10),
        ),
        provisional_payment_fraction=Decimal("0.90"),
        rounding_rule=rounding,
        recorded_at=t_prov,
    )
    # Provisional full USD = 1000 * (2500 - 50) = 2,450,000 USD
    # 90% billed = 2,205,000 USD -> @ 0.90 EUR/USD = 1,984,500.00 EUR
    assert prov_record.provisional_value == Decimal("1984500.00")
    assert prov_record.settlement_currency == "EUR"
    assert prov_record.settlement_result.event is SettlementEvent.PROVISIONAL_SETTLEMENT
    assert prov_record.settlement_result.is_provisional is True

    # 2. Finalisation with confirmed outturn weight, final umpire assay, final QP price, final FX
    true_up = finalise_provisional_settlement(
        prov_record,
        conv,
        final_record_id="FIN-CU-001",
        final_invoice_id="INV-FIN-001",
        due_date=date(2026, 7, 25),
        final_quantity=QuantitySnapshot(
            stage=ProvisionalStage.FINAL,
            quantity=Decimal("1010"),
            quantity_unit="dmt",
            basis="final_dry_weight",
            measurement_date=date(2026, 7, 18),
            certificate_reference="OUTTURN-WT-01",
        ),
        final_assay=AssaySnapshot(
            stage=ProvisionalStage.FINAL,
            measurements={"copper_pct": Decimal("28.6"), "moisture_pct": Decimal("8.1")},
            quality_differential=Decimal("-20.00"),
            specification_id="CU-CONC-STD",
            assay_date=date(2026, 7, 19),
            certificate_reference="UMPIRE-ASSAY-01",
            laboratory="AHK-Lab",
        ),
        final_price=PriceSnapshot(
            stage=ProvisionalStage.FINAL,
            price=Decimal("2600.00"),
            currency="USD",
            price_unit="USD/dmt",
            benchmark_id="LME-CU-M+1",
            pricing_date=date(2026, 7, 20),
        ),
        final_fx=ProvisionalFxSnapshot(
            stage=ProvisionalStage.FINAL,
            invoice_currency="USD",
            settlement_currency="EUR",
            fx_rate=Decimal("0.92"),
            fx_reference_id="ECB-FINAL",
            fx_date=date(2026, 7, 20),
        ),
        rounding_rule=rounding,
        recorded_at=t_final,
    )
    # Final USD = 1010 * (2600 - 20) = 2,605,800 USD -> @ 0.92 EUR/USD = 2,397,336.00 EUR
    # True-up = 2,397,336.00 - 1,984,500.00 = +412,836.00 EUR (buyer pays seller)
    assert true_up.final_record.final_value == Decimal("2397336.00")
    assert true_up.true_up_value == Decimal("412836.00")
    assert true_up.settlement_result.event is SettlementEvent.TRUE_UP
    assert true_up.settlement_result.cash_obligations[0].amount == Decimal("412836.00")
    assert true_up.settlement_result.cash_obligations[0].payer_id == "smelter"
    assert true_up.settlement_result.cash_obligations[0].receiver_id == "miner"

    # Original provisional record is preserved UNCHANGED (never overwritten!)
    assert true_up.provisional_record is prov_record
    assert prov_record.provisional_value == Decimal("1984500.00")
    assert prov_record.provisional_quantity.quantity == Decimal("1000")
    assert prov_record.provisional_price.price == Decimal("2500.00")
    with pytest.raises(FrozenInstanceError):
        prov_record.provisional_date = date(2026, 7, 25)

    # Point-in-time historical valuation before vs. after finalisation
    before = historical_settlement_as_of(true_up, datetime(2026, 7, 1, 0, 0, tzinfo=UTC))
    after = historical_settlement_as_of(true_up, datetime(2026, 7, 20, 15, 0, tzinfo=UTC))
    assert before is prov_record
    assert isinstance(before, ProvisionalSettlementRecord)
    assert after is true_up
    assert isinstance(after, TrueUpSettlementRecord)


def test_negative_true_up_flips_direction_to_seller_refund():
    conv = SettlementConvention(
        convention_id="CRUDE-PROV",
        version="1",
        method=SettlementMethod.PHYSICAL,
        allow_provisional=True,
    )
    prov = create_provisional_settlement(
        conv,
        record_id="PROV-OIL-1",
        invoice_id="INV-P-1",
        contract_id="CARGO-1",
        seller_id="seller",
        buyer_id="buyer",
        due_date=date(2026, 6, 15),
        provisional_quantity=QuantitySnapshot(ProvisionalStage.PROVISIONAL, Decimal("10000"), "bbl"),
        provisional_price=PriceSnapshot(ProvisionalStage.PROVISIONAL, Decimal("80.00"), "USD"),
    )
    true_up = finalise_provisional_settlement(
        prov,
        conv,
        final_record_id="FIN-OIL-1",
        final_invoice_id="INV-F-1",
        due_date=date(2026, 7, 5),
        final_quantity=QuantitySnapshot(ProvisionalStage.FINAL, Decimal("9800"), "bbl"),
        final_price=PriceSnapshot(ProvisionalStage.FINAL, Decimal("75.00"), "USD"),
    )
    # 9800 * 75 = 735,000 vs 800,000 => true-up = -65,000 -> seller refunds buyer
    assert true_up.true_up_value == Decimal("-65000.00")
    ob = true_up.settlement_result.cash_obligations[0]
    assert ob.amount == Decimal("65000.00")
    assert ob.payer_id == "seller"
    assert ob.receiver_id == "buyer"


def test_rejects_provisional_when_disallowed_or_mismatched_stage():
    no_prov = SettlementConvention("STRICT", "1", SettlementMethod.PHYSICAL, allow_provisional=False)
    with pytest.raises(ValueError, match="does not permit provisional"):
        create_provisional_settlement(
            no_prov,
            record_id="P1",
            invoice_id="I1",
            contract_id="C1",
            seller_id="s",
            buyer_id="b",
            due_date=date(2026, 6, 1),
            provisional_quantity=QuantitySnapshot(ProvisionalStage.PROVISIONAL, Decimal("10"), "mt"),
            provisional_price=PriceSnapshot(ProvisionalStage.PROVISIONAL, Decimal("100"), "USD"),
        )

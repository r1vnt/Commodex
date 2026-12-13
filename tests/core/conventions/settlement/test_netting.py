from datetime import date
from decimal import Decimal

import pytest

from commodex.core.conventions import settlement
from commodex.core.conventions.settlement import (
    CashObligation,
    CrossCurrencyNettingRule,
    LegalEnforceabilityAssumption,
    NettingConvention,
    NettingDimension,
    NettingEntry,
    NettingMode,
    PhysicalObligation,
    PhysicalQuantityConversionRule,
    SettlementPeriod,
    check_netting_eligibility,
    net_obligations,
    netting,
)


@pytest.mark.parametrize("name", netting.__all__)
def test_public_exports(name):
    assert name in settlement.__all__
    assert getattr(settlement, name) is getattr(netting, name)


def _cash_ob(
    ob_id: str,
    payer: str,
    receiver: str,
    amount: Decimal,
    *,
    currency: str = "USD",
    due: date = date(2026, 6, 15),
) -> CashObligation:
    return CashObligation(
        obligation_id=ob_id,
        contract_id=f"C-{ob_id}",
        payer_id=payer,
        receiver_id=receiver,
        due_date=due,
        convention_id="CASH-CONV",
        reference_version="1",
        amount=amount,
        currency=currency,
    )


def _phys_ob(
    ob_id: str,
    payer: str,
    receiver: str,
    qty: Decimal,
    *,
    unit: str = "MWh",
    commodity: str = "POWER-DE",
    location: str = "AMPRION",
    period: SettlementPeriod = SettlementPeriod(date(2026, 7, 1), date(2026, 8, 1)),
    due: date = date(2026, 7, 1),
) -> PhysicalObligation:
    return PhysicalObligation(
        obligation_id=ob_id,
        contract_id=f"P-{ob_id}",
        payer_id=payer,
        receiver_id=receiver,
        due_date=due,
        convention_id="PHYS-CONV",
        reference_version="1",
        quantity=qty,
        quantity_unit=unit,
        commodity_id=commodity,
        delivery_location=location,
        delivery_period=period,
    )


def test_never_auto_nets_without_contractual_permission_and_legal_assumption():
    # Two directly offsetting cash obligations: A->B $1000 and B->A $600
    e1 = NettingEntry(
        _cash_ob("1", "A", "B", Decimal("1000")),
        legal_agreement_id="ISDA-1",
        netting_set_id="NS-1",
        contractually_permitted=False,  # NOT permitted!
    )
    e2 = NettingEntry(
        _cash_ob("2", "B", "A", Decimal("600")),
        legal_agreement_id="ISDA-1",
        netting_set_id="NS-1",
        contractually_permitted=True,
    )

    # 1. Default convention has mode=GROSS, permission=False, legal=NOT_ASSUMED -> stays gross
    default_conv = NettingConvention("NET-1", "1")
    res_default = net_obligations(default_conv, [e1, e2])
    assert res_default.net_count == 2
    assert all(not g.netted for g in res_default.groups)

    # 2. Even with NET_CASH + contractual_permission=True, missing legal assumption blocks netting!
    no_legal_conv = NettingConvention(
        "NET-2",
        "1",
        mode=NettingMode.NET_CASH,
        contractual_permission=True,
        legal_enforceability_assumption=LegalEnforceabilityAssumption.NOT_ASSUMED,
    )
    res_no_legal = net_obligations(no_legal_conv, [e1, e2])
    assert res_no_legal.net_count == 2
    with pytest.raises(ValueError, match="not_assumed"):
        net_obligations(no_legal_conv, [e1, e2], strict=True)

    # 3. With ASSUMED_ENFORCEABLE, obligation e1 still lacks contractually_permitted=True -> stays gross!
    legal_conv = NettingConvention(
        "NET-3",
        "1",
        mode=NettingMode.NET_CASH,
        contractual_permission=True,
        legal_enforceability_assumption=LegalEnforceabilityAssumption.ASSUMED_ENFORCEABLE,
        enforceability_source="External Legal Opinion 2026-01",
    )
    res_unpermitted = net_obligations(legal_conv, [e1, e2])
    assert res_unpermitted.net_count == 2
    assert all(not g.netted for g in res_unpermitted.groups)


def test_eligible_same_currency_and_cross_currency_cash_netting():
    conv = NettingConvention(
        "ISDA-NET-USD",
        "1",
        mode=NettingMode.NET_CASH,
        contractual_permission=True,
        legal_enforceability_assumption=LegalEnforceabilityAssumption.ASSUMED_ENFORCEABLE,
        cash_decimal_places=2,
    )
    entries = [
        NettingEntry(
            _cash_ob("1", "A", "B", Decimal("1000.00")),
            legal_agreement_id="ISDA-1",
            netting_set_id="NS-1",
            clearing_arrangement_id="BILATERAL",
            contractually_permitted=True,
        ),
        NettingEntry(
            _cash_ob("2", "B", "A", Decimal("650.25")),
            legal_agreement_id="ISDA-1",
            netting_set_id="NS-1",
            clearing_arrangement_id="BILATERAL",
            contractually_permitted=True,
        ),
    ]
    res = net_obligations(conv, entries)
    assert res.gross_count == 2
    assert res.net_count == 1
    assert res.cash_obligations[0].payer_id == "A"
    assert res.cash_obligations[0].receiver_id == "B"
    assert res.cash_obligations[0].amount == Decimal("349.75")

    # Cross-currency netting with explicit FX rule: A->B USD 1000 vs B->A EUR 500 @ 1.10 = USD 550 -> A->B USD 450
    ccy_rule = CrossCurrencyNettingRule(
        settlement_currency="USD",
        fx_rates={"EUR": Decimal("1.10")},
        decimal_places=2,
        fx_reference_id="WMR-4PM",
    )
    xc_conv = NettingConvention(
        "ISDA-NET-XC",
        "1",
        mode=NettingMode.NET_CASH,
        contractual_permission=True,
        legal_enforceability_assumption=LegalEnforceabilityAssumption.ASSUMED_ENFORCEABLE,
        require_same_currency=False,
        allow_cross_currency_netting=True,
        cross_currency_rule=ccy_rule,
    )
    xc_entries = [
        entries[0],
        NettingEntry(
            _cash_ob("3", "B", "A", Decimal("500.00"), currency="EUR"),
            legal_agreement_id="ISDA-1",
            netting_set_id="NS-1",
            clearing_arrangement_id="BILATERAL",
            contractually_permitted=True,
        ),
    ]
    xc_res = net_obligations(xc_conv, xc_entries)
    assert xc_res.net_count == 1
    assert xc_res.cash_obligations[0].currency == "USD"
    assert xc_res.cash_obligations[0].amount == Decimal("450.00")


def test_physical_quantity_netting_with_unit_conversion_and_dimension_guards():
    # Physical netting requires explicit allow_physical_quantity_netting=True
    with pytest.raises(ValueError, match="allow_physical_quantity_netting=True"):
        NettingConvention(
            "BAD-PHYS-NET",
            "1",
            mode=NettingMode.NET_PHYSICAL,
            contractual_permission=True,
            legal_enforceability_assumption=LegalEnforceabilityAssumption.ASSUMED_ENFORCEABLE,
        )

    unit_rule = PhysicalQuantityConversionRule(
        target_unit="MWh",
        unit_factors={"kWh": Decimal("0.001")},
        decimal_places=3,
        conversion_reference="SI-ENERGY",
    )
    phys_conv = NettingConvention(
        "EFET-POWER-NET",
        "1",
        mode=NettingMode.NET_PHYSICAL,
        contractual_permission=True,
        legal_enforceability_assumption=LegalEnforceabilityAssumption.ASSUMED_ENFORCEABLE,
        allow_physical_quantity_netting=True,
        physical_conversion_rule=unit_rule,
        require_same_product=True,
    )

    # A->B 100 MWh and B->A 25,000 kWh (= 25 MWh) -> net A->B 75.000 MWh
    p1 = NettingEntry(
        _phys_ob("p1", "A", "B", Decimal("100"), unit="MWh"),
        legal_agreement_id="EFET-1",
        netting_set_id="NS-DE",
        product_id="DE-BASE-JUL26",
        clearing_arrangement_id="BILATERAL",
        contractually_permitted=True,
    )
    p2 = NettingEntry(
        _phys_ob("p2", "B", "A", Decimal("25000"), unit="kWh"),
        legal_agreement_id="EFET-1",
        netting_set_id="NS-DE",
        product_id="DE-BASE-JUL26",
        clearing_arrangement_id="BILATERAL",
        contractually_permitted=True,
    )
    res = net_obligations(phys_conv, [p1, p2])
    assert res.net_count == 1
    assert res.physical_obligations[0].quantity == Decimal("75.000")
    assert res.physical_obligations[0].quantity_unit == "MWh"
    assert res.physical_obligations[0].payer_id == "A"

    # Different delivery location or product blocks eligibility
    p_diff_loc = NettingEntry(
        _phys_ob("p3", "B", "A", Decimal("50"), location="TENNET"),
        legal_agreement_id="EFET-1",
        netting_set_id="NS-DE",
        product_id="DE-BASE-JUL26",
        clearing_arrangement_id="BILATERAL",
        contractually_permitted=True,
    )
    dec = check_netting_eligibility(phys_conv, [p1, p_diff_loc])
    assert dec.eligible is False
    assert NettingDimension.DELIVERY_LOCATION in dec.failed_dimensions

    # Exact offset nets to zero (no residual obligation emitted by default)
    p_exact_offset = NettingEntry(
        _phys_ob("p4", "B", "A", Decimal("100"), unit="MWh"),
        legal_agreement_id="EFET-1",
        netting_set_id="NS-DE",
        product_id="DE-BASE-JUL26",
        clearing_arrangement_id="BILATERAL",
        contractually_permitted=True,
    )
    res_zero = net_obligations(phys_conv, [p1, p_exact_offset])
    assert res_zero.net_count == 0
    assert res_zero.groups[0].netted is True

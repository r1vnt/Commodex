from datetime import date
from decimal import Decimal

import pytest

from commodex.core.conventions import settlement
from commodex.core.conventions.settlement import (
    CashObligation,
    HybridArrangement,
    HybridObligationType,
    HybridSettlementConvention,
    HybridSettlementLeg,
    LegSettlementAllocation,
    PhysicalObligation,
    SettlementAdjustment,
    SettlementElection,
    SettlementEvent,
    SettlementMethod,
    SettlementPeriod,
    default_hybrid_convention,
    evaluate_hybrid_settlement,
    group_obligations_by_commodity,
    group_obligations_by_currency,
    hybrid,
)


@pytest.mark.parametrize("name", hybrid.__all__)
def test_public_exports(name):
    assert name in settlement.__all__
    assert getattr(settlement, name) is getattr(hybrid, name)


def _phys(
    ob_id: str,
    *,
    commodity: str = "WTI",
    qty: Decimal = Decimal("1000"),
    unit: str = "bbl",
    conv_id: str = "HYB",
) -> PhysicalObligation:
    return PhysicalObligation(
        obligation_id=ob_id,
        contract_id="C-1",
        payer_id="seller",
        receiver_id="buyer",
        due_date=date(2026, 6, 1),
        convention_id=conv_id,
        reference_version="1",
        quantity=qty,
        quantity_unit=unit,
        commodity_id=commodity,
        delivery_location="CUSHING",
        delivery_period=SettlementPeriod(date(2026, 6, 1), date(2026, 7, 1)),
    )


def _cash(
    ob_id: str,
    *,
    amount: Decimal = Decimal("75000.00"),
    currency: str = "USD",
    conv_id: str = "HYB",
) -> CashObligation:
    return CashObligation(
        obligation_id=ob_id,
        contract_id="C-1",
        payer_id="buyer",
        receiver_id="seller",
        due_date=date(2026, 6, 5),
        convention_id=conv_id,
        reference_version="1",
        amount=amount,
        currency=currency,
    )


def test_all_six_hybrid_arrangements_exist():
    expected = (
        "PHYSICAL_DELIVERY",
        "QUALITY_ADJUSTMENT",
        "QUANTITY_IMBALANCE",
        "PROVISIONAL_PRICING",
        "OPTIONAL_SETTLEMENT",
        "MULTI_LEG_SETTLEMENT",
    )
    assert tuple(a.name for a in HybridArrangement) == expected


def test_physical_delivery_quality_adjustment_and_quantity_imbalance():
    # 1. Physical delivery: commodity delivery + invoice payment
    pd_conv = default_hybrid_convention(HybridArrangement.PHYSICAL_DELIVERY)
    res_pd = evaluate_hybrid_settlement(
        pd_conv,
        settlement_date=date(2026, 6, 5),
        allocations=[
            LegSettlementAllocation("commodity_delivery", [_phys("p-1", conv_id=pd_conv.convention_id)]),
            LegSettlementAllocation("invoice_payment", [_cash("c-1", conv_id=pd_conv.convention_id)]),
        ],
    )
    assert len(res_pd.obligations) == 2
    assert len(res_pd.physical_obligations) == 1
    assert len(res_pd.cash_obligations) == 1
    assert res_pd.metadata["arrangement"] == "physical_delivery"

    # 2. Quality adjustment: commodity delivery + quality price adjustment (+ optional adjustment record)
    qa_conv = default_hybrid_convention(HybridArrangement.QUALITY_ADJUSTMENT)
    qual_adj = SettlementAdjustment(
        adjustment_id="qa-1",
        adjustment_type="quality",
        amount=Decimal("-350.00"),
        currency="USD",
        reason="High sulfur discount",
    )
    res_qa = evaluate_hybrid_settlement(
        qa_conv,
        settlement_date=date(2026, 6, 5),
        allocations=[
            LegSettlementAllocation("commodity_delivery", [_phys("p-2", conv_id=qa_conv.convention_id)]),
            LegSettlementAllocation(
                "quality_price_adjustment",
                [_cash("c-2", amount=Decimal("350.00"), conv_id=qa_conv.convention_id)],
                adjustments=[qual_adj],
            ),
        ],
    )
    assert res_qa.adjustments == (qual_adj,)
    assert res_qa.metadata["total_obligation_count"] == 2

    # 3. Quantity imbalance: delivered quantity + imbalance payment
    qi_conv = default_hybrid_convention(HybridArrangement.QUANTITY_IMBALANCE)
    res_qi = evaluate_hybrid_settlement(
        qi_conv,
        settlement_date=date(2026, 6, 5),
        allocations=[
            LegSettlementAllocation("delivered_quantity", [_phys("p-3", qty=Decimal("980"), conv_id=qi_conv.convention_id)]),
            LegSettlementAllocation("imbalance_payment", [_cash("c-3", amount=Decimal("1500.00"), conv_id=qi_conv.convention_id)]),
        ],
    )
    assert res_qi.physical_obligations[0].quantity == Decimal("980")
    assert res_qi.cash_obligations[0].amount == Decimal("1500.00")


def test_provisional_pricing_arrangement():
    conv = default_hybrid_convention(HybridArrangement.PROVISIONAL_PRICING)
    assert conv.allow_provisional is True

    # Provisional stage: physical transfer + provisional payment
    prov_res = evaluate_hybrid_settlement(
        conv,
        settlement_date=date(2026, 6, 5),
        event=SettlementEvent.PROVISIONAL_SETTLEMENT,
        is_provisional=True,
        allocations=[
            LegSettlementAllocation("physical_transfer", [_phys("p-1", conv_id=conv.convention_id)]),
            LegSettlementAllocation("provisional_payment", [_cash("c-prov", amount=Decimal("60000"), conv_id=conv.convention_id)]),
        ],
    )
    assert prov_res.is_provisional is True
    assert len(prov_res.obligations) == 2

    # Complete with final true-up payment as well
    full_res = evaluate_hybrid_settlement(
        conv,
        settlement_date=date(2026, 6, 25),
        event=SettlementEvent.FINAL_SETTLEMENT,
        allocations=[
            LegSettlementAllocation("physical_transfer", [_phys("p-1", conv_id=conv.convention_id)]),
            LegSettlementAllocation("provisional_payment", [_cash("c-prov", amount=Decimal("60000"), conv_id=conv.convention_id)]),
            LegSettlementAllocation("final_payment", [_cash("c-final", amount=Decimal("12500"), conv_id=conv.convention_id)]),
        ],
    )
    assert len(full_res.obligations) == 3
    assert len(full_res.cash_obligations) == 2
    assert len(full_res.physical_obligations) == 1


def test_optional_settlement_election_and_deadline():
    conv = default_hybrid_convention(
        HybridArrangement.OPTIONAL_SETTLEMENT,
        election_deadline=date(2026, 5, 25),
    )

    # Missing election rejected
    with pytest.raises(ValueError, match="SettlementElection"):
        evaluate_hybrid_settlement(
            conv,
            settlement_date=date(2026, 6, 1),
            allocations=[LegSettlementAllocation("elected_discharge", [_cash("c-1", conv_id=conv.convention_id)])],
        )

    # Late election rejected
    late = SettlementElection(
        election_id="el-late",
        contract_id="C-1",
        electing_party_id="buyer",
        elected_method=SettlementMethod.CASH,
        election_date=date(2026, 5, 26),
    )
    with pytest.raises(ValueError, match="exceeds deadline"):
        evaluate_hybrid_settlement(
            conv,
            settlement_date=date(2026, 6, 1),
            election=late,
            allocations=[LegSettlementAllocation("elected_discharge", [_cash("c-1", conv_id=conv.convention_id)])],
        )

    # Elected cash cannot be fulfilled by physical obligation
    cash_election = SettlementElection(
        election_id="el-cash",
        contract_id="C-1",
        electing_party_id="buyer",
        elected_method=SettlementMethod.CASH,
        election_date=date(2026, 5, 20),
    )
    with pytest.raises(ValueError, match="only CashObligation"):
        evaluate_hybrid_settlement(
            conv,
            settlement_date=date(2026, 6, 1),
            election=cash_election,
            allocations=[LegSettlementAllocation("elected_discharge", [_phys("p-1", conv_id=conv.convention_id)])],
        )

    # Valid physical election fulfilled by physical obligation
    phys_election = SettlementElection(
        election_id="el-phys",
        contract_id="C-1",
        electing_party_id="buyer",
        elected_method=SettlementMethod.PHYSICAL,
        election_date=date(2026, 5, 20),
    )
    res_phys = evaluate_hybrid_settlement(
        conv,
        settlement_date=date(2026, 6, 1),
        election=phys_election,
        allocations=[LegSettlementAllocation("elected_discharge", [_phys("p-1", conv_id=conv.convention_id)])],
    )
    assert res_phys.method is SettlementMethod.PHYSICAL
    assert res_phys.election is phys_election
    assert len(res_phys.physical_obligations) == 1


def test_multi_leg_settlement_and_grouping_helpers():
    conv = default_hybrid_convention(HybridArrangement.MULTI_LEG_SETTLEMENT)
    p_wti = _phys("p-wti", commodity="WTI", qty=Decimal("1000"), conv_id=conv.convention_id)
    p_gas = _phys("p-gas", commodity="NAT-GAS", qty=Decimal("10000"), unit="MMBtu", conv_id=conv.convention_id)
    c_usd = _cash("c-usd", amount=Decimal("75000"), currency="USD", conv_id=conv.convention_id)
    c_eur = _cash("c-eur", amount=Decimal("12000"), currency="EUR", conv_id=conv.convention_id)

    res = evaluate_hybrid_settlement(
        conv,
        settlement_date=date(2026, 6, 5),
        allocations=[
            LegSettlementAllocation("physical_legs", [p_wti, p_gas]),
            LegSettlementAllocation("cash_legs", [c_usd, c_eur]),
        ],
    )
    assert len(res.obligations) == 4
    by_ccy = group_obligations_by_currency(res)
    assert set(by_ccy) == {"USD", "EUR"}
    assert by_ccy["USD"] == (c_usd,)
    assert by_ccy["EUR"] == (c_eur,)

    by_comm = group_obligations_by_commodity(res)
    assert set(by_comm) == {"WTI", "NAT-GAS"}
    assert by_comm["WTI"] == (p_wti,)
    assert by_comm["NAT-GAS"] == (p_gas,)

    projected = conv.to_settlement_convention()
    assert projected.parameters["hybrid_arrangement"] == "multi_leg_settlement"
    assert projected.parameters["leg_ids"] == ("physical_legs", "cash_legs")


def test_hybrid_validation_rejects_mismatched_missing_or_duplicate_obligations():
    conv = HybridSettlementConvention(
        convention_id="CUSTOM-HYB",
        version="1",
        arrangement=HybridArrangement.MULTI_LEG_SETTLEMENT,
        legs=(
            HybridSettlementLeg("phys", HybridObligationType.PHYSICAL),
            HybridSettlementLeg("cash", HybridObligationType.CASH),
        ),
    )

    with pytest.raises(ValueError, match="Missing required hybrid settlement legs"):
        evaluate_hybrid_settlement(
            conv,
            settlement_date=date(2026, 6, 5),
            allocations=[LegSettlementAllocation("phys", [_phys("p-1")])],
        )

    with pytest.raises(ValueError, match="only CashObligation"):
        evaluate_hybrid_settlement(
            conv,
            settlement_date=date(2026, 6, 5),
            allocations=[
                LegSettlementAllocation("phys", [_phys("p-1")]),
                LegSettlementAllocation("cash", [_phys("p-2")]),
            ],
        )

    with pytest.raises(ValueError, match="Duplicate obligation_id"):
        evaluate_hybrid_settlement(
            conv,
            settlement_date=date(2026, 6, 5),
            allocations=[
                LegSettlementAllocation("phys", [_phys("dup-1")]),
                LegSettlementAllocation("cash", [_cash("dup-1")]),
            ],
        )

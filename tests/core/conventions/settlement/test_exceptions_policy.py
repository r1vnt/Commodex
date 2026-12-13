from datetime import date
from decimal import Decimal

import pytest

from commodex.core.conventions import settlement
from commodex.core.conventions.settlement import (
    CashObligation,
    DisruptionEvent,
    DisruptionOutcomeStatus,
    DisruptionResponseAction,
    DisruptionRule,
    SettlementAdjustment,
    SettlementDisruptionType,
    SettlementExceptionsPolicy,
    apply_exceptions_policy,
    default_settlement_exceptions_policy,
    exceptions_policy,
)


@pytest.mark.parametrize("name", exceptions_policy.__all__)
def test_public_exports(name):
    assert name in settlement.__all__
    assert getattr(settlement, name) is getattr(exceptions_policy, name)


def test_all_twelve_disruption_types_exist():
    expected = (
        "MISSING_BENCHMARK",
        "BENCHMARK_DISCONTINUED",
        "EXCHANGE_CLOSURE",
        "MISSING_FX",
        "QUANTITY_UNAVAILABLE",
        "QUALITY_UNAVAILABLE",
        "DELIVERY_SHORTFALL",
        "DELIVERY_EXCESS",
        "FORCE_MAJEURE",
        "SETTLEMENT_DISPUTE",
        "FAILED_PAYMENT",
        "FAILED_DELIVERY",
    )
    assert tuple(d.name for d in SettlementDisruptionType) == expected


def test_default_policy_handles_all_twelve_disruptions():
    policy = default_settlement_exceptions_policy(
        calendar_id="NYMEX",
        fallback_benchmark_id="BRENT-FB",
        substitute_benchmark_id="BRENT-SUB",
        fallback_fx_reference="WMR-FALLBACK",
    )

    # 1. Missing benchmark -> fallback (requires authorisation)
    mb = apply_exceptions_policy(
        policy,
        DisruptionEvent("e1", "C-1", SettlementDisruptionType.MISSING_BENCHMARK, date(2026, 6, 1), authorised_by_contract=True),
    )
    assert mb.status is DisruptionOutcomeStatus.FALLBACK_APPLIED
    assert mb.substitute_reference == "BRENT-FB"

    # 2. Benchmark discontinued -> substitute
    bd = apply_exceptions_policy(
        policy,
        DisruptionEvent("e2", "C-1", SettlementDisruptionType.BENCHMARK_DISCONTINUED, date(2026, 6, 1), authorised_by_contract=True),
    )
    assert bd.status is DisruptionOutcomeStatus.BENCHMARK_SUBSTITUTED
    assert bd.substitute_reference == "BRENT-SUB"

    # 3. Exchange closure -> calendar adjustment
    ec = apply_exceptions_policy(
        policy,
        DisruptionEvent("e3", "C-1", SettlementDisruptionType.EXCHANGE_CLOSURE, date(2026, 6, 1), adjusted_date=date(2026, 6, 2)),
    )
    assert ec.status is DisruptionOutcomeStatus.DATE_ADJUSTED
    assert ec.adjusted_date == date(2026, 6, 2)

    # 4. Missing FX -> fallback
    fx = apply_exceptions_policy(
        policy,
        DisruptionEvent("e4", "C-1", SettlementDisruptionType.MISSING_FX, date(2026, 6, 1), authorised_by_contract=True),
    )
    assert fx.status is DisruptionOutcomeStatus.FALLBACK_APPLIED
    assert fx.substitute_reference == "WMR-FALLBACK"

    # 5 & 6. Quantity / quality unavailable -> provisional
    qu = apply_exceptions_policy(
        policy,
        DisruptionEvent("e5", "C-1", SettlementDisruptionType.QUANTITY_UNAVAILABLE, date(2026, 6, 1)),
    )
    assert qu.status is DisruptionOutcomeStatus.PROVISIONAL

    ql = apply_exceptions_policy(
        policy,
        DisruptionEvent("e6", "C-1", SettlementDisruptionType.QUALITY_UNAVAILABLE, date(2026, 6, 1), authorised_by_contract=True),
    )
    assert ql.status is DisruptionOutcomeStatus.PROVISIONAL

    # 7. Delivery shortfall -> produces contractual shortfall obligation
    shortfall_ob = CashObligation(
        obligation_id="sf-1",
        contract_id="C-1",
        payer_id="seller",
        receiver_id="buyer",
        due_date=date(2026, 6, 5),
        convention_id="CONV",
        reference_version="1",
        amount=Decimal("5000.00"),
        currency="USD",
    )
    sf = apply_exceptions_policy(
        policy,
        DisruptionEvent(
            "e7",
            "C-1",
            SettlementDisruptionType.DELIVERY_SHORTFALL,
            date(2026, 6, 1),
            contracted_quantity=Decimal("1000"),
            delivered_quantity=Decimal("900"),
            shortfall_obligation=shortfall_ob,
        ),
    )
    assert sf.status is DisruptionOutcomeStatus.SHORTFALL_OBLIGATION_CREATED
    assert sf.variance_quantity == Decimal("100")
    assert sf.resulting_obligations == (shortfall_ob,)

    # 8. Delivery excess -> within tolerance vs. outside tolerance with adjustment
    ex_ok = apply_exceptions_policy(
        policy,
        DisruptionEvent(
            "e8a",
            "C-1",
            SettlementDisruptionType.DELIVERY_EXCESS,
            date(2026, 6, 1),
            contracted_quantity=Decimal("1000"),
            delivered_quantity=Decimal("1030"),
        ),
    )
    assert ex_ok.within_tolerance is True
    assert ex_ok.requires_manual_resolution is False

    ex_adj = SettlementAdjustment(
        adjustment_id="ex-adj-1",
        adjustment_type="excess_delivery",
        amount=Decimal("8000.00"),
        currency="USD",
    )
    ex_over = apply_exceptions_policy(
        policy,
        DisruptionEvent(
            "e8b",
            "C-1",
            SettlementDisruptionType.DELIVERY_EXCESS,
            date(2026, 6, 1),
            contracted_quantity=Decimal("1000"),
            delivered_quantity=Decimal("1100"),
            excess_adjustment=ex_adj,
        ),
    )
    assert ex_over.within_tolerance is False
    assert ex_over.resulting_adjustments == (ex_adj,)

    # 9-12. Force majeure, disputes, failed payment, failed delivery -> NEVER auto-resolved!
    fm = apply_exceptions_policy(
        policy,
        DisruptionEvent("e9", "C-1", SettlementDisruptionType.FORCE_MAJEURE, date(2026, 6, 1), affected_obligation_ids=("ob-1",)),
    )
    assert fm.status is DisruptionOutcomeStatus.REQUIRES_CONTRACTUAL_RESOLUTION
    assert fm.auto_resolved is False
    assert fm.requires_manual_resolution is True
    assert fm.flagged_obligation_ids == ("ob-1",)

    disp = apply_exceptions_policy(
        policy,
        DisruptionEvent("e10", "C-1", SettlementDisruptionType.SETTLEMENT_DISPUTE, date(2026, 6, 1), affected_obligation_ids=("ob-2",)),
    )
    assert disp.status is DisruptionOutcomeStatus.FLAGGED_FOR_REVIEW
    assert disp.auto_resolved is False
    assert disp.flagged_obligation_ids == ("ob-2",)

    fp = apply_exceptions_policy(
        policy,
        DisruptionEvent("e11", "C-1", SettlementDisruptionType.FAILED_PAYMENT, date(2026, 6, 1), affected_obligation_ids=("ob-3",)),
    )
    assert fp.status is DisruptionOutcomeStatus.FAILED_PAYMENT
    assert fp.auto_resolved is False
    assert fp.requires_manual_resolution is True

    fd = apply_exceptions_policy(
        policy,
        DisruptionEvent("e12", "C-1", SettlementDisruptionType.FAILED_DELIVERY, date(2026, 6, 1), affected_obligation_ids=("ob-4",)),
    )
    assert fd.status is DisruptionOutcomeStatus.FAILED_DELIVERY
    assert fd.auto_resolved is False
    assert fd.requires_manual_resolution is True


def test_never_auto_resolves_disputes_force_majeure_defaults_or_unconfigured_rules():
    # Attempting to configure an auto-resolution action for force majeure / disputes / defaults fails
    with pytest.raises(ValueError, match="not permitted"):
        DisruptionRule(SettlementDisruptionType.FORCE_MAJEURE, DisruptionResponseAction.USE_FALLBACK, fallback_reference="X")
    with pytest.raises(ValueError, match="not permitted"):
        DisruptionRule(SettlementDisruptionType.SETTLEMENT_DISPUTE, DisruptionResponseAction.PROVISIONAL_CALCULATION)
    with pytest.raises(ValueError, match="not permitted"):
        DisruptionRule(SettlementDisruptionType.FAILED_PAYMENT, DisruptionResponseAction.DEFER)

    # Policy without an explicit rule refuses to guess
    empty_policy = SettlementExceptionsPolicy(policy_id="EMPTY")
    with pytest.raises(ValueError, match="No explicit contractual rule"):
        apply_exceptions_policy(
            empty_policy,
            DisruptionEvent("e1", "C-1", SettlementDisruptionType.MISSING_BENCHMARK, date(2026, 6, 1)),
        )

    # Missing contractual authorisation fails explicitly
    policy = default_settlement_exceptions_policy()
    with pytest.raises(ValueError, match="requires explicit contractual authorisation"):
        apply_exceptions_policy(
            policy,
            DisruptionEvent("e2", "C-1", SettlementDisruptionType.QUALITY_UNAVAILABLE, date(2026, 6, 1), authorised_by_contract=False),
        )

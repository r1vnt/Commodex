from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from commodex.core.calendar.types import DateRange, DeliveryPeriod
from commodex.core.conventions import (
    ConventionContext,
    ConventionId,
    ConventionMetadata,
    ConventionReference,
    ConventionVersion,
    EffectivePeriod,
    RoundingMode,
    settlement,
)
from commodex.core.conventions.settlement import (
    CashObligation,
    PhysicalObligation,
    SettlementAdjustment,
    SettlementContext,
    SettlementConvention,
    SettlementCurrencyRule,
    SettlementElection,
    SettlementEvent,
    SettlementInstruction,
    SettlementMethod,
    SettlementObligation,
    SettlementPeriod,
    SettlementPriceRule,
    SettlementQuantityRule,
    SettlementReference,
    SettlementResult,
    types,
)


@pytest.mark.parametrize("name", types.__all__)
def test_public_exports(name):
    assert name in settlement.__all__
    assert getattr(settlement, name) is getattr(types, name)


def test_settlement_reference_and_period():
    ref = SettlementReference(" CME-WTI-FINAL ", " 2026.1 ")
    assert isinstance(ref.convention_id, ConventionId)
    assert isinstance(ref.version, ConventionVersion)
    assert ref.to_convention_reference() == ConventionReference("CME-WTI-FINAL", "2026.1")

    period = SettlementPeriod(date(2026, 5, 1), date(2026, 6, 1), calendar_id="NYMEX", label="May26")
    assert period.contains(date(2026, 5, 1))
    assert period.contains(date(2026, 5, 31))
    assert not period.contains(date(2026, 6, 1))
    assert period.to_date_range() == DateRange(date(2026, 5, 1), date(2026, 6, 1))

    with pytest.raises(ValueError, match="follow start"):
        SettlementPeriod(date(2026, 5, 1), date(2026, 5, 1))
    with pytest.raises(TypeError):
        SettlementPeriod(datetime(2026, 5, 1), date(2026, 6, 1))


def test_rules_and_convention_immutability():
    params = {"window": [1, 2]}
    price_rule = SettlementPriceRule(
        rule_type="averaging",
        benchmark_id="PLATTS-DATED-BRENT",
        price_unit="USD/bbl",
        currency="USD",
        calendar_id="LONDON",
        rounding_mode="half_even",
        decimal_places=3,
        parameters=params,
    )
    params["window"].append(3)
    assert price_rule.rounding_mode is RoundingMode.HALF_EVEN
    assert price_rule.parameters["window"] == (1, 2)

    qty_rule = SettlementQuantityRule(
        quantity_unit="bbl",
        basis="outturn",
        contract_size=1000,
        rounding_mode=RoundingMode.HALF_UP,
        decimal_places=0,
    )
    assert qty_rule.contract_size == Decimal("1000")

    ccy_rule = SettlementCurrencyRule(
        settlement_currency="USD",
        quote_currency="EUR",
        fx_benchmark_id="WMR-4PM",
        fx_fixing_offset_days=-2,
        rounding_mode="half_up",
        decimal_places=2,
    )
    assert ccy_rule.fx_fixing_offset_days == -2

    convention = SettlementConvention(
        convention_id="BRENT-CASH-FINAL",
        version="1.0",
        method="cash",
        event="final_settlement",
        price_rule=price_rule,
        quantity_rule=qty_rule,
        currency_rule=ccy_rule,
        calendar_id="ICE-EUROPE",
        settlement_lag_days=2,
        allow_netting=True,
        allow_provisional=True,
        effective_period=EffectivePeriod(start=date(2026, 1, 1)),
        metadata=ConventionMetadata("Brent cash final settlement"),
    )
    assert convention.method is SettlementMethod.CASH
    assert convention.event is SettlementEvent.FINAL_SETTLEMENT
    assert convention.reference == SettlementReference("BRENT-CASH-FINAL", "1.0")

    with pytest.raises(FrozenInstanceError):
        convention.settlement_lag_days = 3


def test_cash_and_physical_obligations_are_distinct_typed_objects():
    with pytest.raises(TypeError):
        SettlementObligation(
            obligation_id="ob-0",
            contract_id="c-1",
            payer_id="party-a",
            receiver_id="party-b",
            due_date=date(2026, 6, 2),
            convention_id="CONV",
            reference_version="1",
        )

    cash = CashObligation(
        obligation_id="cash-1",
        contract_id="CLM26",
        payer_id="buyer-1",
        receiver_id="clearing-1",
        due_date=date(2026, 5, 22),
        convention_id="NYMEX-CL-DAILY",
        reference_version="2026.1",
        amount=Decimal("12500.50"),
        currency="USD",
    )
    assert isinstance(cash, SettlementObligation)
    assert isinstance(cash, CashObligation)
    assert not isinstance(cash, PhysicalObligation)
    assert cash.obligation_type == "cash"
    assert cash.reference == SettlementReference("NYMEX-CL-DAILY", "2026.1")
    assert not hasattr(cash, "quantity")
    assert not hasattr(cash, "delivery_location")
    assert not hasattr(cash, "delivery_period")

    delivery = DeliveryPeriod(DateRange(date(2026, 6, 1), date(2026, 7, 1)), commodity="WTI")
    physical = PhysicalObligation(
        obligation_id="phys-1",
        contract_id="CLM26",
        payer_id="seller-1",
        receiver_id="buyer-1",
        due_date=date(2026, 6, 1),
        convention_id="NYMEX-CL-FINAL",
        reference_version="2026.1",
        quantity=Decimal("1000"),
        quantity_unit="bbl",
        commodity_id="WTI-CRUDE",
        delivery_location="CUSHING-OK",
        delivery_period=delivery,
    )
    assert isinstance(physical, SettlementObligation)
    assert isinstance(physical, PhysicalObligation)
    assert not isinstance(physical, CashObligation)
    assert physical.obligation_type == "physical"
    assert physical.delivery_period is delivery
    assert not hasattr(physical, "amount")
    assert not hasattr(physical, "currency")


def test_adjustment_instruction_election_context_and_result():
    period = SettlementPeriod(date(2026, 6, 1), date(2026, 7, 1))
    as_of_local = datetime(2026, 5, 20, 14, 0, tzinfo=timezone(timedelta(hours=2)))
    ctx = SettlementContext(
        contract_id="CLM26",
        event="final_settlement",
        valuation_date=date(2026, 5, 20),
        settlement_date=date(2026, 6, 1),
        delivery_period=period,
        settlement_period=period,
        commodity_id="WTI-CRUDE",
        delivery_location="CUSHING-OK",
        currency="USD",
        calendar_id="NYMEX",
        as_of=as_of_local,
        convention_context=ConventionContext(commodity_id="WTI-CRUDE", currency="USD"),
    )
    assert ctx.event is SettlementEvent.FINAL_SETTLEMENT
    assert ctx.as_of.tzinfo is UTC

    cash = CashObligation(
        obligation_id="cash-1",
        contract_id="CLM26",
        payer_id="buyer-1",
        receiver_id="seller-1",
        due_date=date(2026, 6, 2),
        convention_id="HYBRID-CL",
        reference_version="1",
        amount=Decimal("500.00"),
        currency="USD",
    )
    physical = PhysicalObligation(
        obligation_id="phys-1",
        contract_id="CLM26",
        payer_id="seller-1",
        receiver_id="buyer-1",
        due_date=date(2026, 6, 1),
        convention_id="HYBRID-CL",
        reference_version="1",
        quantity=1000,
        quantity_unit="bbl",
        commodity_id="WTI-CRUDE",
        delivery_location="CUSHING-OK",
        delivery_period=period,
    )
    adj = SettlementAdjustment(
        adjustment_id="adj-1",
        adjustment_type="quality",
        amount=Decimal("-75.25"),
        currency="USD",
        reason="API gravity differential",
        effective_date=date(2026, 6, 2),
        reference_obligation_id="cash-1",
    )
    instruction = SettlementInstruction(
        instruction_id="inst-1",
        obligation_id="cash-1",
        contract_id="CLM26",
        method="cash",
        event="final_settlement",
        due_date=date(2026, 6, 2),
        payer_id="buyer-1",
        receiver_id="seller-1",
        convention_id="HYBRID-CL",
        reference_version="1",
        currency="USD",
    )
    election = SettlementElection(
        election_id="el-1",
        contract_id="CLM26",
        electing_party_id="buyer-1",
        elected_method="hybrid",
        election_date=date(2026, 5, 15),
        effective_date=date(2026, 6, 1),
    )
    result = SettlementResult(
        convention_id="HYBRID-CL",
        reference_version="1",
        event="final_settlement",
        method="hybrid",
        settlement_date=date(2026, 6, 2),
        obligations=[cash, physical],
        adjustments=[adj],
        instructions=[instruction],
        election=election,
        is_provisional=True,
        settlement_period=period,
    )
    assert result.cash_obligations == (cash,)
    assert result.physical_obligations == (physical,)
    assert result.adjustments == (adj,)
    assert result.instructions == (instruction,)
    assert result.election is election
    assert result.is_provisional is True
    assert result.reference == SettlementReference("HYBRID-CL", "1")


def test_validation_rejects_invalid_inputs():
    with pytest.raises(TypeError):
        CashObligation(
            obligation_id="cash-1",
            contract_id="CLM26",
            payer_id="a",
            receiver_id="b",
            due_date=date(2026, 6, 2),
            convention_id="C",
            reference_version="1",
            amount=10.5,  # type: ignore[arg-type]
            currency="USD",
        )
    with pytest.raises(ValueError, match="negative"):
        CashObligation(
            obligation_id="cash-1",
            contract_id="CLM26",
            payer_id="a",
            receiver_id="b",
            due_date=date(2026, 6, 2),
            convention_id="C",
            reference_version="1",
            amount=Decimal("-1"),
            currency="USD",
        )
    with pytest.raises(ValueError, match="concrete"):
        SettlementElection(
            election_id="el-1",
            contract_id="CLM26",
            electing_party_id="a",
            elected_method=SettlementMethod.OPTIONAL,
            election_date=date(2026, 5, 1),
        )
    with pytest.raises(ValueError, match="amount, quantity"):
        SettlementAdjustment(adjustment_id="adj-1", adjustment_type="true_up")
    with pytest.raises(ValueError, match="currency requires amount"):
        SettlementAdjustment(adjustment_id="adj-1", adjustment_type="true_up", currency="USD")
    with pytest.raises(ValueError, match="cannot be negative"):
        SettlementConvention(
            convention_id="C",
            version="1",
            method="cash",
            settlement_lag_days=-1,
        )
    with pytest.raises(ValueError, match="non-zero"):
        SettlementQuantityRule(quantity_unit="bbl", contract_size=0)

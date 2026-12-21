"""Comprehensive unit tests for context.py and protocols.py — all 13 socket protocols and CashFlowContext validation."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

import pytest

from commodex.core.conventions.enums import MissingDataPolicy
from commodex.instruments.cashflows import (
    AmountPrecisionPolicy,
    CashFlow,
    CashFlowContext,
    CashFlowDirection,
    CashFlowType,
    KnownAmount,
    PartyReference,
    detect_cashflow_capabilities,
)
from commodex.instruments.cashflows.charges import evaluate_charge_rule
from commodex.instruments.cashflows.currency import LevelRoundingRule, RoundingLevel, RoundingSchedule
from commodex.instruments.cashflows.generation import CashFlowGenerationEngine
from commodex.instruments.cashflows.protocols import (
    CASHFLOW_SOCKET_PROTOCOLS,
    AllocationStrategy,
    CalendarProvider,
    CashFlowAmountProvider,
    CashFlowGenerator,
    CashFlowProtocol,
    CashFlowResolver,
    ChargeCalculator,
    FXProvider,
    InvoiceProvider,
    NettingPolicy,
    PaymentProvider,
    PaymentScheduleGenerator,
    ReconciliationStrategy,
    SettlementProvider,
)
from commodex.instruments.observables.context import ObservationContext

TS = datetime(2026, 7, 15, 14, 0, tzinfo=timezone.utc)
DESK = PartyReference(party_id="DESK-1", role="desk")
BANK = PartyReference(party_id="BANK-1", role="counterparty")


class _MockCalendarProvider:
    def get_calendar(self, calendar_id: str) -> Any:
        return {"calendar": calendar_id}


class _MockFXProvider:
    def get_fx_fixing(
        self,
        source_currency: Any,
        target_currency: Any,
        *,
        conversion_date: date,
        required_source: str | None = None,
        as_of: datetime | None = None,
    ) -> Any:
        return None


class _MockPaymentAndSettlementProvider:
    def get_payment_events(self, **kwargs: Any) -> tuple[Any, ...]:
        return ()

    def get_settlement_confirmations(self, **kwargs: Any) -> tuple[Any, ...]:
        return ()


class _MockInvoiceProvider:
    def get_invoices(self, **kwargs: Any) -> tuple[Any, ...]:
        return ()


class _MockAmountProvider:
    def get_amount(self, cashflow_id: Any, *, as_of: datetime | None = None, context: Any = None) -> Any:
        return KnownAmount(value=Decimal("100"), currency="USD")


class _MockResolver:
    def can_resolve(self, cashflow: CashFlow) -> bool:
        return not cashflow.amount.is_resolved

    def resolve(self, cashflow: CashFlow, context: CashFlowContext) -> CashFlow:
        return cashflow


class _MockScheduleGenerator:
    def generate_schedule(self, start_date: date, end_date: date, *, context: Any = None, parameters: Any = None) -> tuple[Any, ...]:
        return (start_date, end_date)


class _MockChargeCalculator:
    def calculate_charge(self, rule: Any, basis_value: Decimal | None, *, currency: Any = None) -> Any:
        return evaluate_charge_rule(rule, basis_value)


class _MockAllocationStrategy:
    def allocate(self, obligations: Any, events: Any, *, as_of_date: date) -> Any:
        return None


class _MockNettingPolicy:
    def is_eligible(self, cashflow: CashFlow, *, netting_type: Any, agreement_rule: Any = None) -> tuple[bool, tuple[Any, ...]]:
        return True, ()

    def evaluate_netting(self, cashflows: Any, *, netting_type: Any, agreement_rule: Any = None) -> Any:
        return None


class _MockReconciliationStrategy:
    def reconcile(self, obligations: Any, events: Any, *, as_of_date: date) -> Any:
        return None


class TestThirteenSocketProtocolsAndContext:
    def test_all_thirteen_protocols_and_capability_detection(self) -> None:
        # 13 required protocols + CalendarProvider = 14 entries in CASHFLOW_SOCKET_PROTOCOLS
        assert len(CASHFLOW_SOCKET_PROTOCOLS) == 14

        cf = CashFlow(
            cashflow_id="CF-P1",
            instrument_id="INST-1",
            cashflow_type=CashFlowType.FEE,
            amount=KnownAmount(value=Decimal("100"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 8, 1),
            payer=DESK,
            receiver=BANK,
        )
        assert isinstance(cf, CashFlowProtocol)
        assert isinstance(CashFlowGenerationEngine(), CashFlowGenerator)
        assert isinstance(_MockResolver(), CashFlowResolver)
        assert isinstance(_MockScheduleGenerator(), PaymentScheduleGenerator)
        assert isinstance(_MockAmountProvider(), CashFlowAmountProvider)
        assert isinstance(_MockFXProvider(), FXProvider)
        assert isinstance(_MockPaymentAndSettlementProvider(), PaymentProvider)
        assert isinstance(_MockPaymentAndSettlementProvider(), SettlementProvider)
        assert isinstance(_MockInvoiceProvider(), InvoiceProvider)
        assert isinstance(_MockChargeCalculator(), ChargeCalculator)
        assert isinstance(_MockAllocationStrategy(), AllocationStrategy)
        assert isinstance(_MockNettingPolicy(), NettingPolicy)
        assert isinstance(_MockReconciliationStrategy(), ReconciliationStrategy)
        assert isinstance(_MockCalendarProvider(), CalendarProvider)

        caps = detect_cashflow_capabilities(_MockPaymentAndSettlementProvider())
        assert caps == ("PaymentProvider", "SettlementProvider")

    def test_cashflow_context_validation_and_transitions(self) -> None:
        pay_settle = _MockPaymentAndSettlementProvider()
        rounding = RoundingSchedule.from_rules(
            LevelRoundingRule(level=RoundingLevel.FINAL_PAYMENT, decimal_places=2)
        )
        ctx = CashFlowContext(
            as_of=TS,
            observation_context=ObservationContext(as_of=TS),
            calendar_provider=_MockCalendarProvider(),
            settlement_provider=pay_settle,
            fx_provider=_MockFXProvider(),
            payment_provider=pay_settle,
            invoice_provider=_MockInvoiceProvider(),
            amount_provider=_MockAmountProvider(),
            charge_calculator=_MockChargeCalculator(),
            allocation_strategy=_MockAllocationStrategy(),
            netting_policy=_MockNettingPolicy(),
            reconciliation_strategy=_MockReconciliationStrategy(),
            rounding_policy=rounding,
            missing_data_policy=MissingDataPolicy.ERROR,
            scenario_id="BASE",
            perspective_party=DESK,
            specification_version="SPEC-2026.2",
        )
        assert ctx.as_of == TS
        assert ctx.knowledge_time == TS
        assert ctx.is_scenario_mode is True
        assert ctx.scenario_id == "BASE"
        assert ctx.missing_data_policy is MissingDataPolicy.ERROR

        # Also accepts AmountPrecisionPolicy as RoundingPolicy
        ctx2 = CashFlowContext(
            as_of=TS,
            rounding_policy=AmountPrecisionPolicy(decimal_places=2),
        )
        assert isinstance(ctx2.rounding_policy, AmountPrecisionPolicy)

        # Non-mutating .at() and .for_scenario()
        later = datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)
        ctx_later = ctx.at(later).for_scenario("STRESS")
        assert ctx_later.as_of == later
        assert ctx_later.observation_context.as_of == later
        assert ctx_later.scenario_id == "STRESS"
        assert ctx.scenario_id == "BASE"

        # Naive datetime rejected
        with pytest.raises(ValueError):
            CashFlowContext(as_of=datetime(2026, 7, 15, 14, 0))

        # Non-conforming provider rejected with clear TypeError
        with pytest.raises(TypeError, match="FXProvider"):
            CashFlowContext(as_of=TS, fx_provider=object())  # type: ignore[arg-type]

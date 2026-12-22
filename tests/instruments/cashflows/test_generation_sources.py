"""Tests for the per-source generators behind the cashflow generation engine."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from commodex.core.conventions.settlement import CashObligation, PhysicalObligation, SettlementPeriod
from commodex.instruments.cashflows import (
    AmountAssumption,
    AmountCertainty,
    CashFlowDirection,
    CashFlowStatus,
    CashFlowType,
    ConditionalAmount,
    FormulaAmount,
    PartyReference,
)
from commodex.instruments.cashflows.generation import (
    CashFlowContext,
    CashFlowGenerationEngine,
    CashFlowGenerationSource,
    ContractualFormulaInput,
    DeliveryObligationInput,
    ExerciseOutcomeInput,
    ExternalPaymentInput,
    GenerationScope,
    LifecycleEventInput,
    NonMonetaryOutcomeKind,
    ScheduledPaymentInput,
    SettlementObligationHandler,
    SourceCashFlowHandler,
    SourceOutput,
    generate_from_deliveries,
    generate_from_exercises,
    generate_from_formulas,
    generate_from_lifecycle_events,
    generate_from_schedules,
    generate_from_settlement_obligations,
    match_payment_evidence,
)

BUYER = PartyReference(party_id="BUYER", role="buyer", legal_entity_identifier="LEI-B")
SELLER = PartyReference(party_id="SELLER", role="seller")
NOW = datetime(2026, 7, 15, 12, 0, tzinfo=timezone.utc)


@dataclass(frozen=True)
class _Instrument:
    instrument_id: str = "INST-1"
    version: str = "3"

    def get_terms(self) -> SimpleNamespace:
        return SimpleNamespace(specification_reference=SimpleNamespace(version="SPEC-9"))


def scope(**ctx) -> GenerationScope:
    return GenerationScope.for_instrument(_Instrument(), CashFlowContext(evaluation_time=NOW, **ctx))


def formula(key: str, **kw) -> ContractualFormulaInput:
    fields = dict(
        formula_key=key, formula_expression="qty * 2", currency="USD", cashflow_type=CashFlowType.REBATE,
        payer=SELLER, receiver=BUYER, payment_date=date(2026, 8, 1),
    )
    fields.update(kw)
    return ContractualFormulaInput(**fields)


class TestScopeAndOutput:
    def test_scope_spec_version_and_metadata(self) -> None:
        s = scope()
        assert s.specification_version == "SPEC-9" and s.instrument_id == "INST-1"
        assert scope(specification_version="CTX-1").specification_version == "CTX-1"
        meta = s.metadata(CashFlowGenerationSource.PAYMENT_SCHEDULE, {"k": "v"})
        assert meta.attributes == {"generation_source": "payment_schedule", "instrument_version": "3", "k": "v"}
        assert meta.calculated_at == NOW
        assert s.perspective(SELLER) == SELLER and scope(perspective_party=BUYER).perspective(SELLER) == BUYER
        with pytest.raises(TypeError):
            GenerationScope("I", "1", object())

    def test_outputs_add_in_order(self) -> None:
        a = generate_from_formulas([formula("a", evaluated_amount=Decimal("1"))], scope())
        b = generate_from_formulas([formula("b", evaluated_amount=Decimal("2"))], scope())
        both = a + b
        assert [cf.amount.value for cf in both.cashflows] == [Decimal("1"), Decimal("2")]
        assert isinstance(both, SourceOutput) and len(a.cashflows) == 1


class TestSources:
    def test_schedules(self) -> None:
        out = generate_from_schedules([
            ScheduledPaymentInput(
                schedule_key="fixed", currency="USD", cashflow_type=CashFlowType.FEE, payer=BUYER, receiver=SELLER,
                payment_date=date(2026, 8, 1), amount=Decimal("10"),
            ),
            ScheduledPaymentInput(
                schedule_key="open", currency="USD", cashflow_type=CashFlowType.FEE, payer=BUYER, receiver=SELLER,
                payment_date=None, amount=None, outstanding_inputs=("meter",),
            ),
        ], scope(perspective_party=SELLER))
        fixed, open_ = out.cashflows
        assert fixed.status is CashFlowStatus.SCHEDULED and fixed.direction is CashFlowDirection.RECEIVE
        assert open_.status is CashFlowStatus.UNRESOLVED
        assert [u.schedule_key for u in out.unresolved_schedules] == ["open"]
        assert [o.observation_key for o in out.required_observations] == ["meter"]

    def test_estimated_and_projected_schedules_carry_assumptions(self) -> None:
        basis = (AmountAssumption(name="volume", value=Decimal("1000"), source="nomination"),)

        def entry(key: str, certainty: AmountCertainty, **kw) -> ScheduledPaymentInput:
            return ScheduledPaymentInput(
                schedule_key=key, currency="USD", cashflow_type=CashFlowType.FEE, payer=BUYER, receiver=SELLER,
                payment_date=date(2026, 8, 1), amount=Decimal("10"), certainty=certainty, **kw,
            )

        out = generate_from_schedules(
            [entry("est", AmountCertainty.ESTIMATED, assumptions=basis),
             entry("proj", AmountCertainty.PROJECTED, assumptions=basis),
             entry("proj-bare", AmountCertainty.PROJECTED)],
            scope(),
        )
        est, proj, bare = out.cashflows
        assert est.status is CashFlowStatus.INDICATIVE and est.amount.assumptions == basis
        assert est.amount.certainty is AmountCertainty.ESTIMATED and est.amount.value == Decimal("10")
        assert proj.status is CashFlowStatus.PROJECTED and proj.amount.assumptions == basis
        assert bare.amount.assumptions == ()

        with pytest.raises(ValueError, match="no assumptions"):
            entry("est-bare", AmountCertainty.ESTIMATED)
        with pytest.raises(TypeError):
            entry("est-bad", AmountCertainty.ESTIMATED, assumptions=("volume",))
        # an estimate without an amount yet is just unresolved, so needs no assumptions
        ScheduledPaymentInput(
            schedule_key="est-open", currency="USD", cashflow_type=CashFlowType.FEE, payer=BUYER, receiver=SELLER,
            payment_date=None, certainty=AmountCertainty.ESTIMATED,
        )

    def test_engine_generates_estimated_schedule(self) -> None:
        entry = ScheduledPaymentInput(
            schedule_key="est", currency="USD", cashflow_type=CashFlowType.FEE, payer=BUYER, receiver=SELLER,
            payment_date=date(2026, 8, 1), amount=Decimal("10"), certainty=AmountCertainty.ESTIMATED,
            assumptions=(AmountAssumption(name="volume", value=1),),
        )
        result = CashFlowGenerationEngine().generate(
            _Instrument(), CashFlowContext(evaluation_time=NOW, payment_schedule_entries=(entry,)),
        )
        [cf] = result.cashflows
        assert cf.amount.certainty is AmountCertainty.ESTIMATED

    def test_deliveries(self) -> None:
        def delivery(key: str, **kw) -> DeliveryObligationInput:
            fields = dict(
                delivery_key=key, commodity_id="BRENT", currency="USD", buyer=BUYER, seller=SELLER,
                payment_date=date(2026, 8, 5), quantity_unit="bbl", location_id="ROTTERDAM",
                delivery_start=date(2026, 7, 1), delivery_end=date(2026, 7, 31),
                delivered_quantity=None, unit_price=None,
            )
            fields.update(kw)
            return DeliveryObligationInput(**fields)

        out = generate_from_deliveries([
            delivery("done", delivered_quantity=Decimal("100"), unit_price=Decimal("80"), delivery_confirmed=True),
            delivery("priced-later", delivered_quantity=Decimal("100"), delivery_confirmed=True),
            delivery("waiting", delivery_confirmed=False),
        ], scope())
        done, later, waiting = out.cashflows
        assert done.amount.value == Decimal("8000") and done.metadata.commodity_id == "BRENT"
        assert done.metadata.delivery_period.start_date == date(2026, 7, 1)
        assert later.amount.outstanding_inputs == ("unit_price",)
        assert isinstance(waiting.amount, ConditionalAmount)
        assert [e.event_type for e in out.required_lifecycle_events] == ["delivery_confirmation"]
        assert {n.kind for n in out.non_monetary_outcomes} == {NonMonetaryOutcomeKind.PHYSICAL_DELIVERY}
        assert len(out.non_monetary_outcomes) == 3

    def test_formulas_four_cases(self) -> None:
        out = generate_from_formulas([
            formula("open", is_conditional=True, outstanding_inputs=("volume",)),
            formula("failed", is_conditional=True, condition_satisfied=False),
            formula("unevaluated", outstanding_inputs=("volume",)),
            formula("evaluated", evaluated_amount=Decimal("50")),
        ], scope(perspective_party=BUYER))
        kinds = [type(cf.amount).__name__ for cf in out.cashflows]
        assert kinds == ["ConditionalAmount", "ZeroAmount", "FormulaAmount", "KnownAmount"]
        assert isinstance(out.cashflows[2].amount, FormulaAmount)
        assert out.cashflows[3].amount.formula == "qty * 2"
        assert out.cashflows[3].direction is CashFlowDirection.RECEIVE
        assert [o.observation_key for o in out.required_observations] == ["volume", "volume"]

    def test_lifecycle_cancellation(self) -> None:
        out = generate_from_lifecycle_events([
            LifecycleEventInput(
                event_id="E1", event_type="termination", event_date=date(2026, 7, 1), obligation_key="term",
                currency="USD", cashflow_type=CashFlowType.FEE, payer=BUYER, receiver=SELLER,
                payment_date=None, amount=None, event_occurred=True, cancels_obligation_id="OB-9",
            ),
        ], scope())
        assert out.cashflows == [] and out.cancelled_obligation_ids == {"OB-9"}
        assert out.diagnostics[0].code == "OBLIGATION_CANCELLED_BY_EVENT"

    def test_exercise_unconfirmed(self) -> None:
        out = generate_from_exercises([
            ExerciseOutcomeInput(
                exercise_key="ex", currency="USD", holder=BUYER, writer=SELLER,
                payment_date=date(2026, 8, 1), exercise_confirmed=False, cash_settlement_amount=Decimal("5"),
            ),
        ], scope())
        assert isinstance(out.cashflows[0].amount, ConditionalAmount)
        assert out.required_lifecycle_events[0].event_type == "exercise_confirmation"


class TestSettlementObligations:
    @staticmethod
    def obligations():
        cash = CashObligation("C1:final:cash", "C1", "BUYER", "SELLER", date(2026, 8, 3), "SET", "1",
                              Decimal("1234.5"), "USD")
        physical = PhysicalObligation("C1:final:phys", "C1", "SELLER", "BUYER", date(2026, 8, 3), "SET", "1",
                                      Decimal("1000"), "bbl", "WTI", "CUSHING",
                                      SettlementPeriod(date(2026, 8, 1), date(2026, 9, 1)))
        return [cash, physical]

    def test_cash_and_physical(self) -> None:
        out = generate_from_settlement_obligations(self.obligations(), scope(perspective_party=SELLER), parties=[BUYER])
        [cf] = out.cashflows
        assert cf.amount.value == Decimal("1234.5") and cf.direction is CashFlowDirection.RECEIVE
        assert cf.payer == BUYER and cf.receiver.party_id == "SELLER"
        assert cf.obligation_id == "C1:final:cash" and cf.payment_date == date(2026, 8, 3)
        assert cf.metadata.attributes["settlement_convention_id"] == "SET"
        [nm] = out.non_monetary_outcomes
        assert nm.quantity == Decimal("1000") and nm.unit == "bbl"
        again = generate_from_settlement_obligations(self.obligations(), scope(perspective_party=SELLER))
        assert again.cashflows[0].cashflow_id == cf.cashflow_id
        with pytest.raises(TypeError):
            generate_from_settlement_obligations([object()], scope())

    def test_engine_handler(self) -> None:
        handler = SettlementObligationHandler(self.obligations())
        assert isinstance(handler, SourceCashFlowHandler)
        assert handler.source is CashFlowGenerationSource.SETTLEMENT_OBLIGATION
        result = CashFlowGenerationEngine(handlers=[handler]).generate(
            _Instrument(), CashFlowContext(evaluation_time=NOW, perspective_party=BUYER),
        )
        [cf] = result.cashflows
        assert cf.direction is CashFlowDirection.PAY and cf.amount.certainty is AmountCertainty.KNOWN


def test_match_payment_evidence() -> None:
    out = generate_from_formulas([formula("f", evaluated_amount=Decimal("50"), obligation_id="OB-F")], scope())
    records = [
        ExternalPaymentInput(payment_id="P1", target_obligation_id="OB-F", payer=SELLER, receiver=BUYER,
                             payment_date=date(2026, 8, 1), amount=Decimal("50"), currency="USD"),
        ExternalPaymentInput(payment_id="P2", target_obligation_id="OB-F", payer=SELLER, receiver=BUYER,
                             payment_date=date(2026, 8, 1), amount=Decimal("45"), currency="EUR"),
        ExternalPaymentInput(payment_id="P3", payer=SELLER, receiver=BUYER,
                             payment_date=date(2026, 8, 1), amount=Decimal("1"), currency="USD"),
    ]
    evidence, diagnostics = match_payment_evidence(records, out.cashflows)
    assert [e.matched for e in evidence] == [True, True, False]
    assert not any(e.creates_new_obligation for e in evidence)
    assert [d.code for d in diagnostics] == ["PAYMENT_CURRENCY_MISMATCH", "UNMATCHED_EXTERNAL_PAYMENT"]

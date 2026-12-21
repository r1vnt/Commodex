"""Unit tests for the certainty-aware cashflow amount hierarchy in amounts.py."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.core.conventions.enums import RoundingMode
from commodex.instruments.cashflows import (
    AmountAssumption,
    AmountCertainty,
    AmountPrecisionPolicy,
    AmountProvenance,
    CashFlow,
    CashFlowAmount,
    CashFlowDirection,
    CashFlowId,
    CashFlowStatus,
    CashFlowType,
    ConditionalAmount,
    CurrencyCode,
    EstimatedAmount,
    FormulaAmount,
    InstrumentId,
    KnownAmount,
    Money,
    PartialAmount,
    PayoffReference,
    ProjectedAmount,
    ScenarioAmount,
    UnresolvedAmount,
    ZeroAmount,
    require_definitive_amount,
)


def _payoff_ref() -> PayoffReference:
    return PayoffReference(
        payoff_id="PO-BRENT-AVG-2026M03",
        payoff_type="asian_swap",
        version="1.0",
        currency="USD",
    )


def _provenance() -> AmountProvenance:
    return AmountProvenance(
        source="payoff_engine",
        methodology="arithmetic_monthly_average",
        calculated_at=datetime(2026, 3, 31, 17, 0, tzinfo=timezone.utc),
        provider_id="PROVIDER-SYNTHETIC",
        input_references=("OBS-BRENT-2026-03",),
        notes="Final settlement evaluation",
    )


def _precision_policy() -> AmountPrecisionPolicy:
    return AmountPrecisionPolicy(
        decimal_places=2,
        rounding_mode=RoundingMode.HALF_UP,
        working_precision=28,
        round_final_only=True,
    )


class TestAmountCertaintyHierarchy:
    def test_known_amount_retains_full_audit_metadata_and_rounding(self) -> None:
        amt = KnownAmount(
            value=Decimal("104250.555"),
            currency=CurrencyCode("USD"),
            formula="Q * (avg(S) - K)",
            payoff_reference=_payoff_ref(),
            known_inputs={"Q": Decimal("10000"), "K": Decimal("72.50"), "avg_S": Decimal("82.9250555")},
            observation_versions={"OBS-BRENT-2026-03": "v2.final"},
            precision_policy=_precision_policy(),
            provenance=_provenance(),
        )
        assert amt.certainty is AmountCertainty.KNOWN
        assert amt.has_value is True
        assert amt.is_resolved is True
        assert amt.is_definitive is True
        assert amt.is_zero is False
        assert amt.rounded_value == Decimal("104250.56")
        assert amt.observation_versions["OBS-BRENT-2026-03"] == "v2.final"
        assert require_definitive_amount(amt) == Decimal("104250.555")
        assert amt.to_money(CashFlowDirection.RECEIVE) == Money(Decimal("104250.555"), CurrencyCode("USD"))

        with pytest.raises(TypeError):
            amt.known_inputs["Q"] = Decimal("0")  # type: ignore[index]
        with pytest.raises(TypeError):
            amt.observation_versions["OBS-BRENT-2026-03"] = "mutated"  # type: ignore[index]

    def test_known_amount_rejects_outstanding_inputs(self) -> None:
        with pytest.raises(ValueError, match="outstanding_inputs"):
            KnownAmount(
                value=Decimal("1000"),
                currency=CurrencyCode("USD"),
                outstanding_inputs=("FIXING:2026-03-31",),
            )

    def test_zero_amount_explicitly_determined_and_rejects_missing_inputs(self) -> None:
        zero = ZeroAmount(
            currency=CurrencyCode("USD"),
            reason="option_expired_out_of_the_money",
            payoff_reference=_payoff_ref(),
            known_inputs={"S_T": Decimal("68.00"), "K": Decimal("75.00")},
            observation_versions={"OBS-WTI-EXP": "v1.final"},
            provenance=_provenance(),
        )
        assert zero.certainty is AmountCertainty.ZERO
        assert zero.value == Decimal("0")
        assert zero.is_resolved is True
        assert zero.is_definitive is True
        assert zero.is_zero is True
        assert require_definitive_amount(zero) == Decimal("0")
        assert zero.to_money(CashFlowDirection.PAY) == Money(Decimal("0"), CurrencyCode("USD"))

        # Via convenience factory
        assert CashFlowAmount.zero("EUR", reason="netted_to_zero").is_zero is True

        # Non-zero value rejected
        with pytest.raises(ValueError, match="must equal Decimal"):
            ZeroAmount(value=Decimal("1"), currency=CurrencyCode("USD"))

        # Missing fixing can NEVER be represented as ZeroAmount
        with pytest.raises(ValueError, match="missing fixing"):
            ZeroAmount(
                currency=CurrencyCode("USD"),
                outstanding_inputs=("FIXING:2026-03-31",),
            )

    def test_estimated_amount_requires_declared_assumptions(self) -> None:
        assumption = AmountAssumption(
            name="provisional_moisture_pct",
            value=Decimal("8.5"),
            description="Assumed load-port moisture pending discharge assay",
            source="contract_typical_spec",
        )
        est = EstimatedAmount(
            value=Decimal("2450000.00"),
            currency=CurrencyCode("USD"),
            known_inputs={"wet_tonnes": Decimal("50000")},
            outstanding_inputs=("ASSAY:DISCHARGE_MOISTURE",),
            assumptions=(assumption,),
            precision_policy=_precision_policy(),
            provenance=_provenance(),
        )
        assert est.certainty is AmountCertainty.ESTIMATED
        assert est.has_value is True
        assert est.is_resolved is False
        assert est.is_definitive is False
        assert est.is_zero is False
        assert est.assumptions == (assumption,)
        with pytest.raises(ValueError, match="not definitively determined"):
            require_definitive_amount(est)

        with pytest.raises(ValueError, match="at least one declared AmountAssumption"):
            EstimatedAmount(value=Decimal("100"), currency=CurrencyCode("USD"))

    def test_projected_amount(self) -> None:
        proj = ProjectedAmount(
            value=Decimal("88500.00"),
            currency=CurrencyCode("EUR"),
            projection_date=date(2026, 2, 15),
            projection_basis="forward_curve_as_of_2026_02_15",
            known_inputs={"forward_price": Decimal("88.50"), "volume_mwh": Decimal("1000")},
            outstanding_inputs=("FIXING:POWER_2026_Q2",),
            observation_versions={"CURVE-DE-PWR": "2026-02-15T16:00Z"},
        )
        assert proj.certainty is AmountCertainty.PROJECTED
        assert proj.has_value is True
        assert proj.is_resolved is False
        assert proj.is_definitive is False
        assert proj.projection_date == date(2026, 2, 15)
        assert proj.to_money(CashFlowDirection.RECEIVE) == Money(Decimal("88500.00"), CurrencyCode("EUR"))

    def test_partial_amount_isolates_known_subtotal_from_complete_value(self) -> None:
        partial = PartialAmount(
            known_value=Decimal("62000.00"),
            currency=CurrencyCode("USD"),
            resolved_component_ids=("fixings_days_1_to_15",),
            unresolved_component_ids=("fixings_days_16_to_22",),
            known_inputs={"realised_count": 15},
            outstanding_inputs=("FIXING:2026-03-24", "FIXING:2026-03-25"),
            payoff_reference=_payoff_ref(),
        )
        assert partial.certainty is AmountCertainty.PARTIAL
        assert partial.value is None
        assert partial.has_value is False
        assert partial.is_resolved is False
        assert partial.is_definitive is False
        assert partial.is_zero is False
        assert partial.to_money() is None
        assert partial.known_value == Decimal("62000.00")
        assert partial.known_money(CashFlowDirection.PAY) == Money(Decimal("-62000.00"), CurrencyCode("USD"))

        # Partial with zero realised so far is STILL not a ZeroAmount
        partial_zero_so_far = PartialAmount(
            known_value=Decimal("0"),
            currency=CurrencyCode("USD"),
            outstanding_inputs=("FIXING:2026-03-31",),
        )
        assert partial_zero_so_far.is_zero is False
        assert partial_zero_so_far.is_resolved is False

        # Must have at least one unresolved component or outstanding input
        with pytest.raises(ValueError, match="unresolved_component_id or outstanding_input"):
            PartialAmount(known_value=Decimal("100"), currency=CurrencyCode("USD"))

    def test_formula_amount_requires_formula_or_payoff_reference(self) -> None:
        f_amt = FormulaAmount(
            currency=CurrencyCode("USD"),
            formula="Q * max(S_T - K, 0)",
            payoff_reference=_payoff_ref(),
            known_inputs={"Q": Decimal("10000"), "K": Decimal("80")},
            outstanding_inputs=("OBS-BRENT-EXPIRY",),
        )
        assert f_amt.certainty is AmountCertainty.FORMULA
        assert f_amt.value is None
        assert f_amt.is_resolved is False
        assert f_amt.is_zero is False

        with pytest.raises(ValueError, match="formula or payoff_reference"):
            FormulaAmount(currency=CurrencyCode("USD"))

    def test_conditional_amount_and_branch_currency_validation(self) -> None:
        cond = ConditionalAmount(
            currency=CurrencyCode("USD"),
            condition_expression="max(S_t) >= 95.00",
            if_true_amount=KnownAmount(value=Decimal("50000"), currency=CurrencyCode("USD")),
            if_false_amount=ZeroAmount(currency=CurrencyCode("USD"), reason="barrier_not_touched"),
            outstanding_inputs=("BARRIER_MONITORING:2026-03-31",),
        )
        assert cond.certainty is AmountCertainty.CONDITIONAL
        assert cond.value is None
        assert cond.is_resolved is False
        assert cond.is_zero is False

        cf = CashFlow(
            cashflow_id=CashFlowId("CF-BARRIER-1"),
            instrument_id=InstrumentId("INST-DIG-1"),
            cashflow_type=CashFlowType.CONTINGENT,
            amount=cond,
            currency=CurrencyCode("USD"),
            direction=CashFlowDirection.RECEIVE,
            payment_date=date(2026, 4, 5),
            status=CashFlowStatus.UNRESOLVED,
        )
        assert cf.to_reference().is_contingent is True
        assert cf.is_resolved is False
        assert cf.is_definitive is False
        assert cf.is_zero is False

        # Branch currency mismatch rejected
        with pytest.raises(ValueError, match="does not match"):
            ConditionalAmount(
                currency=CurrencyCode("USD"),
                condition_expression="X > 0",
                if_true_amount=KnownAmount(value=Decimal("100"), currency=CurrencyCode("EUR")),
            )

    def test_scenario_amount(self) -> None:
        scen = ScenarioAmount(
            scenario_id="STRESS_GAS_WINTER_SPIKE",
            scenario_name="TTF +40% winter shock",
            value=Decimal("312500.00"),
            currency=CurrencyCode("EUR"),
            assumptions=(AmountAssumption(name="ttf_shock_pct", value=Decimal("0.40")),),
            precision_policy=_precision_policy(),
        )
        assert scen.certainty is AmountCertainty.SCENARIO
        assert scen.has_value is True
        assert scen.is_resolved is False
        assert scen.is_definitive is False
        assert scen.scenario_id == "STRESS_GAS_WINTER_SPIKE"
        assert scen.to_money(CashFlowDirection.PAY) == Money(Decimal("-312500.00"), CurrencyCode("EUR"))

    def test_unresolved_amount_never_treated_as_zero(self) -> None:
        unres = UnresolvedAmount(
            currency=CurrencyCode("USD"),
            unresolved_reason="missing_benchmark_fixing",
            outstanding_inputs=("BENCHMARK:PLATTS_EXAMPLE:2026-03-31",),
            payoff_reference=_payoff_ref(),
            provenance=_provenance(),
        )
        assert unres.certainty is AmountCertainty.UNRESOLVED
        assert unres.value is None
        assert unres.is_resolved is False
        assert unres.is_definitive is False
        assert unres.is_zero is False
        assert unres.to_money() is None
        with pytest.raises(ValueError, match="not definitively determined"):
            require_definitive_amount(unres)

        cf = CashFlow(
            cashflow_id=CashFlowId("CF-MISSING-FIX"),
            instrument_id=InstrumentId("INST-SWAP-1"),
            cashflow_type=CashFlowType.SWAP_SETTLEMENT,
            amount=unres,
            currency=CurrencyCode("USD"),
            direction=CashFlowDirection.RECEIVE,
            payment_date=date(2026, 4, 5),
            status=CashFlowStatus.UNRESOLVED,
        )
        assert cf.is_zero is False
        assert cf.is_resolved is False
        assert cf.signed_amount is None
        assert cf.money is None


class TestPrecisionPolicy:
    def test_precision_policy_modes(self) -> None:
        half_up = AmountPrecisionPolicy(decimal_places=2, rounding_mode=RoundingMode.HALF_UP)
        half_even = AmountPrecisionPolicy(decimal_places=2, rounding_mode=RoundingMode.HALF_EVEN)
        floor = AmountPrecisionPolicy(decimal_places=2, rounding_mode=RoundingMode.FLOOR)
        unrounded = AmountPrecisionPolicy(decimal_places=None)

        assert half_up.apply(Decimal("10.025")) == Decimal("10.03")
        assert half_even.apply(Decimal("10.025")) == Decimal("10.02")
        assert floor.apply(Decimal("10.029")) == Decimal("10.02")
        assert unrounded.apply(Decimal("10.025678")) == Decimal("10.025678")

        with pytest.raises(ValueError, match="decimal_places"):
            AmountPrecisionPolicy(decimal_places=-1)
        with pytest.raises(ValueError, match="working_precision"):
            AmountPrecisionPolicy(working_precision=3)

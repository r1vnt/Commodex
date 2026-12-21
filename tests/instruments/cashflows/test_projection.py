"""Comprehensive unit tests for projection/ — all 6 projection methods, assumption provenance, and determined-vs-projected separation."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.cashflows import (
    CashFlowDirection,
    CashFlowStatus,
    CashFlowType,
    ConditionalAmount,
    FormulaAmount,
    KnownAmount,
    PartialAmount,
    PartyReference,
    ProjectedAmount,
    ScenarioAmount,
    UnresolvedAmount,
)
from commodex.instruments.cashflows.projection import (
    CashFlowProjectionEngine,
    CashFlowProjector,
    FutureCashFlowSpec,
    ProjectionAssumptions,
    ProjectionMethod,
    ProjectionMissingDataPolicy,
    ScenarioDefinition,
    build_future_swap_spec,
    is_determined_obligation,
    partition_determined_vs_projected,
)

FIXED_PAYER = PartyReference(party_id="DESK-FIXED", role="fixed_payer")
FLOAT_PAYER = PartyReference(party_id="BANK-FLOAT", role="floating_payer")
MKT_TS = datetime(2026, 7, 15, 16, 0, tzinfo=timezone.utc)
EVAL_TS = datetime(2026, 7, 15, 16, 5, tzinfo=timezone.utc)


class TestFutureSwapAndSixProjectionMethods:
    def test_future_swap_preserves_known_terms_until_floating_price_supplied(self) -> None:
        engine = CashFlowProjectionEngine()
        assert isinstance(engine, CashFlowProjector)

        swap_spec = build_future_swap_spec(
            cashflow_id="CF-SWP-OCT",
            instrument_id="INST-BRENT-SWP",
            currency="USD",
            fixed_payer=FIXED_PAYER,
            floating_payer=FLOAT_PAYER,
            payment_date=date(2026, 11, 5),
            fixed_price=Decimal("78.00"),
            volume=Decimal("10000"),
            floating_price_key="brent_oct_2026",
        )

        # 1. Without floating price -> preserves payment_date, fixed_price, volume; marks amount UnresolvedAmount
        empty_assumptions = ProjectionAssumptions(
            market_observation_timestamp=MKT_TS,
            evaluation_timestamp=EVAL_TS,
            specification_version="SPEC-SWP-2026.1",
            missing_data_policy=ProjectionMissingDataPolicy.MARK_UNRESOLVED,
        )
        res_unres = engine.project((swap_spec,), empty_assumptions, perspective_party=FIXED_PAYER)
        cf_unres = res_unres.cashflows[0]
        assert cf_unres.payment_date == date(2026, 11, 5)
        assert isinstance(cf_unres.amount, UnresolvedAmount)
        assert cf_unres.amount.known_inputs["fixed_price"] == "78.00"
        assert cf_unres.amount.known_inputs["volume"] == "10000"
        assert cf_unres.amount.outstanding_inputs == ("brent_oct_2026",)
        assert is_determined_obligation(cf_unres) is False

        # 2. With user-supplied forward price (83.00) -> ProjectedAmount 50,000 received by FIXED_PAYER, NOT determined!
        fwd_assumptions = ProjectionAssumptions(
            market_observation_timestamp=MKT_TS,
            evaluation_timestamp=EVAL_TS,
            forward_prices={"brent_oct_2026": Decimal("83.00")},
            quantity_assumptions={"expected_volume": Decimal("10000")},
            exercise_assumptions={"opt_exercise": True},
            delivery_assumptions={"oct_cargo": {"confirmed": True}},
            fx_assumptions={"EUR/USD": Decimal("1.10")},
            interest_rate_assumptions={"SOFR_3M": Decimal("0.045")},
            specification_version="SPEC-SWP-2026.1",
        )
        res_proj = engine.project((swap_spec,), fwd_assumptions, perspective_party=FIXED_PAYER)
        item = res_proj.items[0]
        assert item.is_projected is True
        assert item.is_determined_obligation is False
        assert isinstance(item.cashflow.amount, ProjectedAmount)
        assert item.cashflow.amount.value == Decimal("50000.00")
        assert item.cashflow.direction is CashFlowDirection.RECEIVE
        assert item.cashflow.status is CashFlowStatus.PROJECTED
        assert is_determined_obligation(item.cashflow) is False
        assert item.cashflow.metadata.source_specification_version == "SPEC-SWP-2026.1"
        assert item.cashflow.metadata.attributes["market_observation_timestamp"] == MKT_TS.isoformat()
        assert len(item.cashflow.amount.assumptions) == 1

    def test_all_six_methods_and_determined_vs_projected_partition(self) -> None:
        engine = CashFlowProjectionEngine()

        det_spec = FutureCashFlowSpec(
            cashflow_id="CF-DET-1",
            instrument_id="INST-1",
            cashflow_type=CashFlowType.FEE,
            currency="USD",
            nominal_payer=FIXED_PAYER,
            nominal_receiver=FLOAT_PAYER,
            payment_date=date(2026, 9, 1),
            method=ProjectionMethod.DETERMINISTIC,
            deterministic_amount=Decimal("5000"),
        )
        input_spec = build_future_swap_spec(
            cashflow_id="CF-INP-1",
            instrument_id="INST-1",
            currency="USD",
            fixed_payer=FIXED_PAYER,
            floating_payer=FLOAT_PAYER,
            payment_date=date(2026, 9, 5),
            fixed_price=Decimal("75"),
            volume=Decimal("1000"),
            floating_price_key="wti_sep",
            method=ProjectionMethod.INPUT_BASED,
        )
        cond_spec = FutureCashFlowSpec(
            cashflow_id="CF-COND-1",
            instrument_id="INST-1",
            cashflow_type=CashFlowType.OPTION_SETTLEMENT,
            currency="USD",
            nominal_payer=FLOAT_PAYER,
            nominal_receiver=FIXED_PAYER,
            payment_date=date(2026, 9, 10),
            method=ProjectionMethod.CONDITIONAL,
            condition_key="call_exercised",
            condition_expression="wti_sep > 80",
            required_input_keys=("wti_sep",),
            evaluator=lambda x: max(x["wti_sep"] - Decimal("80"), Decimal("0")) * Decimal("1000"),
        )
        partial_spec = FutureCashFlowSpec(
            cashflow_id="CF-PART-1",
            instrument_id="INST-1",
            cashflow_type=CashFlowType.SWAP_SETTLEMENT,
            currency="USD",
            nominal_payer=FLOAT_PAYER,
            nominal_receiver=FIXED_PAYER,
            payment_date=date(2026, 9, 15),
            method=ProjectionMethod.PARTIAL,
            realised_known_amount=Decimal("12500"),
            resolved_component_ids=("fixings-days-1-to-15",),
            unresolved_component_ids=("fixings-days-16-to-20",),
            required_input_keys=("wti_days_16_to_20",),
        )
        symbolic_spec = FutureCashFlowSpec(
            cashflow_id="CF-SYM-1",
            instrument_id="INST-1",
            cashflow_type=CashFlowType.INDEXED,
            currency="USD",
            nominal_payer=FIXED_PAYER,
            nominal_receiver=FLOAT_PAYER,
            payment_date=date(2026, 9, 20),
            method=ProjectionMethod.SYMBOLIC,
            formula_expression="10000 * (gas_index + 0.35)",
            known_terms={"volume": "10000", "differential": "0.35"},
            required_input_keys=("gas_index",),
        )

        assumptions = ProjectionAssumptions(
            market_observation_timestamp=MKT_TS,
            evaluation_timestamp=EVAL_TS,
            forward_prices={"wti_sep": Decimal("84")},
        )
        res = engine.project(
            (det_spec, input_spec, cond_spec, partial_spec, symbolic_spec),
            assumptions,
            perspective_party=FIXED_PAYER,
        )

        assert len(res.determined_obligations) == 1
        assert isinstance(res.determined_obligations[0].amount, KnownAmount)
        assert len(res.projected_only_cashflows) == 4

        by_id = {cf.cashflow_id: cf for cf in res.cashflows}
        assert isinstance(by_id["CF-INP-1"].amount, ProjectedAmount)
        assert by_id["CF-INP-1"].amount.value == Decimal("9000")
        assert isinstance(by_id["CF-COND-1"].amount, ConditionalAmount)
        assert by_id["CF-COND-1"].amount.if_true_amount is not None
        assert by_id["CF-COND-1"].amount.if_true_amount.value == Decimal("4000")
        assert isinstance(by_id["CF-PART-1"].amount, PartialAmount)
        assert by_id["CF-PART-1"].amount.known_value == Decimal("12500")
        assert isinstance(by_id["CF-SYM-1"].amount, FormulaAmount)
        assert by_id["CF-SYM-1"].amount.formula == "10000 * (gas_index + 0.35)"

        det, proj = partition_determined_vs_projected(res.cashflows)
        assert len(det) == 1 and det[0].cashflow_id == "CF-DET-1"
        assert len(proj) == 4

    def test_scenario_based_projections_and_missing_data_policies(self) -> None:
        engine = CashFlowProjectionEngine()
        swap_spec = build_future_swap_spec(
            cashflow_id="CF-SCEN-SWP",
            instrument_id="INST-SWP-SCEN",
            currency="USD",
            fixed_payer=FIXED_PAYER,
            floating_payer=FLOAT_PAYER,
            payment_date=date(2026, 12, 10),
            fixed_price=Decimal("80"),
            volume=Decimal("1000"),
            floating_price_key="brent_dec",
            method=ProjectionMethod.SCENARIO_BASED,
        )

        scenarios = (
            ScenarioDefinition(
                scenario_id="BULL",
                scenario_name="High oil price",
                assumptions=ProjectionAssumptions(
                    market_observation_timestamp=MKT_TS,
                    evaluation_timestamp=EVAL_TS,
                    forward_prices={"brent_dec": Decimal("95")},
                ),
            ),
            ScenarioDefinition(
                scenario_id="BEAR",
                scenario_name="Low oil price",
                assumptions=ProjectionAssumptions(
                    market_observation_timestamp=MKT_TS,
                    evaluation_timestamp=EVAL_TS,
                    forward_prices={"brent_dec": Decimal("65")},
                ),
            ),
        )
        scen_set = engine.project_scenarios((swap_spec,), scenarios, perspective_party=FIXED_PAYER)
        assert scen_set.is_probability_weighted is False
        bull_cf = scen_set.by_scenario("BULL").result.cashflows[0]
        bear_cf = scen_set.by_scenario("BEAR").result.cashflows[0]
        assert isinstance(bull_cf.amount, ScenarioAmount)
        assert isinstance(bear_cf.amount, ScenarioAmount)
        # Bull: fixed payer receives +15,000; Bear: fixed payer pays -15,000
        assert bull_cf.signed_amount == Decimal("15000")
        assert bear_cf.signed_amount == Decimal("-15000")
        assert scen_set.totals_by_scenario() == {
            "BULL": {"USD": Decimal("15000")},
            "BEAR": {"USD": Decimal("-15000")},
        }

        # Missing-data policies: ERROR, EMIT_SYMBOLIC, SKIP
        err_assumptions = ProjectionAssumptions(
            market_observation_timestamp=MKT_TS,
            evaluation_timestamp=EVAL_TS,
            missing_data_policy=ProjectionMissingDataPolicy.ERROR,
        )
        with pytest.raises(ValueError, match="brent_dec"):
            engine.project((swap_spec,), err_assumptions)

        sym_assumptions = ProjectionAssumptions(
            market_observation_timestamp=MKT_TS,
            evaluation_timestamp=EVAL_TS,
            missing_data_policy=ProjectionMissingDataPolicy.EMIT_SYMBOLIC,
        )
        sym_res = engine.project((swap_spec,), sym_assumptions)
        assert isinstance(sym_res.cashflows[0].amount, FormulaAmount)

        skip_assumptions = ProjectionAssumptions(
            market_observation_timestamp=MKT_TS,
            evaluation_timestamp=EVAL_TS,
            missing_data_policy=ProjectionMissingDataPolicy.SKIP,
        )
        skip_res = engine.project((swap_spec,), skip_assumptions)
        assert len(skip_res.cashflows) == 0
        assert skip_res.skipped_cashflow_ids == ("CF-SCEN-SWP",)

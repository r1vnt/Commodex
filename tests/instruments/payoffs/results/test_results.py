"""Synthetic results payoff tests."""
from __future__ import annotations
from decimal import Decimal
import pytest
from commodex.instruments.observables.types import ObservationReference
from commodex.instruments.payoffs.enums import EvaluationMode, EvaluationStatus
from commodex.instruments.payoffs.results import (
    ConditionalResultComponent,
    ConsumedObservationRecord,
    DiagnosticSeverity,
    EntitlementResultComponent,
    IncompatibleAggregationError,
    MonetaryResultComponent,
    PayoffDiagnostic,
    PayoffResult as StructuredPayoffResult,
    PhysicalResultComponent,
    PositionResultComponent,
    QuantityResultComponent,
    ScalarResultComponent,
    ScenarioResultEntry,
    ScenarioResultSet,
    ServiceResultComponent,
    aggregate_monetary_components,
    aggregate_payoff_results,
    aggregate_quantity_components,
    build_composite_result,
    build_partial_result,
    build_unresolved_result,
    group_compatible_components,
    validate_payoff_result,
)
from commodex.instruments.payoffs.settlement import PositionDirection
from commodex.instruments.payoffs.types import PayoffReference, PayoffRequirement


def test_structured_payoff_results_section_33_4_heterogeneous_and_strict_aggregation() -> None:
    ref = PayoffReference(payoff_id="hybrid_power_deal", payoff_type="composite", currency="USD")
    obs_rec = ConsumedObservationRecord(
        observation_reference=ObservationReference(observation_id="OBS_PWR_001", currency="EUR", unit="MWh"),
        observation_revision=2,
        observation_status="final",
    )

    # Section 33.4 exact example: USD 100,000 + EUR 50,000 + delivery of 10,000 MWh
    c_usd = MonetaryResultComponent(component_id="leg_usd", leg_id="L1", amount=Decimal("100000"), currency="USD", observation_revisions=(("OBS_USD", 1),))
    c_eur = MonetaryResultComponent(component_id="leg_eur", leg_id="L2", amount=Decimal("50000"), currency="EUR", observation_revisions=(("OBS_EUR", 2),))
    c_mwh = PhysicalResultComponent(component_id="leg_pwr", leg_id="L3", commodity_reference="DE_BASELOAD", quantity=Decimal("10000"), unit="MWh")

    comp_result = build_composite_result(
        payoff_reference=ref,
        components=(c_usd, c_eur, c_mwh),
        evaluation_mode=EvaluationMode.REALISED,
        consumed_observations=(obs_rec,),
        diagnostics=(PayoffDiagnostic(code="OK", message="Evaluated 3 heterogeneous legs", severity=DiagnosticSeverity.INFO),),
        context_fingerprint="sha256:ctx123",
    )
    assert len(comp_result.components) == 3
    assert comp_result.currencies == ("USD", "EUR")
    assert comp_result.leg_ids == ("L1", "L2", "L3")
    assert comp_result.is_complete and comp_result.is_realised and not comp_result.is_zero
    assert validate_payoff_result(comp_result).is_valid

    # Grouping preserves 3 separate buckets without forcing unauthorised conversion
    grouped = group_compatible_components(comp_result.components)
    assert grouped.total_bucket_count == 3
    assert len(grouped.monetary_totals) == 2 and len(grouped.physical_totals) == 1

    # Direct monetary aggregation across USD + EUR WITHOUT FX MUST fail
    with pytest.raises(IncompatibleAggregationError, match="Incompatible currencies"):
        aggregate_monetary_components((c_usd, c_eur))

    # Direct monetary aggregation including physical MWh MUST fail
    with pytest.raises(IncompatibleAggregationError, match="non-monetary"):
        aggregate_monetary_components((c_usd, c_mwh))

    # Authorised FX conversion succeeds cleanly: 100,000 + 50,000 * 1.10 = 155,000 USD
    conv_total = aggregate_monetary_components((c_usd, c_eur), target_currency="USD", fx_rates={"EUR/USD": Decimal("1.10")})
    assert conv_total.currency == "USD" and conv_total.amount == Decimal("155000.00")

    # Incompatible quantity units (bbl vs MWh) MUST fail
    with pytest.raises(IncompatibleAggregationError, match="Incompatible quantity units"):
        aggregate_quantity_components((c_mwh, QuantityResultComponent(component_id="q_bbl", quantity=Decimal("100"), unit="bbl")))

    # Distinguish ZERO from UNRESOLVED (Section 33.4)
    zero_res = StructuredPayoffResult(
        payoff_reference=ref,
        evaluation_status=EvaluationStatus.COMPLETE,
        evaluation_mode=EvaluationMode.REALISED,
        components=(MonetaryResultComponent(component_id="z", amount=Decimal("0"), currency="USD"),),
    )
    req_missing = PayoffRequirement(requirement_id="REQ1", input_name="SETTLE_PX")
    unres = build_unresolved_result(payoff_reference=ref, outstanding_requirements=(req_missing,))
    part = build_partial_result(payoff_reference=ref, known_components=(c_usd,), outstanding_requirements=(req_missing,))
    assert zero_res.is_zero
    assert unres.is_unresolved and not unres.is_zero
    assert part.is_partial and not part.is_zero

    # Distinguish REALISED from SIMULATED/SCENARIO and reject mixed-mode aggregation
    sim_res = StructuredPayoffResult(
        payoff_reference=ref,
        evaluation_status=EvaluationStatus.COMPLETE,
        evaluation_mode=EvaluationMode.SIMULATED,
        components=(
            ScalarResultComponent(component_id="sc", value=Decimal("12.5"), unit="HDD"),
            EntitlementResultComponent(component_id="en", entitlement_reference="EUA", quantity=Decimal("10"), unit="tCO2e"),
            PositionResultComponent(component_id="po", underlying_reference="WTI_27Z", direction=PositionDirection.LONG, quantity=Decimal("5"), contractual_entry_price=Decimal("75")),
            ServiceResultComponent(component_id="sv", service_type="pipeline", facility_reference="PIPE_1", quantity=Decimal("50"), unit="MMBtu"),
            ConditionalResultComponent(component_id="co", condition_reference="COND_1", possible_components=(c_usd, c_eur), selected_component=c_usd),
        ),
    )
    assert sim_res.is_simulated_or_scenario and not sim_res.is_realised
    sc_set = ScenarioResultSet(set_id="MC_1", entries=(ScenarioResultEntry(scenario_id="path_1", result=sim_res),))
    assert not sc_set.is_realised and sc_set.get("path_1") == sim_res

    with pytest.raises(ValueError, match="SCENARIO or SIMULATED"):
        ScenarioResultEntry(scenario_id="bad_realised", result=zero_res)

    with pytest.raises(IncompatibleAggregationError, match="mixed evaluation modes"):
        aggregate_payoff_results((zero_res, sim_res))

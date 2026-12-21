"""Synthetic settlement payoff tests."""
from __future__ import annotations
from decimal import Decimal
from commodex.core.conventions.enums import RoundingMode
from commodex.instruments.payoffs.enums import EvaluationMode, EvaluationStatus, PayoffOutcomeType
from commodex.instruments.payoffs.settlement import (
    CashSettlementOutcome,
    ConditionalSettlementOutcome,
    EntitlementSettlementOutcome,
    HybridSettlementOutcome,
    InstrumentCreationOutcome,
    NoFurtherObligationOutcome,
    PhysicalSettlementOutcome,
    PositionCreationOutcome,
    PositionDirection,
    ProvisionalSettlementOutcome,
    ResidualSettlementOutcome,
    ServiceSettlementOutcome,
    apply_settlement_rounding,
    convert_cash_settlement_currency,
    map_payoff_result_to_settlement_outcome,
    validate_settlement_outcome,
)
from commodex.instruments.payoffs.types import PayoffResult as CorePayoffResult


def test_settlement_outcomes_section_32_2_example_rounding_fx_and_mapping() -> None:
    # Exact Section 32.2 PositionCreationOutcome example
    pos = PositionCreationOutcome(
        underlying_reference="FUTURE.CRUDE.2027Z",
        direction=PositionDirection.LONG,
        quantity=Decimal("10"),
        contractual_entry_price=Decimal("75"),
        price_currency="USD",
        clearing_convention_reference="CME_FUTURES_EXERCISE",
    )
    assert pos.direction is PositionDirection.LONG and pos.quantity == Decimal("10") and pos.contractual_entry_price == Decimal("75")
    assert validate_settlement_outcome(pos).is_valid

    # Hybrid physical + cash + entitlement + instrument + service + provisional + residual + no obligation
    cash = CashSettlementOutcome(outcome_id="c1", amount=Decimal("1234.567"), currency="USD", payment_schedule_reference="T+2")
    rounded_cash = apply_settlement_rounding(cash, decimals=2, rounding_mode=RoundingMode.HALF_UP)
    assert isinstance(rounded_cash, CashSettlementOutcome) and rounded_cash.amount == Decimal("1234.57")

    eur_cash = convert_cash_settlement_currency(rounded_cash, target_currency="EUR", fx_rate=Decimal("0.90"), fx_reference="ECB_FIX", round_decimals=2)
    assert eur_cash.currency == "EUR" and eur_cash.amount == Decimal("1111.11") and eur_cash.fx_reference == "ECB_FIX"

    phys = PhysicalSettlementOutcome(outcome_id="p1", commodity_reference="BRENT", quantity=Decimal("1000"), unit="bbl", delivery_location="SULLOM_VOE")
    ent = EntitlementSettlementOutcome(outcome_id="e1", entitlement_reference="EUA", quantity=Decimal("100"), unit="tCO2e", registry_reference="EU_ETS")
    inst = InstrumentCreationOutcome(outcome_id="i1", instrument_template_reference="SWAP_WTI_2027", instrument_kind="swap", direction=PositionDirection.LONG, quantity=Decimal("50000"), unit="bbl")
    svc = ServiceSettlementOutcome(outcome_id="s1", service_type="storage_capacity", facility_reference="FAC_A", quantity=Decimal("250"), unit="MWh")
    hybrid = HybridSettlementOutcome(outcome_id="h1", outcomes=(cash, phys, ent))
    prov = ProvisionalSettlementOutcome(outcome_id="pr1", provisional_outcome=hybrid, finalisation_trigger="FINAL_ASSAY")
    res = ResidualSettlementOutcome(outcome_id="rs1", original_outcome_id="p1", residual_outcome=phys, discharged_fraction=Decimal("0.4"))
    cond = ConditionalSettlementOutcome(outcome_id="cd1", condition_reference="DISRUPTION", possible_outcomes=(cash, phys))
    none_out = NoFurtherObligationOutcome(outcome_id="n1")

    for o in (hybrid, prov, res, inst, svc, none_out):
        assert validate_settlement_outcome(o).is_valid
    assert validate_settlement_outcome(cond).issues[0].code == "UNRESOLVED_CONDITIONAL_OUTCOME"

    # Mapping CorePayoffResult -> SettlementOutcome
    mapped_cash = map_payoff_result_to_settlement_outcome(
        CorePayoffResult(payoff_id="swap_1", status=EvaluationStatus.COMPLETE, outcome_type=PayoffOutcomeType.CASH, mode=EvaluationMode.REALISED, value=Decimal("50000"), currency="USD")
    )
    assert isinstance(mapped_cash, CashSettlementOutcome) and mapped_cash.amount == Decimal("50000")
    mapped_zero_none = map_payoff_result_to_settlement_outcome(
        CorePayoffResult(payoff_id="opt_exp", status=EvaluationStatus.COMPLETE, outcome_type=PayoffOutcomeType.CASH, mode=EvaluationMode.REALISED, value=Decimal("0"), currency="USD"),
        treat_zero_as_no_obligation=True,
    )
    assert isinstance(mapped_zero_none, NoFurtherObligationOutcome)

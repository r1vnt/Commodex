from datetime import date
from decimal import Decimal

import pytest

from commodex.core.conventions import settlement
from commodex.core.conventions.settlement import (
    CashObligation,
    FinalObligationKind,
    FinalSettlementConvention,
    FinalSettlementInstrument,
    FinalSettlementMechanism,
    PhysicalObligation,
    PositionSide,
    RequiredObligationSpec,
    SettlementConvention,
    SettlementElection,
    SettlementEvent,
    SettlementMethod,
    SettlementPeriod,
    assemble_final_settlement,
    default_final_settlement_convention,
    final,
    futures_position_instruction,
    validate_final_obligations,
)


@pytest.mark.parametrize("name", final.__all__)
def test_public_exports(name):
    assert name in settlement.__all__
    assert getattr(settlement, name) is getattr(final, name)


def test_all_eight_instrument_archetypes_have_default_conventions():
    expected = {
        FinalSettlementInstrument.CASH_SETTLED_FUTURE: (
            FinalSettlementMechanism.FINAL_VARIATION,
            True,
        ),
        FinalSettlementInstrument.PHYSICAL_FUTURE: (
            FinalSettlementMechanism.PHYSICAL_DELIVERY_AND_PAYMENT,
            True,
        ),
        FinalSettlementInstrument.COMMODITY_SWAP: (
            FinalSettlementMechanism.CONTRACTUAL_CASH_PAYMENT,
            False,
        ),
        FinalSettlementInstrument.AVERAGE_PRICE_OPTION: (
            FinalSettlementMechanism.AVERAGE_PRICE_PAYOFF,
            False,
        ),
        FinalSettlementInstrument.FUTURES_OPTION: (
            FinalSettlementMechanism.CASH_OR_FUTURES_POSITION,
            False,
        ),
        FinalSettlementInstrument.PHYSICAL_FORWARD: (
            FinalSettlementMechanism.PHYSICAL_DELIVERY_AND_PAYMENT,
            False,
        ),
        FinalSettlementInstrument.BASIS_SWAP: (
            FinalSettlementMechanism.BASIS_DIFFERENTIAL,
            False,
        ),
        FinalSettlementInstrument.COMMODITY_LINKED_NOTE: (
            FinalSettlementMechanism.REDEMPTION_CALCULATION,
            False,
        ),
    }
    assert set(FinalSettlementInstrument) == set(expected)
    for instrument, (mechanism, needs_prior_vm) in expected.items():
        conv = default_final_settlement_convention(instrument)
        assert conv.instrument_type is instrument
        assert conv.mechanism is mechanism
        assert conv.requires_prior_variation_reference is needs_prior_vm
        assert conv.event is SettlementEvent.FINAL_SETTLEMENT
        assert conv.delegates_payoff_to_instrument is True
        projected = conv.to_settlement_convention()
        assert isinstance(projected, SettlementConvention)
        assert projected.parameters["instrument_type"] == instrument.value
        assert projected.parameters["final_mechanism"] == mechanism.value


@pytest.mark.parametrize(
    "interim_event",
    [
        SettlementEvent.DAILY_VARIATION,
        SettlementEvent.INTRADAY_VARIATION,
        SettlementEvent.PROVISIONAL_SETTLEMENT,
        SettlementEvent.PREMIUM_SETTLEMENT,
    ],
)
def test_final_convention_rejects_interim_events(interim_event):
    with pytest.raises(ValueError, match="interim event"):
        FinalSettlementConvention(
            convention_id="BAD",
            version="1",
            instrument_type=FinalSettlementInstrument.CASH_SETTLED_FUTURE,
            mechanism=FinalSettlementMechanism.FINAL_VARIATION,
            method=SettlementMethod.CASH,
            event=interim_event,
            required_obligations=(
                RequiredObligationSpec(FinalObligationKind.FINAL_VARIATION, "final_vm"),
            ),
        )


def test_physical_future_and_forward_require_both_delivery_and_payment():
    conv = default_final_settlement_convention(FinalSettlementInstrument.PHYSICAL_FUTURE)
    assert conv.requires_physical_delivery is True
    assert conv.requires_cash_obligation is True

    delivery_period = SettlementPeriod(date(2026, 6, 1), date(2026, 7, 1))
    phys = PhysicalObligation(
        obligation_id="phys-1",
        contract_id="CLM26",
        payer_id="seller",
        receiver_id="buyer",
        due_date=date(2026, 6, 1),
        convention_id=conv.convention_id,
        reference_version=conv.version,
        quantity=Decimal("1000"),
        quantity_unit="bbl",
        commodity_id="WTI",
        delivery_location="CUSHING-OK",
        delivery_period=delivery_period,
    )
    cash = CashObligation(
        obligation_id="inv-1",
        contract_id="CLM26",
        payer_id="buyer",
        receiver_id="seller",
        due_date=date(2026, 6, 20),
        convention_id=conv.convention_id,
        reference_version=conv.version,
        amount=Decimal("75000.00"),
        currency="USD",
    )

    with pytest.raises(ValueError, match="delivery_payment"):
        validate_final_obligations(conv, obligations=[phys])
    with pytest.raises(ValueError, match="commodity_delivery"):
        validate_final_obligations(conv, obligations=[cash])

    result = assemble_final_settlement(
        conv,
        settlement_date=date(2026, 6, 1),
        obligations=[phys, cash],
    )
    assert result.event is SettlementEvent.FINAL_SETTLEMENT
    assert result.physical_obligations == (phys,)
    assert result.cash_obligations == (cash,)
    assert result.metadata["instrument_type"] == "physical_future"


def test_futures_option_cash_or_futures_position_and_unexercised():
    conv = default_final_settlement_convention(FinalSettlementInstrument.FUTURES_OPTION)
    assert conv.supports_futures_position_creation is True
    assert conv.choice_groups == frozenset({"futures_option_discharge"})

    # 1. Unexercised / OTM option discharges cleanly with no obligations or election.
    unexercised = assemble_final_settlement(
        conv,
        settlement_date=date(2026, 5, 18),
        exercised=False,
    )
    assert unexercised.obligations == ()
    assert unexercised.instructions == ()
    assert unexercised.metadata["exercised"] is False

    # 2. Exercised into an underlying futures position.
    pos_inst = futures_position_instruction(
        instruction_id="inst-1",
        obligation_id="ob-1",
        contract_id="LO-C75",
        underlying_contract_id="CLM26",
        side=PositionSide.LONG,
        contracts=5,
        strike_price=Decimal("75.00"),
        due_date=date(2026, 5, 18),
        payer_id="option-writer",
        receiver_id="option-holder",
        convention_id=conv.convention_id,
        reference_version=conv.version,
    )
    election_futures = SettlementElection(
        election_id="el-1",
        contract_id="LO-C75",
        electing_party_id="option-holder",
        elected_method=SettlementMethod.IN_KIND,
        election_date=date(2026, 5, 18),
    )
    # Missing election rejected when exercised on optional convention
    with pytest.raises(ValueError, match="SettlementElection"):
        assemble_final_settlement(conv, settlement_date=date(2026, 5, 18), instructions=[pos_inst])

    res_fut = assemble_final_settlement(
        conv,
        settlement_date=date(2026, 5, 18),
        instructions=[pos_inst],
        election=election_futures,
    )
    assert res_fut.method is SettlementMethod.IN_KIND
    assert res_fut.instructions == (pos_inst,)

    # 3. Exercised into cash payoff.
    cash_ob = CashObligation(
        obligation_id="cash-1",
        contract_id="LO-C75",
        payer_id="option-writer",
        receiver_id="option-holder",
        due_date=date(2026, 5, 19),
        convention_id=conv.convention_id,
        reference_version=conv.version,
        amount=Decimal("2500.00"),
        currency="USD",
    )
    election_cash = SettlementElection(
        election_id="el-2",
        contract_id="LO-C75",
        electing_party_id="option-holder",
        elected_method=SettlementMethod.CASH,
        election_date=date(2026, 5, 18),
    )
    res_cash = assemble_final_settlement(
        conv,
        settlement_date=date(2026, 5, 19),
        obligations=[cash_ob],
        election=election_cash,
    )
    assert res_cash.method is SettlementMethod.CASH
    assert res_cash.cash_obligations == (cash_ob,)

    # 4. Supplying BOTH cash AND futures position violates mutually exclusive choice group.
    with pytest.raises(ValueError, match="exactly one"):
        validate_final_obligations(
            conv,
            obligations=[cash_ob],
            instructions=[pos_inst],
            election=election_cash,
        )


def test_commodity_linked_note_and_cash_only_rejects_physical():
    note_conv = default_final_settlement_convention(
        FinalSettlementInstrument.COMMODITY_LINKED_NOTE,
        convention_id="GOLD-CLN-2026",
        version="1.0",
    )
    redemption = CashObligation(
        obligation_id="red-1",
        contract_id="CLN-AU-2026",
        payer_id="issuer",
        receiver_id="noteholder",
        due_date=date(2026, 12, 15),
        convention_id="GOLD-CLN-2026",
        reference_version="1.0",
        amount=Decimal("1085000.00"),
        currency="USD",
    )
    res = assemble_final_settlement(
        note_conv,
        settlement_date=date(2026, 12, 15),
        obligations=[redemption],
    )
    assert res.cash_obligations == (redemption,)

    phys = PhysicalObligation(
        obligation_id="phys-bad",
        contract_id="CLN-AU-2026",
        payer_id="issuer",
        receiver_id="noteholder",
        due_date=date(2026, 12, 15),
        convention_id="GOLD-CLN-2026",
        reference_version="1.0",
        quantity=Decimal("100"),
        quantity_unit="troy_oz",
        commodity_id="GOLD",
        delivery_location="LONDON-VAULT",
        delivery_period=SettlementPeriod(date(2026, 12, 15), date(2026, 12, 16)),
    )
    with pytest.raises(ValueError, match="not permitted under cash-only"):
        validate_final_obligations(note_conv, obligations=[phys])

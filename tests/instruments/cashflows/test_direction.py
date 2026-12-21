"""Unit tests for payment-direction conventions, party-perspective signing, and negative-price reversal."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from commodex.instruments.cashflows import (
    CashFlow,
    CashFlowAmount,
    CashFlowDirection,
    CashFlowId,
    CashFlowStatus,
    CashFlowType,
    CurrencyCode,
    DirectionalObligation,
    InstrumentId,
    Money,
    PartyReference,
    apply_direction,
    direction_for_party,
    resolve_signed_obligation,
    signed_amount_for_party,
    validate_party_direction_consistency,
    validate_signed_direction_consistency,
)

BUYER = PartyReference(party_id="PARTY-BUYER", role="buyer")
SELLER = PartyReference(party_id="PARTY-SELLER", role="seller")
COUNTERPARTY = PartyReference(party_id="PARTY-SWAP-CP", role="counterparty")
THIRD_PARTY = PartyReference(party_id="PARTY-OBSERVER", role="observer")


class TestBuyerPerspectiveTable:
    def test_buyer_pays_invoice_is_negative(self) -> None:
        obl = DirectionalObligation(
            magnitude=Decimal("50000"),
            currency="USD",
            payer=BUYER,
            receiver=SELLER,
        )
        assert obl.direction_for(BUYER) is CashFlowDirection.PAY
        assert obl.signed_amount_for(BUYER) == Decimal("-50000")
        assert obl.money_for(BUYER) == Money(Decimal("-50000"), "USD")
        # Seller's exact mirror image
        assert obl.direction_for(SELLER) is CashFlowDirection.RECEIVE
        assert obl.signed_amount_for(SELLER) == Decimal("50000")

    def test_buyer_receives_rebate_is_positive(self) -> None:
        obl = DirectionalObligation(
            magnitude=Decimal("1250"),
            currency="USD",
            payer=SELLER,
            receiver=BUYER,
        )
        assert obl.direction_for(BUYER) is CashFlowDirection.RECEIVE
        assert obl.signed_amount_for(BUYER) == Decimal("1250")
        assert obl.signed_amount_for(SELLER) == Decimal("-1250")

    def test_buyer_receives_derivative_settlement_is_positive(self) -> None:
        obl = DirectionalObligation.from_party_signed_amount(
            Decimal("18500"),
            "EUR",
            perspective_party=BUYER,
            counterparty=COUNTERPARTY,
        )
        assert obl.payer == COUNTERPARTY
        assert obl.receiver == BUYER
        assert obl.magnitude == Decimal("18500")
        assert obl.direction_for(BUYER) is CashFlowDirection.RECEIVE
        assert obl.signed_amount_for(BUYER) == Decimal("18500")

    def test_buyer_pays_option_premium_is_negative(self) -> None:
        obl = DirectionalObligation.from_party_signed_amount(
            Decimal("-4200"),
            "USD",
            perspective_party=BUYER,
            counterparty=SELLER,
        )
        assert obl.payer == BUYER
        assert obl.receiver == SELLER
        assert obl.magnitude == Decimal("4200")
        assert obl.direction_for(BUYER) is CashFlowDirection.PAY
        assert obl.signed_amount_for(BUYER) == Decimal("-4200")


class TestNegativeCommodityPriceReversal:
    def test_negative_power_price_reverses_payer_and_receiver(self) -> None:
        # 100 MWh delivered at -25 EUR/MWh => calculated commercial invoice is -2,500 EUR
        quantity_mwh = Decimal("100")
        negative_price = Decimal("-25")
        calculated_invoice = quantity_mwh * negative_price  # -2500 EUR

        obl = resolve_signed_obligation(
            calculated_invoice,
            "EUR",
            nominal_payer=BUYER,
            nominal_receiver=SELLER,
        )
        assert obl.magnitude == Decimal("2500")
        assert obl.payer == SELLER
        assert obl.receiver == BUYER
        assert obl.reversed_by_negative_outcome is True
        # From buyer's perspective: receiving payment for taking negatively priced power -> positive
        assert obl.direction_for(BUYER) is CashFlowDirection.RECEIVE
        assert obl.signed_amount_for(BUYER) == Decimal("2500")
        assert obl.money_for(BUYER) == Money(Decimal("2500"), "EUR")
        # From seller's perspective: paying buyer -> negative
        assert obl.direction_for(SELLER) is CashFlowDirection.PAY
        assert obl.signed_amount_for(SELLER) == Decimal("-2500")

    def test_positive_and_zero_outcomes_preserve_nominal_parties(self) -> None:
        pos = resolve_signed_obligation(
            Decimal("3000"),
            "EUR",
            nominal_payer=BUYER,
            nominal_receiver=SELLER,
        )
        assert pos.payer == BUYER
        assert pos.receiver == SELLER
        assert pos.reversed_by_negative_outcome is False
        assert pos.signed_amount_for(BUYER) == Decimal("-3000")

        zero = resolve_signed_obligation(
            Decimal("0"),
            "EUR",
            nominal_payer=BUYER,
            nominal_receiver=SELLER,
        )
        assert zero.magnitude == Decimal("0")
        assert zero.reversed_by_negative_outcome is False
        assert zero.direction_for(BUYER) is CashFlowDirection.NEUTRAL
        assert zero.signed_amount_for(BUYER) == Decimal("0")
        assert zero.signed_amount_for(SELLER) == Decimal("0")

    def test_reversed_method_flips_obligation(self) -> None:
        obl = DirectionalObligation(magnitude=Decimal("500"), currency="USD", payer=BUYER, receiver=SELLER)
        rev = obl.reversed()
        assert rev.payer == SELLER
        assert rev.receiver == BUYER
        assert rev.signed_amount_for(BUYER) == Decimal("500")


class TestDirectionConsistencyValidation:
    def test_rejects_inconsistent_signed_amount_and_direction(self) -> None:
        validate_signed_direction_consistency(Decimal("100"), CashFlowDirection.RECEIVE)
        validate_signed_direction_consistency(Decimal("-100"), CashFlowDirection.PAY)
        validate_signed_direction_consistency(Decimal("0"), CashFlowDirection.NEUTRAL)
        validate_signed_direction_consistency(
            Decimal("0"), CashFlowDirection.PAY, allow_zero_directional=True
        )

        with pytest.raises(ValueError, match="Inconsistent signed_amount"):
            validate_signed_direction_consistency(Decimal("-100"), CashFlowDirection.RECEIVE)
        with pytest.raises(ValueError, match="Inconsistent signed_amount"):
            validate_signed_direction_consistency(Decimal("100"), CashFlowDirection.PAY)
        with pytest.raises(ValueError, match="Inconsistent signed_amount"):
            validate_signed_direction_consistency(Decimal("100"), CashFlowDirection.NEUTRAL)
        with pytest.raises(ValueError, match="Inconsistent signed_amount"):
            validate_signed_direction_consistency(Decimal("0"), CashFlowDirection.PAY)

    def test_rejects_negative_magnitude_with_direction_or_obligation(self) -> None:
        with pytest.raises(ValueError, match="magnitude must be >= 0"):
            apply_direction(Decimal("-10"), CashFlowDirection.PAY)
        with pytest.raises(ValueError, match="magnitude must be >= 0"):
            DirectionalObligation(magnitude=Decimal("-10"), currency="USD", payer=BUYER, receiver=SELLER)

    def test_party_direction_consistency_and_unrelated_party_checks(self) -> None:
        validate_party_direction_consistency(
            CashFlowDirection.PAY,
            perspective_party=BUYER,
            payer=BUYER,
            receiver=SELLER,
            magnitude=Decimal("100"),
        )
        with pytest.raises(ValueError, match="conflicts with party"):
            validate_party_direction_consistency(
                CashFlowDirection.RECEIVE,
                perspective_party=BUYER,
                payer=BUYER,
                receiver=SELLER,
                magnitude=Decimal("100"),
            )
        with pytest.raises(ValueError, match="neither payer"):
            direction_for_party(THIRD_PARTY, payer=BUYER, receiver=SELLER, magnitude=Decimal("100"))
        with pytest.raises(ValueError, match="neither payer"):
            signed_amount_for_party(Decimal("100"), THIRD_PARTY, payer=BUYER, receiver=SELLER)
        with pytest.raises(ValueError, match="cannot both be"):
            DirectionalObligation(magnitude=Decimal("100"), currency="USD", payer=BUYER, receiver=BUYER)


class TestCashFlowPartyPerspectiveIntegration:
    def test_cashflow_party_perspective_helpers(self) -> None:
        cf = CashFlow(
            cashflow_id=CashFlowId("CF-PWR-NEG-1"),
            instrument_id=InstrumentId("INST-PWR-1"),
            cashflow_type=CashFlowType.COMMODITY_PAYMENT,
            amount=CashFlowAmount.known(Decimal("2500"), "EUR"),
            currency=CurrencyCode("EUR"),
            direction=CashFlowDirection.RECEIVE,
            payment_date=date(2026, 5, 10),
            payer=SELLER,
            receiver=BUYER,
        )
        assert cf.direction_for_party(BUYER) is CashFlowDirection.RECEIVE
        assert cf.signed_amount_for_party(BUYER) == Decimal("2500")
        assert cf.money_for_party(BUYER) == Money(Decimal("2500"), "EUR")
        assert cf.direction_for_party(SELLER) is CashFlowDirection.PAY
        assert cf.signed_amount_for_party(SELLER) == Decimal("-2500")
        assert cf.money_for_party(SELLER) == Money(Decimal("-2500"), "EUR")

        # Unresolved cashflow returns None for party-relative signed amount/money
        unres_cf = CashFlow(
            cashflow_id=CashFlowId("CF-UNRES-1"),
            instrument_id=InstrumentId("INST-PWR-1"),
            cashflow_type=CashFlowType.COMMODITY_PAYMENT,
            amount=CashFlowAmount.unresolved("EUR", reason="pending_meter_data"),
            currency=CurrencyCode("EUR"),
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 5, 10),
            payer=BUYER,
            receiver=SELLER,
            status=CashFlowStatus.UNRESOLVED,
        )
        assert unres_cf.direction_for_party(BUYER) is CashFlowDirection.PAY
        assert unres_cf.signed_amount_for_party(BUYER) is None
        assert unres_cf.money_for_party(BUYER) is None

    def test_cashflow_rejects_same_payer_and_receiver_for_nonzero_amount(self) -> None:
        with pytest.raises(ValueError, match="cannot both be"):
            CashFlow(
                cashflow_id=CashFlowId("CF-SELF-1"),
                instrument_id=InstrumentId("INST-1"),
                cashflow_type=CashFlowType.FIXED,
                amount=CashFlowAmount.known(Decimal("100"), "USD"),
                currency=CurrencyCode("USD"),
                direction=CashFlowDirection.PAY,
                payment_date=date(2026, 5, 10),
                payer=BUYER,
                receiver=BUYER,
            )

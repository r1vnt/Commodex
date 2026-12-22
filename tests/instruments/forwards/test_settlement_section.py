"""Section 11: forward settlement."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from commodex.core.conventions.quantity.tolerances import QuantityToleranceRule
from commodex.core.units.currencies import FXFixing
from commodex.instruments.cashflows.aggregation import NettingAgreementRule, NettingType
from commodex.instruments.cashflows.money import Money
from commodex.instruments.forwards import (
    CommodityReference,
    ForwardContext,
    ForwardDeliveryTerms,
    ForwardInstrument,
    ForwardQuantityTerms,
    ForwardSettlementTerms,
    ForwardValidationError,
    SpecificationReference,
)
from commodex.instruments.forwards import contracts as c
from commodex.instruments.forwards import pricing as p
from commodex.instruments.forwards import settlement as s
from commodex.instruments.forwards.delivery import (
    DeliveryWindow,
    ForwardDelivery,
    ForwardDeliveryObligation,
)
from commodex.instruments.forwards.delivery.status import ForwardDeliveryStatus
from commodex.instruments.forwards.quantities import QuantityAmount
from commodex.instruments.forwards.references import PartyReference
from commodex.instruments.observables.types import (
    ObservableReference,
    Observation,
    ObservationKey,
    ObservationValue,
)

TRADE = date(2027, 1, 1)
NOW = datetime(2027, 3, 1, tzinfo=UTC)
CTX = ForwardContext(as_of=NOW)
DAY = timedelta(days=1)
PAY = NOW.date() + 7 * DAY
QUOTE = {"currency": "USD", "quotation_unit": "USD/bbl"}
BUYER = PartyReference(party_id="BUYER", role="buyer")
SELLER = PartyReference(party_id="SELLER", role="seller")
SIDES = {"buyer": BUYER, "seller": SELLER}


def fixing(name, day):
    return c.PriceFixing(name=name, reference=ObservableReference(observable_id=name),
                         key=ObservationKey(observation_date=day))


def observation(fix, price):
    return Observation(observation_id=fix.name, observable_reference=fix.reference, observation_key=fix.key,
                       value=ObservationValue(value_type="decimal", value=Decimal(price), unit="USD/bbl",
                                              currency="USD"),
                       published_at=NOW - DAY, status="final")


A = fixing("A", TRADE + DAY)
B = fixing("B", TRADE + 2 * DAY)


def instrument(price, *, method="cash", currency="USD", quantity=10000, instrument_id="F"):
    return ForwardInstrument(
        instrument_id=instrument_id, commodity=CommodityReference(commodity_id="OIL"),
        specification=SpecificationReference(specification_id="OIL-SPEC"), trade_date=TRADE,
        quantity_terms=ForwardQuantityTerms(quantity=quantity, unit="bbl"), pricing_terms=price,
        delivery_terms=(ForwardDeliveryTerms(delivery_start=NOW.date(), delivery_end=NOW.date() + 5 * DAY)
                        if method == "physical" else ForwardDeliveryTerms()),
        settlement_terms=ForwardSettlementTerms(settlement_method=method, settlement_currency=currency),
        maturity_date=NOW.date() + 5 * DAY,
    )


def cash(strike=70, direction="buy", reference=A, **kw):
    return c.cash_settled(instrument(p.fixed_price(strike, **QUOTE), **kw), reference=reference, direction=direction)


# --------------------------------------------------------------------------- 11.1 cash settlement


class TestCashSettlement:
    def test_final_fixing_settlement_keeps_the_determination(self) -> None:
        result = s.final_settlement(cash(), CTX, settlement_id="S1", payment_date=PAY, observations=[observation(A, 78)],
                                    **SIDES)
        assert result.is_final and result.amount == Money(amount=80000, currency="USD")
        assert result.determination.reference.unit_price == 78
        flow, = result.cashflows
        assert (flow.payer, flow.receiver, flow.cashflow_type) == (SELLER, BUYER, "forward_settlement")
        # The older projection gives the same transfer.
        legacy = s.settle_forward(cash(), CTX, payment_date=PAY, observations=[observation(A, 78)], **SIDES)
        assert legacy.obligations[0].amount == 80000

    def test_average_price_settlement(self) -> None:
        average = cash(68, reference=p.average_price([A, B], **QUOTE))
        result = s.final_settlement(average, CTX, settlement_id="AVG", payment_date=PAY,
                                    observations=[observation(A, 80), observation(B, 60)], **SIDES)
        assert result.amount.amount == 10000 * (70 - 68)

    def test_missing_fixing_is_unresolved_not_zero(self) -> None:
        missing = s.final_settlement(cash(), CTX, settlement_id="S1", payment_date=PAY, **SIDES)
        zero = s.final_settlement(cash(), CTX, settlement_id="S1", payment_date=PAY,
                                  observations=[observation(A, 70)], **SIDES)
        assert not missing.is_resolved and missing.amount is None and missing.outstanding
        assert zero.amount.amount == 0 and zero.cashflows == ()

    def test_early_termination_and_periodic_types(self) -> None:
        early = s.final_settlement(cash(), CTX, settlement_id="ET", payment_date=PAY, kind="early_termination",
                                   observations=[observation(A, 78)], **SIDES)
        assert early.cashflows[0].cashflow_type == "early_termination"
        with pytest.raises(ForwardValidationError):
            s.final_settlement(cash(), CTX, settlement_id="X", payment_date=PAY, kind="provisional", **SIDES)

    def test_periodic_and_multi_leg_settle_each_commitment_separately(self) -> None:
        first, second = cash(instrument_id="JAN"), cash(instrument_id="FEB", reference=B)
        run = s.settle_periodic([first, second], CTX, settlement_id="STRIP", payment_dates={"JAN": PAY, "FEB": PAY},
                                inputs={"JAN": {"observations": [observation(A, 78)]}}, **SIDES)
        jan, feb = run.settlements
        assert jan.amount.amount == 80000 and jan.period_id == "JAN"
        assert not feb.is_resolved and run.unresolved == (feb,)
        assert run.cashflows[0].cashflow_type == "periodic_settlement"

    def test_interim_settlement_only_under_an_arrangement(self) -> None:
        arrangement = s.InterimSettlementArrangement(arrangement_id="CSA-INTERIM", kind="bilateral",
                                                     agreement_id="CSA-1")
        interim = s.InterimAmount(amount_id="I1", arrangement_id="CSA-INTERIM",
                                  amount=Money(amount=30000, currency="USD"), value_date=TRADE + 30 * DAY,
                                  source="bilateral statement")
        recorded = s.interim_settlement(cash(), arrangement, interim, **SIDES)
        assert recorded.kind == "interim" and recorded.cashflows[0].receiver == BUYER
        final = s.settle_after_interim(cash(), CTX, arrangement=arrangement, interim_amounts=[interim],
                                       settlement_id="FINAL", payment_date=PAY, observations=[observation(A, 78)],
                                       **SIDES)
        assert final.amount.amount == 50000 and final.original.amount == 80000
        other = s.InterimAmount(amount_id="I2", arrangement_id="CCP", amount=Money(amount=1, currency="USD"),
                                value_date=TRADE, source="x")
        with pytest.raises(ForwardValidationError, match="another arrangement"):
            s.settle_after_interim(cash(), CTX, arrangement=arrangement, interim_amounts=[other],
                                   settlement_id="F", payment_date=PAY, **SIDES)
        with pytest.raises(ForwardValidationError, match="clearing house"):
            s.InterimSettlementArrangement(arrangement_id="X", kind="clearing")

    def test_net_or_gross_settlement(self) -> None:
        gain = s.final_settlement(cash(70, instrument_id="F1"), CTX, settlement_id="G", payment_date=PAY,
                                  observations=[observation(A, 78)], **SIDES)
        loss = s.final_settlement(cash(80, instrument_id="F2"), CTX, settlement_id="L", payment_date=PAY,
                                  observations=[observation(A, 78)], **SIDES)
        gross = s.settle([gain, loss])
        assert len(gross.gross_payments) == 2 and gross.instructions == ()
        with pytest.raises(ForwardValidationError, match="netting agreement"):
            s.settle([gain, loss], mode="net")
        rule = NettingAgreementRule(agreement_id="MA-1", netting_type=NettingType.MULTI_TRANSACTION,
                                    enforceable=True, party_a=BUYER, party_b=SELLER)
        net = s.settle([s.under_agreement(gain, "MA-1"), s.under_agreement(loss, "MA-1")], mode="net",
                       agreements=[rule], perspective_party=BUYER)
        instruction, = net.instructions
        assert instruction.net_amount == 60000 and net.gross_payments == ()

    def test_correction_keeps_the_original(self) -> None:
        original = s.final_settlement(cash(), CTX, settlement_id="S1", payment_date=PAY,
                                      observations=[observation(A, 78)], **SIDES)
        fixed = s.correct_settlement(original, Money(amount=75000, currency="USD"), correction_id="S1-C1",
                                     payment_date=PAY + DAY, reason="benchmark republished at 77.50")
        assert fixed.amount.amount == -5000 and fixed.supersedes == "S1"
        flow, = fixed.cashflows
        assert flow.payer == BUYER and flow.metadata.revision.prior_cashflow_id == original.cashflows[0].cashflow_id
        history = s.SettlementHistory((original, fixed))
        assert history.amount_in_force("S1-C1").amount == 75000
        assert original.amount.amount == 80000
        with pytest.raises(ForwardValidationError, match="unknown settlement"):
            s.SettlementHistory((fixed,))
        report = s.reconcile_forward_settlements(history, as_of_date=PAY + 5 * DAY)
        assert len(report.obligation_positions) == 2


# --------------------------------------------------------------------------- 11.2 physical settlement


class TestPhysicalSettlement:
    def deliverable(self, price=None, **kw):
        return c.deliverable(instrument(price or p.fixed_price(70, **QUOTE), method="physical"), direction="buy",
                             **kw)

    def test_multiple_deliveries_payment_after_inspection_and_advance(self) -> None:
        contract = c.prepayment(self.deliverable(), due_date=TRADE + DAY, amount=Money(amount=100000, currency="USD"))
        terms = s.ForwardPaymentTerms(condition="inspection", lag_days=2)
        lots = [s.DeliveredLot(delivery_id="L1", quantity=6000,
                               triggers=s.PaymentTriggers(delivered_on=NOW.date(), inspected_on=NOW.date() + DAY)),
                s.DeliveredLot(delivery_id="L2", quantity=4100, triggers=s.PaymentTriggers(delivered_on=NOW.date()))]
        result = s.physical_settlement(contract, CTX, settlement_id="PHYS", lots=lots, terms=terms, **SIDES)
        first, second = result.payments
        assert result.advance.amount.amount == -100000
        assert first.original.amount == -420000 and first.amount.amount == -320000
        assert first.payment_date == NOW.date() + 3 * DAY and first.outstanding == ()
        assert second.amount.amount == -287000 and second.payment_date is None
        assert second.outstanding == ("inspection",) and result.outstanding == ("PHYS:L2:inspection",)
        assert result.quantity_variance == 100
        delivery, _ = result.deliveries
        assert (delivery.payer_reference, delivery.receiver_reference) == (SELLER, BUYER)
        assert delivery.quantity.quantity == 6000
        invoice = s.invoice_payments(result.payments, invoice_id="INV-1", invoice_date=NOW.date() + 4 * DAY, **SIDES)
        assert len(invoice.linked_cashflows) == 2

    def test_payment_against_documents_and_advance_terms(self) -> None:
        from commodex.core.conventions.payment.documentary import (
            CashAgainstDocumentsRule,
        )

        documents = CashAgainstDocumentsRule(required_documents=("bill_of_lading",), payment_lag_business_days=3)
        terms = s.ForwardPaymentTerms(condition="documents", documents=documents)
        assert terms.due_date(s.PaymentTriggers(documents_on=date(2027, 3, 1))) == date(2027, 3, 4)
        assert terms.conditions.release_blocks(delivered=True, accepted=False, inspected=False, paid=False,
                                               invoiced=False, supplied_documents=(), dvp_reference=None)[0] == (
            "bill_of_lading",)
        with pytest.raises(ForwardValidationError, match="fixed date"):
            s.ForwardPaymentTerms(condition="advance")

    def test_provisional_payment_and_final_price_adjustment(self) -> None:
        contract = self.deliverable(p.provisional_price(70, final_terms=p.indexed_price(A, **QUOTE)))
        provisional = s.provisional_settlement(contract, CTX, settlement_id="PROV", payment_date=PAY,
                                               percentage=Decimal("0.9"), **SIDES)
        assert provisional.status == "provisional" and not provisional.is_final
        assert provisional.amount.amount == -630000 and provisional.original.amount == -700000
        waiting = s.finalise_settlement(provisional, contract, CTX, adjustment_id="TRUE-UP", payment_date=PAY)
        assert not waiting.is_resolved
        done = s.finalise_settlement(provisional, contract, CTX, adjustment_id="TRUE-UP", payment_date=PAY,
                                     observations=[observation(A, 80)])
        assert done.final_amount.amount == -800000 and done.adjustment.amount.amount == -170000
        flow, = done.adjustment.cashflows
        assert (flow.payer, flow.amount.value, flow.cashflow_type) == (BUYER, 170000, "true_up")
        history = s.SettlementHistory((provisional, done.adjustment))
        assert history.amount_in_force("PROV").amount == -800000 and history.is_final("PROV")


# --------------------------------------------------------------------------- 11.3 currency


def fx(rate, day=PAY - 2 * DAY, source="ECB", base="EUR", quote="USD"):
    return FXFixing(base=base, quote=quote, rate=Decimal(rate), source=source,
                    timestamp=datetime.combine(day, datetime.min.time(), UTC), tenor="spot", methodology="reference")


class TestCurrency:
    def ndf(self):
        return c.non_deliverable(instrument(p.fixed_price(70, **QUOTE), method="non_deliverable", currency="EUR"),
                                 reference=A, direction="buy", fx_methodology="reference")

    def terms(self, **kw):
        values = {"quotation_currency": "USD", "contract_currency": "USD", "settlement_currency": "EUR",
                      "method": "floating", "rate_base": "EUR", "rate_quote": "USD", "fixing_offset_days": -2,
                      "fixing_source": "ECB"}
        values.update(kw)
        return s.CurrencyConversionTerms(**values)

    def test_usd_amount_paid_in_eur_divides_by_usd_per_eur(self) -> None:
        # C_EUR = Q (S_fix - K) / X_USD/EUR = 10,000 x (78 - 70) / 1.25
        waiting = s.settle_non_deliverable(self.ndf(), CTX, terms=self.terms(), settlement_id="NDF", payment_date=PAY,
                                           observations=[observation(A, 78)], **SIDES)
        assert waiting.outstanding == ("fx_fixing:EUR/USD@2027-03-06:ECB",) and waiting.amount is None
        # A fixing published after the knowledge cutoff is not yet known.
        early = s.settle_non_deliverable(self.ndf(), CTX, terms=self.terms(), settlement_id="NDF", payment_date=PAY,
                                         fx_fixing=fx("1.25"), observations=[observation(A, 78)], **SIDES)
        assert not early.is_resolved
        settled = s.settle_non_deliverable(self.ndf(), ForwardContext(as_of=NOW + 10 * DAY), terms=self.terms(),
                                           settlement_id="NDF", payment_date=PAY, fx_fixing=fx("1.25"),
                                           observations=[observation(A, 78)], **SIDES)
        assert settled.original == Money(amount=80000, currency="USD")
        assert settled.amount == Money(amount=64000, currency="EUR")
        record = settled.conversion
        assert (record.operation, record.rate, record.fixing_date) == ("divide", 1.25, PAY - 2 * DAY)
        assert record.convention == "EUR = USD / 1.25 (USD per EUR, floating, ECB 2027-03-06)"
        assert settled.cashflows[0].currency == "EUR"

    def test_contract_fx_path_also_keeps_the_original_amount(self) -> None:
        # No separate conversion terms: the contract converts with its own FX methodology.
        result = s.final_settlement(self.ndf(), CTX, settlement_id="OWN", payment_date=PAY,
                                    fx_fixing=fx("0.8", day=NOW.date() - DAY, base="USD", quote="EUR"),
                                    observations=[observation(A, 78)], **SIDES)
        assert result.original == Money(amount=80000, currency="USD")
        assert result.amount == Money(amount=64000, currency="EUR")
        assert (result.conversion.operation, result.conversion.rate) == ("multiply", Decimal("0.8"))

    def test_fixing_checks_and_inverse_quotes(self) -> None:
        late = ForwardContext(as_of=NOW + 10 * DAY)
        common = dict(terms=self.terms(), settlement_id="NDF", payment_date=PAY, observations=[observation(A, 78)],
                      **SIDES)
        with pytest.raises(ForwardValidationError, match="ECB"):
            s.settle_non_deliverable(self.ndf(), late, fx_fixing=fx("1.25", source="WMR"), **common)
        with pytest.raises(ForwardValidationError, match="fixes on"):
            s.settle_non_deliverable(self.ndf(), late, fx_fixing=fx("1.25", day=PAY), **common)
        inverse = s.settle_non_deliverable(self.ndf(), late, fx_fixing=fx("0.8", base="USD", quote="EUR"), **common)
        assert inverse.amount.amount == 64000

    def test_fixed_quanto_and_rounding(self) -> None:
        amount = Money(amount=Decimal("1000.005"), currency="USD")
        fixed = s.convert_amount(amount, self.terms(method="fixed", rate="1.1", fixing_offset_days=None,
                                                    fixing_source=None))
        assert fixed.record.converted.amount == Decimal("909.10") and fixed.record.method == "fixed"
        quanto = s.convert_amount(amount, self.terms(method="quanto", rate=1, rate_base="USD", rate_quote="EUR",
                                                     fixing_offset_days=None, fixing_source=None))
        assert quanto.record.converted == Money(amount=Decimal("1000.00"), currency="EUR")
        yen = s.convert_amount(amount, self.terms(settlement_currency="JPY", rate_base="USD", rate_quote="JPY",
                                                  method="fixed", rate="151.37", fixing_offset_days=None,
                                                  fixing_source=None))
        assert yen.record.converted.amount == Decimal(151371)
        with pytest.raises(ForwardValidationError, match="contract and settlement"):
            self.terms(rate_base="GBP")


# --------------------------------------------------------------------------- 11.4 collateral


class TestCollateral:
    agreement = s.CollateralAgreementReference(agreement_id="CSA-1", arrangement="bilateral", party_a=BUYER,
                                               party_b=SELLER, minimum_transfer_amount=1000)

    def test_externally_supplied_margin_becomes_transfers(self) -> None:
        im = s.InitialMarginRequirement(requirement_id="IM-1", agreement_id="CSA-1", poster=BUYER, currency="USD",
                                        required=50000, posted=20000, as_of=NOW, source="SIMM vendor")
        outcome = s.initial_margin_transfer(self.agreement, im, instrument_id="F", payment_date=PAY)
        assert outcome.net_delta == 30000 and outcome.cashflow.payer == BUYER
        vm = s.VariationMarginRequirement(requirement_id="VM-1", agreement_id="CSA-1", currency="USD",
                                          signed_for_party_a=-12000, determination_date=NOW.date(), source="CSA")
        moved = s.variation_margin_transfer(self.agreement, vm, instrument_id="F", payment_date=PAY)
        assert moved.cashflow.payer == BUYER and moved.cashflow.amount.value == 12000
        wrong = s.InitialMarginRequirement(requirement_id="IM-2", agreement_id="OTHER", poster=BUYER, currency="USD",
                                           required=1, posted=0, as_of=NOW, source="x")
        with pytest.raises(ForwardValidationError, match="another agreement"):
            s.initial_margin_transfer(self.agreement, wrong, instrument_id="F", payment_date=PAY)

    def test_non_cash_collateral_returns_and_clearing(self) -> None:
        bond = s.CollateralMovement(movement_id="C1", deliverer=SELLER, currency="USD", amount_or_value=250000,
                                    date=PAY, asset_kind="government_security", asset_identifier="US912828XX",
                                    quantity_or_par_value=250000)
        outcome = s.collateral_movement(self.agreement, bond, instrument_id="F")
        assert outcome.cashflow is None and outcome.non_cash_obligation.receiver == BUYER
        returned = s.collateral_return(self.agreement, return_id="R1", instrument_id="F", poster=BUYER,
                                       currency="USD", posted_balance=20000, requested=25000, payment_date=PAY)
        assert returned.approved_return_amount == 20000 and returned.cashflow.receiver == BUYER
        with pytest.raises(ForwardValidationError, match="clearing house"):
            s.CollateralAgreementReference(agreement_id="CCP", arrangement="centrally_cleared", party_a=BUYER,
                                           party_b=SELLER)
        outsider = PartyReference(party_id="OTHER")
        with pytest.raises(ForwardValidationError, match="not a party"):
            s.collateral_return(self.agreement, return_id="R2", instrument_id="F", poster=outsider, currency="USD",
                                posted_balance=1, requested=1, payment_date=PAY)


# --------------------------------------------------------------------------- 11.5 closeout


def open_delivery():
    window = DeliveryWindow("W", NOW + 10 * DAY, NOW + 20 * DAY)
    obligation = ForwardDeliveryObligation("OB1", "F", QuantityAmount(10000, "bbl"), window, "TERM",
                                           tolerance=QuantityToleranceRule.symmetric_percentage(Decimal("0.05")))
    return ForwardDelivery.open(obligation)


class TestCloseout:
    def amount(self, value=150000, basis="agreed", **kw):
        return s.CloseoutAmount(amount_id="TERM", basis=basis, amount=Money(amount=value, currency="USD"),
                                determined_by="both parties", determined_at=NOW, **kw)

    def closeout(self, **kw):
        values = {"closeout_id": "CO-1", "instrument_id": "F", "direction": "buy", "closeout_date": NOW.date(),
                      "effective_at": NOW, "payment_date": PAY, "amounts": (self.amount(),),
                      "outstanding_payments": (s.OutstandingPayment(obligation_id="UNPAID-JAN",
                                                                 amount=Money(amount=-40000, currency="USD")),),
                      "outstanding_deliveries": (open_delivery(),)}
        values.update(kw)
        return s.ForwardCloseout(**values)

    def test_mark_to_market_is_not_a_closeout_payment(self) -> None:
        mark = s.MarkToMarket(valuation_id="MTM", amount=Money(amount=150000, currency="USD"), as_of=NOW,
                              provider="desk")
        assert mark.is_payment is False
        with pytest.raises(ForwardValidationError, match="mark-to-market"):
            s.CloseoutAmount(amount_id="X", basis="agreed", amount=mark, determined_by="desk", determined_at=NOW)
        with pytest.raises(ForwardValidationError, match="replacement transactions"):
            self.amount(basis="replacement")

    def test_full_closeout_gross_unless_netting_applies(self) -> None:
        gross = s.close_out(self.closeout(), **SIDES)
        assert not gross.netted and len(gross.cashflows) == 2
        assert {(f.payer, f.amount.value) for f in gross.cashflows} == {(SELLER, 150000), (BUYER, 40000)}
        rule = NettingAgreementRule(agreement_id="MA-1", netting_type=NettingType.MULTI_TRANSACTION,
                                    enforceable=True, party_a=BUYER, party_b=SELLER)
        net = s.close_out(self.closeout(netting_agreement=rule), **SIDES)
        flow, = net.cashflows
        assert (flow.payer, flow.amount.value, flow.cashflow_type) == (SELLER, 110000, "closeout")
        extinguished, = net.extinguished
        assert extinguished.status(as_of=NOW) == ForwardDeliveryStatus.EXTINGUISHED

    def test_partial_closeout_and_replacement_references(self) -> None:
        with pytest.raises(ForwardValidationError, match="terminated quantity"):
            self.closeout(terminated_fraction="0.4", delivery_treatment="retain")
        partial = s.close_out(self.closeout(
            terminated_fraction="0.4", terminated_quantity=QuantityAmount(4000, "bbl"), delivery_treatment="retain",
            amounts=(self.amount(60000, basis="replacement", replacement_transaction_ids=("RPL-9",)),),
        ), **SIDES)
        assert partial.amendment.kind == "partial_termination" and partial.amendment.quantity.magnitude == 4000
        assert partial.retained and not partial.extinguished
        assert partial.replacement_transaction_ids == ("RPL-9",)
        assert partial.cashflows[0].metadata.attributes["closeout_component_kind"] == "partial_termination"

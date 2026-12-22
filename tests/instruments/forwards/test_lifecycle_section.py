"""Section 12: forward-specific lifecycle events."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from commodex.core.conventions.quantity.tolerances import QuantityToleranceRule
from commodex.instruments.base.enums import ObligationType
from commodex.instruments.base.types import InstrumentObligation
from commodex.instruments.cashflows.money import Money
from commodex.instruments.forwards import (
    CommodityReference,
    ForwardDeliveryTerms,
    ForwardInstrument,
    ForwardQuantityTerms,
    ForwardSettlementTerms,
    ForwardValidationError,
    SpecificationReference,
)
from commodex.instruments.forwards import lifecycle as lc
from commodex.instruments.forwards import pricing as p
from commodex.instruments.forwards import settlement as s
from commodex.instruments.forwards.delivery import (
    DeliveryWindow,
    ForwardDelivery,
    ForwardDeliveryObligation,
)
from commodex.instruments.forwards.delivery.status import ForwardDeliveryStatus
from commodex.instruments.forwards.flexibility.rights import ChoiceElection
from commodex.instruments.forwards.periods import ForwardPeriods
from commodex.instruments.forwards.quantities import QuantityAmount, QuantityLedger
from commodex.instruments.forwards.references import PartyReference
from commodex.instruments.lifecycle.enums import (
    LifecycleEventCategory,
    LifecycleEventType,
)
from commodex.instruments.lifecycle.types import LifecycleEvent

TRADE = date(2027, 1, 4)
DAY = timedelta(days=1)
BUYER = PartyReference(party_id="BUYER", role="buyer")
SELLER = PartyReference(party_id="SELLER", role="seller")
BANK = PartyReference(party_id="BANK", role="transferee")


def at(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


def instrument(version=1, quantity=10000, **extra):
    fields = {
        "instrument_id": "F", "commodity": CommodityReference(commodity_id="OIL"),
        "specification": SpecificationReference(specification_id="OIL-SPEC"), "trade_date": TRADE,
        "quantity_terms": ForwardQuantityTerms(quantity=quantity, unit="bbl"),
        "pricing_terms": p.fixed_price(70, currency="USD", quotation_unit="USD/bbl"),
        "delivery_terms": ForwardDeliveryTerms(delivery_start=date(2027, 3, 1), delivery_end=date(2027, 4, 30)),
        "settlement_terms": ForwardSettlementTerms(settlement_method="physical", settlement_currency="USD"),
        "maturity_date": date(2027, 4, 30), "version": version,
    }
    fields.update(extra)
    return ForwardInstrument(**fields)


def delivery(obligation_id="OB1", start=None):
    start = start or at(2027, 3, 1)
    window = DeliveryWindow(f"W-{obligation_id}", start, start + 10 * DAY)
    return ForwardDelivery.open(ForwardDeliveryObligation(
        obligation_id, "F", QuantityAmount(5000, "bbl"), window, "TERM",
        tolerance=QuantityToleranceRule.symmetric_percentage(Decimal("0.05"))))


def cash_obligation(obligation_id, amount=1000):
    return InstrumentObligation(obligation_id=obligation_id, obligation_type=ObligationType.CASH,
                                payer_reference=BUYER, receiver_reference=SELLER, currency="USD", amount=amount,
                                due_date=date(2027, 4, 5))


# --------------------------------------------------------------------------- event catalogue


class TestCatalogue:
    def test_every_category_is_covered_and_builds_a_shared_event(self) -> None:
        categories = {d.category for d in lc.FORWARD_EVENT_DEFINITIONS.values()}
        assert categories == set(lc.ForwardEventCategory)
        for kind in lc.ForwardEventType:
            event = lc.forward_event(kind, event_id=f"E-{kind.value}", instrument_id="F", occurred_at=at(2027, 3, 1))
            assert isinstance(event, LifecycleEvent) and lc.forward_event_type(event) is kind

    def test_shared_types_are_reused_only_where_they_mean_the_same(self) -> None:
        recorded = {k: d.recorded_type for k, d in lc.FORWARD_EVENT_DEFINITIONS.items()}
        assert recorded[lc.ForwardEventType.EXECUTION] is LifecycleEventType.CONTRACT_FORMATION
        assert recorded[lc.ForwardEventType.NOVATION] is LifecycleEventType.NOVATION
        assert recorded[lc.ForwardEventType.MATURITY] is LifecycleEventType.MATURITY
        # option assignment and obligation discharge are different things
        assert recorded[lc.ForwardEventType.CONTRACT_ASSIGNMENT] == "contract_assignment"
        assert recorded[lc.ForwardEventType.CARGO_DISCHARGE] == "cargo_discharge"
        loading = lc.FORWARD_EVENT_DEFINITIONS[lc.ForwardEventType.LOADING]
        assert loading.lifecycle_category is LifecycleEventCategory.DELIVERY
        with pytest.raises(ForwardValidationError, match="reserved"):
            lc.forward_event("cargo_loading", event_id="E", instrument_id="F", payload={"forward_event": "x"})


# --------------------------------------------------------------------------- initiation, confirmation, elections


class TestInitiation:
    def test_execution_effective_date_and_scheduled_dates(self) -> None:
        forward = instrument(effective_date=TRADE + 2 * DAY,
                             periods=ForwardPeriods(fixing_dates=(date(2027, 2, 1), date(2027, 2, 26)),
                                                    final_price_determination=date(2027, 2, 26)))
        execution, effective = lc.initiation_events(forward, trade_id="T-1", executed_at=at(2027, 1, 4, 10))
        assert execution.event_type is LifecycleEventType.CONTRACT_FORMATION and execution.payload["trade_id"] == "T-1"
        assert effective.scheduled_at == TRADE + 2 * DAY
        kinds = [lc.forward_event_type(e) for e in lc.scheduled_events(forward)]
        assert kinds == [lc.ForwardEventType.FIXING_COMMENCEMENT, lc.ForwardEventType.FIXING_COMPLETION,
                         lc.ForwardEventType.PRICE_DETERMINATION, lc.ForwardEventType.MATURITY]
        with pytest.raises(ForwardValidationError, match="trade date"):
            lc.initiation_events(forward, trade_id="T-1", executed_at=at(2027, 1, 5))

    def test_confirmation_needs_every_party_on_the_same_version(self) -> None:
        def confirm(cid, party, version, when):
            return lc.ConfirmationRecord(confirmation_id=cid, trade_id="T-1", party=party, terms_version=version,
                                         confirmed_at=when, method="platform")
        records = [confirm("C1", BUYER, "1", at(2027, 1, 4, 12)), confirm("C2", SELLER, "0", at(2027, 1, 4, 13))]
        state = lc.confirmation_state(records, trade_id="T-1", terms_version="1", parties=(BUYER, SELLER),
                                      as_of=at(2027, 1, 5))
        assert not state.confirmed and state.awaiting == (SELLER,) and len(state.mismatched) == 1
        assert state.event(instrument_id="F", trade_id="T-1", terms_version="1") is None
        records.append(confirm("C3", SELLER, "1", at(2027, 1, 5, 9)))
        state = lc.confirmation_state(records, trade_id="T-1", terms_version="1", parties=(BUYER, SELLER),
                                      as_of=at(2027, 1, 6))
        event = state.event(instrument_id="F", trade_id="T-1", terms_version="1")
        assert state.confirmed and event.occurred_at.value == at(2027, 1, 5, 9)

    def test_schedule_publication_and_confirmation(self) -> None:
        confirmations = [lc.ScheduleConfirmation(schedule_id="SCH-MAR", party=BUYER, confirmed_at=at(2027, 2, 21))]
        common = {"instrument_id": "F", "schedule_id": "SCH-MAR", "published_at": at(2027, 2, 20), "required": (BUYER, SELLER)}
        assert len(lc.schedule_events(confirmations=confirmations, **common)) == 1
        confirmations.append(lc.ScheduleConfirmation(schedule_id="SCH-MAR", party=SELLER, confirmed_at=at(2027, 2, 22)))
        _published, confirmed = lc.schedule_events(confirmations=confirmations, **common)
        assert confirmed.status == "confirmed" and confirmed.dependencies == ("SCH-MAR:published",)

    def test_elections_record_accepted_and_rejected_attempts(self) -> None:
        first = ChoiceElection("E1", "DEST", "BUYER", at(2027, 2, 1), "ROTTERDAM")
        late = ChoiceElection("E2", "DEST", "BUYER", at(2027, 2, 27), "ANTWERP")
        accepted, rejected = lc.election_events("destination", [(first, ""), (late, "made after the deadline")],
                                                instrument_id="F")
        assert accepted.status == "occurred" and accepted.payload["choice"] == "ROTTERDAM"
        assert rejected.status == "failed" and rejected.payload["rejection_reason"] == "made after the deadline"
        assert lc.forward_event_type(accepted) is lc.ForwardEventType.DESTINATION_ELECTION
        with pytest.raises(ForwardValidationError):
            lc.election_events("grade", [first], instrument_id="F")


# --------------------------------------------------------------------------- 12.1 amendments


class TestAmendments:
    def amendment(self, version=2, **kw):
        values = {"amendment_id": "A1", "kind": "quantity", "reason": "buyer requested more volume",
                      "effective_date": date(2027, 3, 15), "recorded_at": at(2027, 3, 10),
                      "amended_terms": instrument(version, quantity=12000), "affected_periods": ("2027-04",),
                      "superseded_obligation_ids": ("PAY-APR",),
                      "replacement_obligations": (cash_obligation("PAY-APR-v2", 1200),)}
        values.update(kw)
        return lc.ForwardAmendment(**values)

    def test_versions_keep_original_and_read_as_of_dates(self) -> None:
        record = lc.ContractTermsRecord.open(instrument(), recorded_at=at(2027, 1, 4))
        record = record.amend(self.amendment(), settled_periods=("2027-03",))
        assert record.original.quantity_terms.quantity == 10000
        assert record.current.quantity_terms.quantity == 12000
        assert record.terms_as_of(date(2027, 3, 14)).version == "1"
        assert record.terms_as_of(date(2027, 3, 20)).version == "2"
        # As known before the amendment was recorded, the original terms apply.
        assert record.terms_as_of(date(2027, 3, 20), known_at=at(2027, 3, 9)).version == "1"
        obligations = record.obligations_in_force((cash_obligation("PAY-MAR"), cash_obligation("PAY-APR")))
        assert [o.obligation_id for o in obligations] == ["PAY-MAR", "PAY-APR-v2"]
        assert record.superseded() == ("PAY-APR",)
        event, = record.events()
        assert event.event_type is LifecycleEventType.AMENDMENT and event.payload["periods"] == "2027-04"

    def test_settled_periods_change_only_by_explicit_correction(self) -> None:
        record = lc.ContractTermsRecord.open(instrument(), recorded_at=at(2027, 1, 4))
        with pytest.raises(ForwardValidationError, match="Only outstanding periods"):
            record.amend(self.amendment(affected_periods=("2027-03",)), settled_periods=("2027-03",))
        with pytest.raises(ForwardValidationError, match="adjustment"):
            self.amendment(correction=True)
        adjustment = s.ForwardSettlement(settlement_id="S-MAR-C1", kind="correction", status="final",
                                         instrument_id="F", perspective=BUYER, counterparty=SELLER,
                                         amount=Money(amount=-500, currency="USD"), supersedes="S-MAR")
        corrected = record.amend(self.amendment(affected_periods=("2027-03",), correction=True,
                                                adjustments=(adjustment,), superseded_obligation_ids=(),
                                                replacement_obligations=()),
                                 settled_periods=("2027-03",))
        assert corrected.amendments[0].adjustments == (adjustment,)

    def test_identity_versions_and_shared_amendment(self) -> None:
        record = lc.ContractTermsRecord.open(instrument(), recorded_at=at(2027, 1, 4))
        with pytest.raises(ForwardValidationError, match="new version"):
            record.amend(self.amendment(version=1))
        with pytest.raises(ForwardValidationError, match="identity"):
            record.amend(self.amendment(amended_terms=instrument(2, instrument_id="G")))
        shared = self.amendment().to_lifecycle_amendment(["F:maturity"])
        assert shared.kind == "quantity_change"
        with pytest.raises(ForwardValidationError, match="price"):
            self.amendment(kind="price").to_lifecycle_amendment(["F:maturity"])


# --------------------------------------------------------------------------- 12.2 transfers


class TestTransfers:
    def transfer(self, **kw):
        values = {"transfer_id": "X1", "original_instrument_id": "F", "original_trade_id": "T-1",
                      "previous_counterparty": SELLER, "replacement_counterparty": BANK, "remaining_party": BUYER,
                      "effective_date": date(2027, 2, 1), "recorded_at": at(2027, 1, 30), "outcome": "effective",
                      "replacement_instrument_id": "F-NOV", "retained_obligation_ids": ("OB-MAR",),
                      "consents": (lc.ConsentRecord(party=BUYER, given_at=at(2027, 1, 29), reference="consent-1"),)}
        values.update(kw)
        return lc.novation(**values)

    def test_novation_preserves_identities_and_extinguishes_transferred_deliveries(self) -> None:
        novation = self.transfer()
        event = novation.event()
        assert event.event_type is LifecycleEventType.NOVATION
        assert event.payload["trade_id"] == "T-1" and event.payload["replacement_instrument_id"] == "F-NOV"
        assert novation.consent_from(BUYER).reference == "consent-1" and novation.consent_from(SELLER) is None
        result = lc.apply_novation(novation, [delivery("OB-MAR"), delivery("OB-APR", at(2027, 4, 1))],
                                   at=at(2027, 2, 1))
        moved, = result.extinguished
        kept, = result.retained
        assert moved.obligation.obligation_id == "OB-APR" and kept.obligation.obligation_id == "OB-MAR"
        assert moved.status(as_of=at(2027, 2, 2)) == ForwardDeliveryStatus.EXTINGUISHED
        with pytest.raises(ForwardValidationError, match="replacement instrument"):
            self.transfer(replacement_instrument_id=None)

    def test_only_supplied_effective_outcomes_change_the_counterparty(self) -> None:
        pending = self.transfer(outcome="pending")
        assert pending.event().status == "pending"
        assert lc.apply_novation(pending, [delivery()], at=at(2027, 2, 1)).extinguished == ()
        partial = lc.assignment(**{k: v for k, v in {
            "transfer_id": "X2", "original_instrument_id": "F", "original_trade_id": "T-1", "previous_counterparty": SELLER,
            "replacement_counterparty": BANK, "remaining_party": BUYER, "effective_date": date(2027, 2, 1),
            "recorded_at": at(2027, 1, 30), "outcome": "effective", "transferred_fraction": "0.25"}.items()})
        assert partial.is_partial and partial.event().event_type == "contract_assignment"
        full = self.transfer()
        assert lc.counterparty_on(SELLER, [pending, partial], on=date(2027, 3, 1), remaining_party=BUYER) == SELLER
        assert lc.counterparty_on(SELLER, [full], on=date(2027, 1, 31), remaining_party=BUYER) == SELLER
        assert lc.counterparty_on(SELLER, [full], on=date(2027, 3, 1), remaining_party=BUYER) == BANK


# --------------------------------------------------------------------------- 12.3 extensions and rollovers


class TestRollovers:
    def extension(self, **kw):
        values = {"extension_id": "EXT-1", "basis": "agreed", "effective_date": date(2027, 4, 1),
                      "recorded_at": at(2027, 3, 20), "new_version": 2, "new_maturity_date": date(2027, 5, 31),
                      "new_delivery_end": date(2027, 5, 31)}
        values.update(kw)
        return lc.ForwardExtension(**values)

    def test_extension_keeps_identity_with_a_new_version(self) -> None:
        extended, events = lc.extend(instrument(), self.extension())
        assert extended.instrument_id == "F" and extended.version == "2"
        assert extended.maturity_date == extended.delivery_terms.delivery_end == date(2027, 5, 31)
        assert [lc.forward_event_type(e) for e in events] == [lc.ForwardEventType.MATURITY_EXTENSION,
                                                              lc.ForwardEventType.DELIVERY_PERIOD_EXTENSION]
        assert events[0].event_type is LifecycleEventType.ROLL_EXTENSION
        with pytest.raises(ForwardValidationError, match="later"):
            lc.extend(instrument(), self.extension(new_maturity_date=date(2027, 4, 1)))
        with pytest.raises(ForwardValidationError, match="clause"):
            self.extension(basis="automatic")

    def test_five_rollover_kinds_stay_distinct(self) -> None:
        common = {"existing_instrument_id": "F", "effective_date": date(2027, 4, 30), "recorded_at": at(2027, 4, 20)}
        forward = instrument()
        extended, events = lc.roll(forward, lc.Rollover(rollover_id="R1", kind="extension",
                                                        extension=self.extension(), **common))
        assert extended.version == "2" and len(events) == 2
        automatic = self.extension(basis="automatic", clause_reference="cl. 7.2", trigger="no termination notice")
        assert lc.roll(forward, lc.Rollover(rollover_id="R2", kind="automatic_extension", extension=automatic,
                                            **common))[0].version == "2"
        same, (ended,) = lc.roll(forward, lc.Rollover(rollover_id="R3", kind="terminate_and_replace",
                                                      termination_id="TERM-1", replacement_instrument_id="F-JUN",
                                                      **common))
        assert same is forward and ended.event_type is LifecycleEventType.EARLY_TERMINATION
        assert ended.payload["replacement_instrument_id"] == "F-JUN"
        alongside = lc.Rollover(rollover_id="R4", kind="additional_forward", new_instrument_id="F-2", **common)
        assert lc.roll(forward, alongside) == (forward, ()) and alongside.existing_continues
        series = lc.Rollover(rollover_id="R5", kind="analytical_series", existing_instrument_id="F",
                             series_reference="BRENT-M1")
        assert not series.is_contractual and lc.roll(forward, series) == (forward, ())
        with pytest.raises(ForwardValidationError, match="agreed extension"):
            lc.Rollover(rollover_id="R6", kind="extension", extension=automatic, **common)


# --------------------------------------------------------------------------- termination and maturity


class TestTermination:
    def test_full_termination_with_or_without_closeout(self) -> None:
        plain = lc.terminate(lc.FullTermination(termination_id="T1", instrument_id="F", basis="mutual",
                                                effective_at=at(2027, 2, 15), recorded_at=at(2027, 2, 15),
                                                reason="agreed unwind"), [delivery()])
        assert plain.event.event_type is LifecycleEventType.EARLY_TERMINATION
        assert plain.extinguished[0].status(as_of=at(2027, 2, 16)) == ForwardDeliveryStatus.EXTINGUISHED
        closeout = s.close_out(s.ForwardCloseout(
            closeout_id="CO", instrument_id="F", direction="buy", closeout_date=date(2027, 2, 15),
            effective_at=at(2027, 2, 15), payment_date=date(2027, 2, 17),
            amounts=(s.CloseoutAmount(amount_id="TERM", basis="agreed", amount=Money(amount=5000, currency="USD"),
                                      determined_by="both", determined_at=at(2027, 2, 15)),),
            outstanding_deliveries=(delivery(),)), buyer=BUYER, seller=SELLER)
        result = lc.terminate(lc.FullTermination(termination_id="T2", instrument_id="F", basis="termination_right",
                                                 effective_at=at(2027, 2, 15), recorded_at=at(2027, 2, 15),
                                                 reason="right exercised", closeout=closeout))
        assert result.event.payload["closeout_id"] == "CO" and len(result.cashflows) == 1
        assert len(result.extinguished) == 1

    def test_partial_termination_records_a_ledger_amendment(self) -> None:
        ledger = QuantityLedger("L", {"2027-03": QuantityAmount(5000, "bbl"), "2027-04": QuantityAmount(5000, "bbl")})
        termination = lc.PartialTermination(termination_id="PT1", instrument_id="F", period="2027-04",
                                            quantity=QuantityAmount(2000, "bbl"), effective_at=at(2027, 3, 15),
                                            recorded_at=at(2027, 3, 15), reason="reduced requirement")
        result = lc.partially_terminate(termination, ledger=ledger, settled_periods=("2027-03",))
        assert result.ledger.contracted("2027-04").magnitude == 3000
        assert result.ledger.original("2027-04").magnitude == 5000
        assert result.event.payload["quantity"] == "2000"
        with pytest.raises(ForwardValidationError, match="already settled"):
            lc.partially_terminate(replace(termination, period="2027-03"), settled_periods=("2027-03",))

    def test_cancellation_affects_only_later_deliveries(self) -> None:
        result = lc.cancel_forward(lc.ForwardCancellation(
            cancellation_id="C1", instrument_id="F", basis="mutual", effective_at=at(2027, 3, 15),
            recorded_at=at(2027, 3, 10), reason="plant closure"),
            [delivery("OB-MAR"), delivery("OB-APR", at(2027, 4, 1))])
        cancelled, = result.cancelled
        assert cancelled.obligation.obligation_id == "OB-APR" and len(result.unaffected) == 1
        assert result.event.event_type is LifecycleEventType.CANCELLATION
        with pytest.raises(ForwardValidationError, match="exercised"):
            lc.ForwardCancellation(cancellation_id="C2", instrument_id="F", basis="contractual_right",
                                   effective_at=at(2027, 3, 15), recorded_at=at(2027, 3, 10), reason="x")

    def test_maturity_lists_what_is_still_outstanding(self) -> None:
        provisional = s.ForwardSettlement(settlement_id="P1", kind="provisional", status="provisional",
                                          instrument_id="F", perspective=BUYER, counterparty=SELLER,
                                          amount=Money(amount=-630000, currency="USD"), payment_date=date(2027, 4, 5))
        history = s.SettlementHistory((provisional,))
        open_delivery = delivery()
        before = lc.maturity_state(instrument(), as_of=at(2027, 4, 1), deliveries=[open_delivery], history=history)
        assert not before.matured and before.events(at=at(2027, 4, 1))[0].status == "scheduled"
        after = lc.maturity_state(instrument(), as_of=at(2027, 5, 1), deliveries=[open_delivery], history=history)
        assert after.matured and not after.fulfilled
        assert after.outstanding_deliveries == ("OB1",) and after.outstanding_settlements == ("P1",)
        true_up = s.ForwardSettlement(settlement_id="P1-TU", kind="final_adjustment", status="final",
                                      instrument_id="F", perspective=BUYER, counterparty=SELLER,
                                      amount=Money(amount=-170000, currency="USD"), supersedes="P1")
        done_history = history.add(true_up)
        done = lc.maturity_state(instrument(), as_of=at(2027, 5, 1),
                                 deliveries=[lc.cancel_forward(lc.ForwardCancellation(
                                     cancellation_id="C", instrument_id="F", basis="mutual",
                                     effective_at=at(2027, 2, 1), recorded_at=at(2027, 2, 1), reason="x"),
                                     [open_delivery]).cancelled[0]],
                                 history=done_history)
        _maturity, fulfilment = done.events(at=at(2027, 5, 1))
        assert done.fulfilled and fulfilment.event_type is LifecycleEventType.COMPLETION
        events = lc.settlement_events(done_history)
        assert [lc.forward_event_type(e) for e in events] == [lc.ForwardEventType.PROVISIONAL_PAYMENT,
                                                              lc.ForwardEventType.SETTLEMENT_RECONCILIATION]
        assert events[1].payload["supersedes"] == "P1"

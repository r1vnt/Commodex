"""Market conventions: practice per way of trading, applied to forwards and checked by validation."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from importlib.resources import files

import pytest

from commodex.instruments.base.contract import MasterAgreementReference
from commodex.instruments.forwards import (
    ForwardDeliveryTerms,
    ForwardTrade,
    ForwardValidationError,
)
from commodex.instruments.forwards import market_conventions as mc
from commodex.instruments.forwards import pricing as p
from commodex.instruments.forwards.adapters import adapt_record
from commodex.instruments.forwards.exceptions import UnsupportedForwardConventionError
from commodex.instruments.forwards.factory import ForwardFactory
from commodex.instruments.forwards.metadata import ConfirmationReference
from commodex.instruments.forwards.quantities import QuantityAmount
from commodex.instruments.forwards.references import PartyReference
from commodex.instruments.forwards.validation import (
    IssueKind,
    ValidationCategory,
    validate_forward,
)

TRADE = date(2027, 1, 4)
EXECUTED = datetime(2027, 1, 4, 10, tzinfo=UTC)
BUYER, SELLER = PartyReference(party_id="SYNTHETIC.BUYER"), PartyReference(party_id="SYNTHETIC.SELLER")
ISDA = MasterAgreementReference(agreement_id="SYNTHETIC.MA-1")


def forward(convention=None, *, quantity=10_000, settlement="physical", **terms):
    return ForwardFactory.create(
        instrument_id="MC", trade_date=TRADE, commodity="OIL", specification="SYNTHETIC.OIL",
        quantity=(quantity, "bbl"), pricing=p.fixed_price(70, currency="USD", quotation_unit="USD/bbl"),
        delivery=ForwardDeliveryTerms(delivery_start=date(2027, 3, 1), delivery_end=date(2027, 3, 31)),
        maturity_date=date(2027, 3, 31), settlement=settlement, market_convention=convention, **terms)


def trade(instrument, method):
    return ForwardTrade(trade_id="T-1", instrument=instrument, party=BUYER, counterparty=SELLER, direction="buy",
                        quantity=instrument.quantity_terms.quantity, execution_method=method, executed_at=EXECUTED)


def confirmed(hours, method="electronic"):
    return ConfirmationReference(confirmation_id="C-1", confirmed_at=EXECUTED + timedelta(hours=hours), method=method)


def messages(report):
    return [i.message for i in report.issues]


class TestApply:
    def test_bilateral_records_execution_clearing_agreement_and_reference(self) -> None:
        bilateral = forward("bilateral", agreement=ISDA)
        rules = bilateral.conventions
        assert (rules.execution, rules.clearing, rules.agreement) == ("bilateral", "uncleared", ISDA)
        assert [r.convention_id for r in rules.references] == ["forwards.market.bilateral"]
        report = validate_forward(bilateral, trade=trade(bilateral, "bilateral"), confirmation=confirmed(20))
        assert report.is_valid and not report.warnings

    def test_conflicts_are_rejected_not_overwritten(self) -> None:
        with pytest.raises(ForwardValidationError, match="does not use non_deliverable"):
            forward("organised", settlement="non_deliverable", settlement_currency="EUR")
        brokered = forward("brokered")
        with pytest.raises(ForwardValidationError, match="does not permit execution brokered"):
            mc.ELECTRONIC.apply(brokered)
        with pytest.raises(ForwardValidationError, match="does not permit clearing uncleared"):
            mc.CLEARED.apply(forward(), clearing="uncleared")
        with pytest.raises(ForwardValidationError, match="through a market convention"):
            forward(agreement=ISDA)
        assert mc.BROKERED.apply(forward(), clearing="centrally_cleared").conventions.clearing == "centrally_cleared"

    def test_registry_and_lookup(self) -> None:
        registry = ForwardFactory.default_registry()
        assert registry.get("convention", "organised") is mc.ORGANISED
        assert mc.market_convention("otc") is mc.OTC
        assert set(mc.MARKET_CONVENTIONS) == {f"forwards.market.{n}" for n in (
            "bilateral", "brokered", "cleared", "electronic", "organised", "otc")}
        with pytest.raises(UnsupportedForwardConventionError):
            mc.market_convention("dark_pool")
        with pytest.raises(ForwardValidationError, match="cannot permit uncleared"):
            mc.MarketConvention(convention_id="X", description="x", permitted_execution={"bilateral"},
                                permitted_clearing={"uncleared"}, clearing_house_required=True)


class TestChecks:
    def test_missing_master_agreement_is_invalid(self) -> None:
        bare = forward("bilateral")
        report = validate_forward(bare)
        assert not report.is_valid and any("master agreement" in m for m in messages(report))

    def test_confirmation_timing_and_method(self) -> None:
        bilateral = forward("bilateral", agreement=ISDA)
        executed = trade(bilateral, "bilateral")
        waiting = validate_forward(bilateral, trade=executed, as_of=EXECUTED + timedelta(days=1))
        (pending,) = waiting.of_kind(IssueKind.UNRESOLVED_EVENT)
        assert pending.due == date(2027, 1, 6) and not pending.overdue and waiting.is_valid
        late = validate_forward(bilateral, trade=executed, as_of=EXECUTED + timedelta(days=3))
        assert late.overdue and late.overdue[0].category is ValidationCategory.LIFECYCLE
        on_time = validate_forward(bilateral, trade=executed, confirmation=confirmed(60))  # Wed 22:00, same day
        assert not on_time.of_kind(IssueKind.NON_PERFORMANCE)
        slow = validate_forward(bilateral, trade=executed, confirmation=confirmed(70))
        (late_issue,) = slow.of_kind(IssueKind.NON_PERFORMANCE)
        assert slow.is_valid and "2-business-day deadline (indicative market practice)" in late_issue.message
        recap = validate_forward(bilateral, trade=executed, confirmation=confirmed(1, "broker_recap"))
        assert not recap.is_valid and "broker_recap" in messages(recap)[0]

    def test_trade_execution_must_be_permitted(self) -> None:
        otc = forward("otc", agreement=ISDA)
        report = validate_forward(otc, trade=trade(otc, "organised_market"), confirmation=confirmed(1))
        assert any("execution organised_market is not permitted" in m for m in messages(report))

    def test_brokered_needs_the_broker_on_record(self) -> None:
        missing = validate_forward(forward("brokered", agreement=ISDA))
        assert [i.kind for i in missing.issues] == [IssueKind.INCOMPLETE_MARKET_DATA]
        record = json.loads(files("commodex.instruments.forwards").joinpath(
            "reference_data", "examples", "metals", "broker_record.json").read_text(encoding="utf-8"))
        brokered_trade = adapt_record(record).value  # the adapter records the broker reference
        instrument = mc.BROKERED.apply(brokered_trade.instrument, agreement=ISDA)
        assert validate_forward(instrument, market_convention="brokered").is_valid

    def test_cleared_forward_and_clearing_records(self) -> None:
        cleared = forward("cleared")
        assert cleared.conventions.agreement is None  # the clearing house rulebook replaces it
        waiting = validate_forward(cleared)
        assert [i.kind for i in waiting.issues] == [IssueKind.UNRESOLVED_EVENT]
        record = adapt_record(json.loads(files("commodex.instruments.forwards").joinpath(
            "reference_data", "examples", "cash_settled", "clearing_record.json").read_text(encoding="utf-8"))).value
        assert validate_forward(cleared, clearing_record=record).is_valid
        from dataclasses import replace

        bilateral_record = replace(record, arrangement="bilateral", clearing_house_id=None)
        conflict = validate_forward(cleared, clearing_record=bilateral_record)
        assert conflict.has_conflicts
        uncleared = validate_forward(forward("otc", agreement=ISDA), clearing_record=record)
        assert uncleared.has_conflicts  # a clearing record for a forward booked as uncleared

    def test_organised_market_trades_whole_lots(self) -> None:
        lots = mc.ORGANISED.with_lot(QuantityAmount(1000, "bbl"), convention_id="forwards.market.organised")
        whole = lots.apply(forward(quantity=3000), )
        assert not [i for i in lots.issues(whole) if i.category is ValidationCategory.QUANTITY]
        part = lots.apply(forward(quantity=2500))
        (issue,) = [i for i in lots.issues(part) if i.category is ValidationCategory.QUANTITY]
        assert "whole number" in issue.message
        assert any("venue" in i.message for i in lots.issues(whole))

    def test_referenced_convention_is_checked_automatically(self) -> None:
        bilateral = forward("bilateral")
        assert not validate_forward(bilateral).is_valid  # found through the reference: no master agreement
        crossed = validate_forward(forward("bilateral", agreement=ISDA), market_convention="cleared")
        assert crossed.has_conflicts and any("references forwards.market.bilateral" in m for m in messages(crossed))
        plain = validate_forward(forward())
        assert not [i for i in plain.issues if i.reference and i.reference.startswith("forwards.market")]


class TestImprovedPractice:
    def test_business_day_deadlines_skip_weekends(self) -> None:
        friday = datetime(2027, 1, 8, 16, tzinfo=UTC)
        deadline = mc.BROKERED.confirmation_deadline
        assert deadline.due(friday) == datetime(2027, 1, 11, 23, 59, 59, tzinfo=UTC)  # Monday, not Saturday
        assert mc.CLEARED.confirmation_deadline.due(friday).date() == date(2027, 1, 8)
        assert mc.ELECTRONIC.confirmation_deadline.due(friday) == friday + timedelta(hours=1)
        with pytest.raises(ForwardValidationError, match="either business days or an elapsed time"):
            mc.ConfirmationDeadline(business_days=1, within=timedelta(hours=2))

    def test_contract_deadline_and_strict_lateness(self) -> None:
        contract = mc.BILATERAL.with_deadline(1, source="Confirmation clause 4.2")
        strict = mc.MarketConvention(**{**{f: getattr(contract, f) for f in contract.__slots__},
                                        "late_confirmation_severity": "error"})
        bilateral = forward("bilateral", agreement=ISDA)
        executed = trade(bilateral, "bilateral")
        report = validate_forward(bilateral, market_convention=contract, trade=executed, confirmation=confirmed(40))
        (late,) = report.of_kind(IssueKind.NON_PERFORMANCE)
        assert "Confirmation clause 4.2" in late.message and report.is_valid
        strict_report = validate_forward(bilateral, market_convention=strict, trade=executed,
                                         confirmation=confirmed(40))
        (breach,) = strict_report.of_kind(IssueKind.NON_PERFORMANCE)
        assert breach.severity == "error" and strict_report.is_valid and not strict_report.is_performing

    def test_broker_found_under_aliases_or_from_the_recap(self) -> None:
        from dataclasses import replace

        from commodex.instruments.base.types import InstrumentMetadata

        brokered = forward("brokered", agreement=ISDA)
        tagged = replace(brokered, metadata=InstrumentMetadata(external_references={"broker_id": "SYN-BRK"}))
        assert mc.BROKERED.recorded(tagged, "broker") == ("external reference broker_id", "SYN-BRK")
        assert validate_forward(tagged).is_valid and not validate_forward(tagged).warnings
        recap = ConfirmationReference(confirmation_id="C-2", confirmed_at=EXECUTED + timedelta(hours=2),
                                      method="broker_recap", confirmed_by="SYNTHETIC.BROKER")
        report = validate_forward(brokered, trade=trade(brokered, "brokered"), confirmation=recap)
        assert not report.issues

    def test_lot_comes_from_the_forward_when_the_convention_has_none(self) -> None:
        from dataclasses import replace

        organised = forward("organised", quantity=2500)
        (unknown,) = [i for i in mc.ORGANISED.issues(organised) if i.category is ValidationCategory.QUANTITY]
        assert unknown.kind is IssueKind.INCOMPLETE_MARKET_DATA
        lotted = replace(organised, quantity_terms=replace(organised.quantity_terms, lot_size=1000))
        (issue,) = [i for i in mc.ORGANISED.issues(lotted) if i.category is ValidationCategory.QUANTITY]
        assert issue.kind is IssueKind.INVALID and "lot from the quantity terms" in issue.message

"""Tests for aggregation grouping, totals, bucketing, consolidation and multi-agreement payment netting."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from commodex.instruments.cashflows import (
    AmountAssumption,
    AgreementReference,
    CashFlow,
    CashFlowDirection,
    CashFlowMetadata,
    CashFlowStatus,
    CashFlowType,
    EstimatedAmount,
    KnownAmount,
    PartyReference,
    UnresolvedAmount,
)
from commodex.instruments.cashflows.aggregation import (
    AggregationDimension,
    NettingAgreementRule,
    NettingType,
    TimeBucketGranularity,
)
from commodex.instruments.cashflows.aggregation.bucketing import (
    STANDARD_LIQUIDITY_LADDER,
    TenorBucket,
    bucket_cashflows,
    bucket_profile,
    validate_ladder,
)
from commodex.instruments.cashflows.aggregation.consolidation import (
    CONSOLIDATED_FROM,
    consolidate_cashflows,
    latest_revisions,
)
from commodex.instruments.cashflows.aggregation.grouping import (
    group_by_counterparty_pair,
    group_cashflows,
    index_by_id,
    partition_cashflows,
)
from commodex.instruments.cashflows.aggregation.payment_netting import (
    netting_benefit,
    route_by_agreement,
    run_payment_netting,
)
from commodex.instruments.cashflows.aggregation.totals import (
    currency_totals,
    gross_totals,
    net_total,
    totals_by,
    totals_by_certainty,
)
from commodex.instruments.cashflows.exceptions import (
    CurrencyMismatchError,
    DuplicateCashFlowError,
    IncompatibleNettingError,
    UnresolvedCashFlowError,
)

DESK = PartyReference(party_id="DESK", legal_entity_identifier="LEI-DESK")
BANK = PartyReference(party_id="BANK", legal_entity_identifier="LEI-BANK")
UTIL = PartyReference(party_id="UTIL", legal_entity_identifier="LEI-UTIL")


def cf(
    cid: str,
    value: str | None,
    *,
    ccy: str = "USD",
    receive: bool = True,
    pay: date | None = date(2026, 3, 10),
    counterparty: PartyReference = BANK,
    agreement: str | None = None,
    instrument: str = "SWAP-1",
    status: CashFlowStatus = CashFlowStatus.CONFIRMED,
    amount=None,
    **meta,
) -> CashFlow:
    if amount is None:
        amount = KnownAmount(value=Decimal(value), currency=ccy) if value is not None else UnresolvedAmount(currency=ccy)
    return CashFlow(
        cashflow_id=cid,
        instrument_id=instrument,
        cashflow_type=CashFlowType.SWAP_SETTLEMENT,
        amount=amount,
        currency=ccy,
        direction=CashFlowDirection.RECEIVE if receive else CashFlowDirection.PAY,
        payment_date=pay,
        payer=counterparty if receive else DESK,
        receiver=DESK if receive else counterparty,
        status=status,
        metadata=CashFlowMetadata(
            agreement_reference=AgreementReference(agreement_id=agreement) if agreement else None, **meta,
        ),
    )


class TestGrouping:
    def test_group_by_dimensions_and_custom_key(self) -> None:
        flows = [cf("A", "10"), cf("B", "5", ccy="EUR"), cf("C", "1", counterparty=UTIL)]
        groups = group_cashflows(flows, AggregationDimension.CURRENCY, perspective_party=DESK)
        assert list(groups) == [("EUR",), ("USD",)]
        assert [c.cashflow_id for c in groups[("USD",)]] == ["A", "C"]

        by_cp = group_cashflows(flows, "counterparty", key=lambda c: str(c.currency), perspective_party=DESK)
        assert set(by_cp) == {("BANK", "USD"), ("BANK", "EUR"), ("UTIL", "USD")}
        assert list(group_cashflows(flows)) == [()]

    def test_counterparty_pair_partition_and_index(self) -> None:
        flows = [cf("A", "10"), cf("B", "4", receive=False), cf("C", "1", counterparty=UTIL)]
        pairs = group_by_counterparty_pair(flows)
        assert [c.cashflow_id for c in pairs[("BANK", "DESK")]] == ["A", "B"]

        yes, no = partition_cashflows(flows, lambda c: c.direction is CashFlowDirection.PAY)
        assert [c.cashflow_id for c in yes] == ["B"] and len(no) == 2

        assert index_by_id(flows)["C"].payer == UTIL
        with pytest.raises(DuplicateCashFlowError):
            index_by_id([cf("A", "1"), cf("A", "2")])

    def test_exclude_inactive(self) -> None:
        flows = [cf("A", "10"), cf("B", "5", status=CashFlowStatus.CANCELLED)]
        assert len(group_cashflows(flows, exclude_inactive=True)[()]) == 1


class TestTotals:
    def test_currency_and_gross_totals(self) -> None:
        flows = [cf("A", "100"), cf("B", "30", receive=False), cf("C", None), cf("D", "7", ccy="EUR")]
        totals = currency_totals(flows)
        assert totals["USD"].net_amount == Decimal("70")
        assert totals["USD"].unresolved_count == 1
        gross = gross_totals(flows)["USD"]
        assert (gross.receipts, gross.payments, gross.receipt_count, gross.payment_count, gross.unresolved_count) == (
            Decimal("100"), Decimal("30"), 1, 1, 1,
        )
        assert gross.net == Decimal("70") and gross.gross == Decimal("130")

    def test_totals_by_dimension_and_certainty(self) -> None:
        flows = [
            cf("A", "100"),
            cf("B", None, amount=EstimatedAmount(
                value=Decimal("20"), currency="USD", assumptions=(AmountAssumption(name="volume", value=10),),
            ), counterparty=UTIL),
        ]
        by_cp = totals_by(flows, AggregationDimension.COUNTERPARTY, perspective_party=DESK)
        assert by_cp[("UTIL",)]["USD"].net_amount == Decimal("20")
        cert = totals_by_certainty(flows)["USD"]
        assert {k.value: v for k, v in cert.items()} == {"estimated": Decimal("20"), "known": Decimal("100")}

    def test_net_total(self) -> None:
        flows = [cf("A", "100"), cf("B", "40", receive=False), cf("C", None)]
        money = net_total(flows)
        assert money.amount == Decimal("60") and money.currency == "USD"
        with pytest.raises(UnresolvedCashFlowError):
            net_total(flows, strict=True)
        with pytest.raises(CurrencyMismatchError):
            net_total([cf("A", "1"), cf("B", "1", ccy="EUR")])
        with pytest.raises(CurrencyMismatchError):
            net_total([cf("A", "1")], currency="EUR")
        assert net_total([], currency="GBP").amount == Decimal("0")
        with pytest.raises(ValueError):
            net_total([])


class TestBucketing:
    def test_ladder_validation(self) -> None:
        assert validate_ladder(STANDARD_LIQUIDITY_LADDER) == STANDARD_LIQUIDITY_LADDER
        with pytest.raises(ValueError, match="contiguous"):
            validate_ladder([TenorBucket("a", 0, 5), TenorBucket("b", 6, None)])
        with pytest.raises(ValueError, match="unique"):
            validate_ladder([TenorBucket("a", 0, 5), TenorBucket("a", 5, None)])
        with pytest.raises(ValueError):
            TenorBucket("x", 5, 5)

    def test_tenor_ladder_and_profile(self) -> None:
        as_of = date(2026, 1, 1)
        flows = [
            cf("OVERDUE", "10", pay=date(2025, 12, 20)),
            cf("WEEK", "50", pay=date(2026, 1, 1)),
            cf("WEEK-PAY", "20", receive=False, pay=date(2026, 1, 8)),
            cf("Q", "5", pay=date(2026, 3, 1)),
            cf("NODATE", "1", pay=None),
        ]
        buckets = bucket_cashflows(flows, ladder=STANDARD_LIQUIDITY_LADDER, as_of=as_of)
        ids = [b.bucket_id for b in buckets]
        assert ids == [b.bucket_id for b in STANDARD_LIQUIDITY_LADDER] + ["unscheduled"]
        by_id = {b.bucket_id: b for b in buckets}
        assert by_id["overdue"].cashflow_ids == ("OVERDUE",)
        assert by_id["0-7D"].cashflow_ids == ("WEEK", "WEEK-PAY")
        assert by_id["0-7D"].start_date == as_of and by_id["0-7D"].end_date == date(2026, 1, 8)
        assert by_id["1M-3M"].cashflow_ids == ("Q",)

        rows = bucket_profile(buckets)["USD"]
        assert [r.cumulative_net for r in rows[:4]] == [Decimal("10"), Decimal("40"), Decimal("40"), Decimal("45")]
        assert rows[-1].bucket_id == "unscheduled" and rows[-1].cumulative_net == Decimal("46")

    def test_calendar_granularity(self) -> None:
        flows = [cf("B", "1", pay=date(2026, 2, 3)), cf("A", "1", pay=date(2026, 1, 9)), cf("C", "2", pay=date(2026, 1, 30))]
        buckets = bucket_cashflows(flows, granularity=TimeBucketGranularity.MONTHLY)
        assert [len(b.cashflows) for b in buckets] == [2, 1]
        assert buckets[0].start_date == date(2026, 1, 1)

    def test_requires_one_mode(self) -> None:
        with pytest.raises(ValueError):
            bucket_cashflows([], granularity="daily", ladder=STANDARD_LIQUIDITY_LADDER)
        with pytest.raises(ValueError):
            bucket_cashflows([], ladder=STANDARD_LIQUIDITY_LADDER)


class TestConsolidation:
    def test_latest_revisions_drops_replaced(self) -> None:
        original = cf("A", "100")
        revised = original.with_revision(new_cashflow_id="A2", amount=KnownAmount(value=Decimal("90"), currency="USD"))
        same_id = original.with_revision(amount=KnownAmount(value=Decimal("95"), currency="USD"))
        assert [c.cashflow_id for c in latest_revisions([original, revised, cf("B", "1")])] == ["A2", "B"]
        assert latest_revisions([original, same_id]) == (same_id,)

    def test_merges_same_leg_only(self) -> None:
        flows = [
            cf("A", "100"),
            cf("B", "50"),
            cf("C", "30", receive=False),
            cf("D", None),
            cf("E", "5", pay=date(2026, 3, 11)),
        ]
        result = consolidate_cashflows(flows)
        assert result.merged_count == 1
        merged = result.records[0]
        assert merged.source_ids == ("A", "B")
        assert merged.cashflow.amount.value == Decimal("150")
        assert merged.cashflow.metadata.attributes[CONSOLIDATED_FROM] == ("A", "B")
        assert merged.cashflow.cashflow_id.startswith("CONS-")
        assert [c.cashflow_id for c in result.cashflows[1:]] == ["C", "D", "E"]
        # deterministic ids
        assert consolidate_cashflows(flows).records[0].cashflow.cashflow_id == merged.cashflow.cashflow_id

    def test_superseded_amount_not_double_counted(self) -> None:
        original = cf("A", "100")
        revised = original.with_revision(new_cashflow_id="A2", amount=KnownAmount(value=Decimal("90"), currency="USD"))
        result = consolidate_cashflows([original, revised, cf("B", "10")])
        assert result.records[0].cashflow.amount.value == Decimal("100")
        assert result.records[0].source_ids == ("A2", "B")


class TestPaymentNetting:
    @staticmethod
    def rules() -> list[NettingAgreementRule]:
        return [
            NettingAgreementRule(
                agreement_id="ISDA-BANK", netting_type=NettingType.BILATERAL_PAYMENT, party_a=DESK, party_b=BANK,
            ),
            NettingAgreementRule(
                agreement_id="ICE-CLEAR", netting_type=NettingType.CLEARING, clearing_house_id="ICEU",
            ),
        ]

    def test_routing(self) -> None:
        flows = [
            cf("A", "100", agreement="ISDA-BANK"),
            cf("B", "10", clearing_house_id="ICEU"),
            cf("C", "5", agreement="UNKNOWN"),
            cf("D", "5", counterparty=UTIL),
        ]
        routed, uncovered = route_by_agreement(flows, self.rules())
        assert [c.cashflow_id for c in routed["ISDA-BANK"]] == ["A"]
        assert [c.cashflow_id for c in routed["ICE-CLEAR"]] == ["B"]
        assert [c.cashflow_id for c in uncovered] == ["C", "D"]

    def test_rule_checks(self) -> None:
        dup = self.rules() + [NettingAgreementRule(agreement_id="ISDA-BANK", netting_type=NettingType.CLOSEOUT)]
        with pytest.raises(IncompatibleNettingError):
            route_by_agreement([], dup)
        arithmetic = [NettingAgreementRule(agreement_id="X", netting_type=NettingType.SAME_CURRENCY_ARITHMETIC)]
        with pytest.raises(IncompatibleNettingError):
            route_by_agreement([], arithmetic)

    def test_run_and_benefit(self) -> None:
        flows = [
            cf("A", "100", agreement="ISDA-BANK"),
            cf("B", "70", receive=False, agreement="ISDA-BANK"),
            cf("U", "5", counterparty=UTIL),
        ]
        run = run_payment_netting(flows, self.rules(), perspective_party=DESK)
        assert list(run.results) == ["ISDA-BANK"]
        [instr] = run.net_instructions
        assert instr.net_amount == Decimal("30")
        assert instr.net_instruction_id.startswith("NET:ISDA-BANK")
        assert [c.cashflow_id for c in run.gross_settlement] == ["U"]

        benefit = netting_benefit(run)["USD"]
        assert (benefit.gross_payment_count, benefit.net_payment_count) == (3, 2)
        assert benefit.gross_amount == Decimal("175") and benefit.net_amount == Decimal("35")
        assert benefit.payments_avoided == 1
        assert benefit.reduction_ratio == Decimal("140") / Decimal("175")

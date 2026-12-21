"""Comprehensive unit tests for results/ and collections.py — all 6 result modules, all 14 CashFlowCollection operations, and all 6 export adapters."""

from __future__ import annotations

import importlib
import json
from dataclasses import FrozenInstanceError
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from commodex.instruments.cashflows import (
    CashFlow,
    CashFlowCollection,
    CashFlowDirection,
    CashFlowMetadata,
    CashFlowStatus,
    CashFlowType,
    KnownAmount,
    NettingEligibility,
    PartyReference,
    ProjectedAmount,
    SettlementMethod,
    UnresolvedAmount,
)
from commodex.instruments.cashflows.aggregation import AggregationDimension, NettingType
from commodex.instruments.cashflows.projection import (
    CashFlowProjectionEngine,
    ProjectionAssumptions,
    build_future_swap_spec,
)
from commodex.instruments.cashflows.results import (
    CashFlowConflict,
    CashFlowDiagnostics,
    CashFlowResult,
    CashFlowSchedule,
    ConflictKind,
    DiagnosticMessage,
    DiagnosticSeverity,
    ProjectionSummaryResult,
    ReconciliationResult,
    SettlementResult,
    TraceStep,
)
from commodex.instruments.cashflows.settlement import (
    AllocationStrategy,
    PaymentEventKind,
    SettlementObligation,
    SettlementPaymentEvent,
    allocate_settlement_payments,
    reconcile_settlements,
)

DESK = PartyReference(party_id="DESK-1", role="desk")
BANK_A = PartyReference(party_id="BANK-A", role="counterparty")
BANK_B = PartyReference(party_id="BANK-B", role="counterparty")
TS = datetime(2026, 7, 15, 12, 0, tzinfo=timezone.utc)


def _sample_cashflows() -> tuple[CashFlow, ...]:
    cf_det_overdue = CashFlow(
        cashflow_id="CF-1",
        instrument_id="INST-SWP-1",
        cashflow_type=CashFlowType.SWAP_SETTLEMENT,
        amount=KnownAmount(value=Decimal("85000"), currency="USD"),
        currency="USD",
        direction=CashFlowDirection.RECEIVE,
        payment_date=date(2026, 7, 10),
        payer=BANK_A,
        receiver=DESK,
        status=CashFlowStatus.CONFIRMED,
        metadata=CashFlowMetadata(
            settlement_method=SettlementMethod.CASH_WIRE,
            netting_eligibility=NettingEligibility.ELIGIBLE,
        ),
    )
    cf_det_leg2 = CashFlow(
        cashflow_id="CF-2",
        instrument_id="INST-SWP-1",
        cashflow_type=CashFlowType.SWAP_SETTLEMENT,
        amount=KnownAmount(value=Decimal("80000"), currency="USD"),
        currency="USD",
        direction=CashFlowDirection.PAY,
        payment_date=date(2026, 7, 10),
        payer=DESK,
        receiver=BANK_A,
        status=CashFlowStatus.CONFIRMED,
        metadata=CashFlowMetadata(
            settlement_method=SettlementMethod.CASH_WIRE,
            netting_eligibility=NettingEligibility.ELIGIBLE,
        ),
    )
    cf_settled = CashFlow(
        cashflow_id="CF-3",
        instrument_id="INST-FEE-1",
        cashflow_type=CashFlowType.FEE,
        amount=KnownAmount(value=Decimal("1000"), currency="EUR"),
        currency="EUR",
        direction=CashFlowDirection.PAY,
        payment_date=date(2026, 7, 1),
        payer=DESK,
        receiver=BANK_B,
        status=CashFlowStatus.SETTLED,
    )
    cf_projected = CashFlow(
        cashflow_id="CF-4",
        instrument_id="INST-FWD-1",
        cashflow_type=CashFlowType.FORWARD_SETTLEMENT,
        amount=ProjectedAmount(value=Decimal("12000"), currency="USD"),
        currency="USD",
        direction=CashFlowDirection.RECEIVE,
        payment_date=date(2026, 9, 15),
        payer=BANK_B,
        receiver=DESK,
        status=CashFlowStatus.PROJECTED,
    )
    cf_unresolved = CashFlow(
        cashflow_id="CF-5",
        instrument_id="INST-FWD-2",
        cashflow_type=CashFlowType.SWAP_SETTLEMENT,
        amount=UnresolvedAmount(
            currency="EUR",
            outstanding_inputs=("ttf_oct_avg",),
            unresolved_reason="Awaiting October TTF average",
        ),
        currency="EUR",
        direction=CashFlowDirection.RECEIVE,
        payment_date=date(2026, 11, 5),
        payer=BANK_A,
        receiver=DESK,
        status=CashFlowStatus.UNRESOLVED,
    )
    return (cf_det_overdue, cf_det_leg2, cf_settled, cf_projected, cf_unresolved)


class TestResultsPackage:
    def test_cashflow_result_schedule_and_diagnostics(self) -> None:
        cfs = _sample_cashflows()
        diag = CashFlowDiagnostics(
            missing_inputs=("ttf_oct_avg",),
            messages=(
                DiagnosticMessage(code="WARN_TEST", severity=DiagnosticSeverity.WARNING, message="Missing fixing"),
            ),
            conflicts=(
                CashFlowConflict(
                    conflict_id="C1",
                    kind=ConflictKind.AMOUNT_DISCREPANCY,
                    description="Sample conflict",
                    cashflow_ids=("CF-1",),
                ),
            ),
            trace=(TraceStep(stage="evaluate", detail="Evaluated swap leg", timestamp=TS, cashflow_id="CF-1"),),
        )
        assert diag.has_issues is True
        assert len(diag.warnings) == 1

        cf_res = CashFlowResult(cashflow=cfs[0], source="payoff_outcome", diagnostics=diag)
        assert cf_res.is_determined is True
        rec = cf_res.to_record(as_strings=True)
        assert rec["cashflow_id"] == "CF-1"
        assert rec["signed_amount"] == "85000"

        sched = CashFlowSchedule.from_cashflows(cfs, schedule_name="Book Schedule")
        # Chronological ordering: Jul 1 (CF-3), Jul 10 (CF-1, CF-2), Sep 15 (CF-4), Nov 5 (CF-5)
        assert [c.cashflow_id for c in sched] == ["CF-3", "CF-1", "CF-2", "CF-4", "CF-5"]
        assert sched.first_payment_date == date(2026, 7, 1)
        assert sched.last_payment_date == date(2026, 11, 5)
        assert len(sched.between(date(2026, 7, 1), date(2026, 7, 31))) == 3

    def test_projection_settlement_and_reconciliation_results(self) -> None:
        # ProjectionSummaryResult
        proj_engine = CashFlowProjectionEngine()
        swap_spec = build_future_swap_spec(
            cashflow_id="CF-P1",
            instrument_id="INST-P",
            currency="USD",
            fixed_payer=DESK,
            floating_payer=BANK_A,
            payment_date=date(2026, 10, 10),
            fixed_price=Decimal("80"),
            volume=Decimal("1000"),
            floating_price_key="brent_oct",
        )
        proj_raw = proj_engine.project(
            (swap_spec,),
            ProjectionAssumptions(market_observation_timestamp=TS, evaluation_timestamp=TS),
        )
        proj_sum = ProjectionSummaryResult.from_projection_result(proj_raw)
        assert "brent_oct" in proj_sum.diagnostics.missing_inputs
        assert len(proj_sum.unresolved_cashflows) == 1

        # SettlementResult & ReconciliationResult
        ob = SettlementObligation(
            obligation_key="CF-1",
            cashflow_id="CF-1",
            currency="USD",
            due_amount=Decimal("1000"),
            due_date=date(2026, 7, 1),
            payer=BANK_A,
            receiver=DESK,
        )
        ev_over = SettlementPaymentEvent(
            event_id="EV-1",
            payment_id="PAY-1",
            kind=PaymentEventKind.PAYMENT_CONFIRMED,
            event_timestamp=TS,
            value_date=date(2026, 7, 1),
            amount=Decimal("1100"),
            currency="USD",
            payer=BANK_A,
            receiver=DESK,
            source_system="SWIFT",
            external_transaction_id="UETR-1",
            target_cashflow_id="CF-1",
        )
        alloc = allocate_settlement_payments(
            (ob,), (ev_over,), strategy=AllocationStrategy.SPECIFIC_CASHFLOW, as_of_date=date(2026, 7, 15)
        )
        settle_res = SettlementResult.from_allocation_result(alloc)
        assert len(settle_res.overpaid_positions) == 1
        assert settle_res.total_excess_credit_by_currency == {"USD": Decimal("100")}
        assert len(settle_res.diagnostics.warnings) == 1

        report = reconcile_settlements((ob,), (ev_over,), as_of_date=date(2026, 7, 15))
        recon_res = ReconciliationResult.from_report(report)
        assert recon_res.is_clean is False
        assert len(recon_res.discrepancy_records) == 1
        assert len(recon_res.diagnostics.conflicts) == 1


class TestCashFlowCollectionAndExportAdapters:
    def test_all_fourteen_collection_operations_and_immutability(self) -> None:
        coll = CashFlowCollection.of(_sample_cashflows())
        assert len(coll) == 5

        # Immutability check
        with pytest.raises(FrozenInstanceError):
            coll.items = ()  # type: ignore[misc]

        # filter & sort
        usd_only = coll.filter(currencies=("USD",))
        assert len(usd_only) == 3
        sorted_by_date = coll.sort(by="payment_date")
        assert [c.cashflow_id for c in sorted_by_date] == ["CF-3", "CF-1", "CF-2", "CF-4", "CF-5"]

        # group_by
        by_inst_group = coll.group_by(AggregationDimension.INSTRUMENT)
        assert len(by_inst_group["INST-SWP-1"]) == 2

        # between
        july = coll.between(date(2026, 7, 1), date(2026, 7, 31))
        assert len(july) == 3

        # by_currency, by_counterparty, by_instrument
        assert len(coll.by_currency("EUR")) == 2
        assert set(coll.by_currency().keys()) == {"USD", "EUR"}
        assert len(coll.by_counterparty(BANK_A)) == 3
        assert len(coll.by_instrument("INST-SWP-1")) == 2

        # outstanding, overdue, determined, projected, unresolved
        assert len(coll.outstanding()) == 4  # excludes SETTLED CF-3
        overdue = coll.overdue(date(2026, 7, 15))
        assert {c.cashflow_id for c in overdue} == {"CF-1", "CF-2"}
        assert {c.cashflow_id for c in coll.determined()} == {"CF-1", "CF-2", "CF-3"}
        assert {c.cashflow_id for c in coll.projected()} == {"CF-4"}
        assert {c.cashflow_id for c in coll.unresolved()} == {"CF-5"}

        # aggregate & net
        agg = coll.aggregate(dimensions=(AggregationDimension.CURRENCY,), perspective_party=DESK)
        assert agg.grand_totals_by_currency["USD"].net_amount == Decimal("17000")  # +85k -80k +12k

        net_res = coll.by_instrument("INST-SWP-1").net(
            netting_type=NettingType.INSTRUMENT_LEG,
            perspective_party=DESK,
        )
        assert net_res.net_instructions[0].net_amount == Decimal("5000")
        assert len(net_res.preserved_gross_cashflows) == 2

    def test_export_adapters_records_json_and_optional_backends(self, monkeypatch: pytest.MonkeyPatch) -> None:
        coll = CashFlowCollection.of(_sample_cashflows()[:3])

        # 1. Python records
        recs = coll.to_records(include_metadata=True)
        assert len(recs) == 3
        assert recs[0]["amount"] == Decimal("85000")
        assert recs[0]["netting_eligibility"] == "eligible"

        # 2. JSON lossless string export
        raw_json = coll.to_json(indent=2)
        parsed = json.loads(raw_json)
        assert len(parsed) == 3
        assert parsed[0]["signed_amount"] == "85000"
        assert parsed[1]["signed_amount"] == "-80000"

        # 3-6. Optional adapters: exercise directly when installed, and test graceful ImportError when absent
        for method_name, mod_name in (
            ("to_pandas", "pandas"),
            ("to_numpy", "numpy"),
            ("to_arrow", "pyarrow"),
            ("to_polars", "polars"),
        ):
            try:
                importlib.import_module(mod_name)
                installed = True
            except ImportError:
                installed = False

            if installed:
                exported = getattr(coll, method_name)()
                assert len(exported) == 3
            else:
                with pytest.raises(ImportError, match=mod_name):
                    getattr(coll, method_name)()

        # Verify adapter invocation works cleanly with stubbed optional modules (no mandatory dependency!)
        fake_pa = SimpleNamespace(Table=SimpleNamespace(from_pylist=lambda rows: {"arrow_rows": len(rows)}))
        fake_pl = SimpleNamespace(DataFrame=lambda rows: {"polars_rows": len(rows)})
        fake_pd = SimpleNamespace(DataFrame=lambda rows: {"pandas_rows": len(rows)})

        orig_import = importlib.import_module

        def _stub_import(name: str, package: str | None = None):
            if name == "pyarrow":
                return fake_pa
            if name == "polars":
                return fake_pl
            if name == "pandas":
                return fake_pd
            return orig_import(name, package)

        monkeypatch.setattr(importlib, "import_module", _stub_import)
        assert coll.to_arrow() == {"arrow_rows": 3}
        assert coll.to_polars() == {"polars_rows": 3}
        assert coll.to_pandas() == {"pandas_rows": 3}

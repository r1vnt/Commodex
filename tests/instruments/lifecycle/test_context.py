"""Unit tests for commodex.instruments.lifecycle.context."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from commodex.core.calendar.types import DateRange, DeliveryPeriod, YearMonth
from commodex.instruments.lifecycle.context import (
    HistoricalKnowledgeBasis,
    LifecycleContext,
    LifecycleGenerationContext,
    LifecycleHistoricalContext,
    LifecycleProcessingContext,
    LifecycleReconciliationContext,
    LifecycleResolutionContext,
    LifecycleScenarioContext,
)
from commodex.instruments.lifecycle.enums import LifecycleEventStatus, LifecycleEventType
from commodex.instruments.lifecycle.types import LifecycleEvent
from commodex.instruments.specifications.registry import SpecificationRegistry


def test_base_context_with_all_registries_and_contract_fields() -> None:
    spec_reg = SpecificationRegistry()
    dp = DeliveryPeriod(interval=DateRange(date(2027, 6, 1), date(2027, 7, 1)), timezone="UTC", commodity="CRUDE_OIL")
    ctx = LifecycleContext(
        instrument_id="COMMODEX:CL:2027M06",
        product_id="CL",
        contract_reference="CLM27",
        trade_date=date(2027, 1, 15),
        contract_month="2027-06",
        delivery_period=dp,
        specification_version="1.0.0",
        effective_date=date(2027, 1, 15),
        as_of=datetime(2027, 1, 15, 12, 0, tzinfo=UTC),
        calendar_registry={"mock": "cal_reg"},
        convention_registry={"mock": "conv_reg"},
        specification_registry=spec_reg,
    )
    assert ctx.contract_month == YearMonth(2027, 6)
    assert ctx.contract_reference == "CLM27"
    assert ctx.trade_date == date(2027, 1, 15)
    assert ctx.delivery_period == dp
    assert ctx.specification_registry is spec_reg

    updated = ctx.with_overrides(effective_date=date(2027, 2, 1))
    assert updated.effective_date == date(2027, 2, 1)
    assert ctx.effective_date == date(2027, 1, 15)

    with pytest.raises(ValueError):
        LifecycleContext(contract_month="not-a-month")


def test_all_six_specialised_lifecycle_contexts() -> None:
    # 1. Generation context
    gen = LifecycleGenerationContext(
        instrument_id="COMMODEX:CL:2027M06",
        contract_month=YearMonth(2027, 6),
        horizon_start=date(2027, 1, 1),
        horizon_end=date(2027, 12, 31),
        include_projected=True,
        include_optional_events=True,
    )
    assert isinstance(gen, LifecycleContext)
    with pytest.raises(ValueError):
        LifecycleGenerationContext(horizon_start=date(2027, 12, 1), horizon_end=date(2027, 1, 1))

    # 2. Resolution context
    res = LifecycleResolutionContext(
        product_id="CL",
        venue_id="XNYM",
        jurisdiction="US",
        provider_id="exchange_feed",
        pinned_rule_versions={"RULE.EXP": "2.0.0"},
    )
    assert res.pinned_rule_versions["RULE.EXP"] == "2.0.0"

    # 3. Processing context (requires explicit deterministic processing_time)
    with pytest.raises(ValueError):
        LifecycleProcessingContext(instrument_id="COMMODEX:CL:2027M06")
    proc = LifecycleProcessingContext(
        instrument_id="COMMODEX:CL:2027M06",
        processing_time=datetime(2027, 5, 20, 16, 0, tzinfo=UTC),
        strict_dependencies=True,
        actor_id="settlement_engine",
        idempotency_key="idem-001",
    )
    assert proc.idempotency_key == "idem-001"

    # 4. Historical context (requires explicit as_of to prevent look-ahead bias)
    with pytest.raises(ValueError):
        LifecycleHistoricalContext(instrument_id="COMMODEX:CL:2027M06")
    hist = LifecycleHistoricalContext(
        instrument_id="COMMODEX:CL:2027M06",
        as_of=datetime(2026, 12, 1, 0, 0, tzinfo=UTC),
        knowledge_basis=HistoricalKnowledgeBasis.PUBLISHED_ONLY,
        snapshot_id="SNAP.20261201",
    )
    assert hist.knowledge_basis is HistoricalKnowledgeBasis.PUBLISHED_ONLY

    # 5. Scenario context (must remain isolated)
    hypo_ev = LifecycleEvent(
        event_id="EVT.SCEN.EARLY",
        instrument_id="COMMODEX:CL:2027M06",
        event_type=LifecycleEventType.EARLY_TERMINATION,
        status=LifecycleEventStatus.PROJECTED,
        scheduled_at=date(2027, 4, 15),
    )
    scen = LifecycleScenarioContext(
        scenario_id="SCEN.STRESS.1",
        scenario_name="Force majeure early termination",
        instrument_id="COMMODEX:CL:2027M06",
        hypothetical_events=(hypo_ev,),
        event_overrides={"EVT.FSD": {"scheduled_at": "2027-04-20"}},
    )
    assert scen.isolated is True and len(scen.hypothetical_events) == 1
    with pytest.raises(ValueError):
        LifecycleScenarioContext(scenario_id="SCEN.BAD", isolated=False)

    # 6. Reconciliation context
    recon = LifecycleReconciliationContext(
        reconciliation_id="RECON.20270520",
        scheduled_source_id="commodex_schedule",
        observed_source_id="clearing_feed",
        date_tolerance_days=1,
        time_tolerance=timedelta(minutes=5),
        ignore_event_types=(LifecycleEventType.ARCHIVAL,),
    )
    assert LifecycleEventType.ARCHIVAL in recon.ignore_event_types
    with pytest.raises(ValueError):
        LifecycleReconciliationContext(reconciliation_id="RECON.BAD", date_tolerance_days=-1)

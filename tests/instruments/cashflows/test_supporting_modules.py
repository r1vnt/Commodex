"""Comprehensive unit tests for all 11 supporting modules: registry, resolution, normalisation, validation, serialisation, versioning, fingerprinting, batch, vectorised, filtering, and querying."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from commodex.core.conventions.enums import RoundingMode
from commodex.instruments.cashflows import (
    AgreementReference,
    AmountAssumption,
    AmountPrecisionPolicy,
    AmountProvenance,
    CashFlow,
    CashFlowComponent,
    CashFlowComponentKind,
    CashFlowDirection,
    CashFlowMetadata,
    CashFlowState,
    CashFlowStatus,
    CashFlowType,
    ConditionalAmount,
    CustomCashFlowType,
    DateWindow,
    EstimatedAmount,
    FormulaAmount,
    InvoiceReference,
    InvoiceStatus,
    KnownAmount,
    Money,
    NettingEligibility,
    PartialAmount,
    PartyReference,
    PaymentStatus,
    PayoffReference,
    ProjectedAmount,
    RevisionLink,
    ScenarioAmount,
    SettlementMethod,
    SettlementReference,
    UnresolvedAmount,
    ZeroAmount,
)
from commodex.instruments.cashflows.batch import InstrumentBatchItem, generate_cashflows_batch
from commodex.instruments.cashflows.filtering import (
    amount_at_least,
    by_currency,
    by_direction,
    has_tag,
    is_determined,
)
from commodex.instruments.cashflows.fingerprinting import (
    calculation_fingerprint,
    fingerprint_cashflow,
    fingerprint_collection,
    record_fingerprint,
    stable_obligation_identity,
)
from commodex.instruments.cashflows.generation import (
    CashFlowContext as GenContext,
    CashFlowGenerationEngine,
    ScheduledPaymentInput,
)
from commodex.instruments.cashflows.normalisation import (
    normalise_cashflow,
    normalise_cashflow_type,
    normalise_currency,
    normalise_money_to_major,
)
from commodex.instruments.cashflows.querying import query_cashflows
from commodex.instruments.cashflows.registry import CashFlowRegistry
from commodex.instruments.cashflows.resolution import (
    resolve_cashflow_dependencies,
    topological_resolution_order,
)
from commodex.instruments.cashflows.serialisation import (
    cashflow_from_json,
    cashflow_to_json,
    deserialise_cashflow,
    serialise_cashflow,
)
from commodex.instruments.cashflows.validation import validate_cashflow, validate_cashflows
from commodex.instruments.cashflows.vectorised import (
    NumericalPrecisionMode,
    vectorise_scenario_cashflows,
)
from commodex.instruments.cashflows.versioning import (
    CashFlowRevisionHistory,
    SchemaMigrationStep,
    SchemaMigrator,
)

DESK = PartyReference(party_id="DESK-1", role="desk", legal_entity_identifier="LEI-DESK-1")
BANK = PartyReference(party_id="BANK-1", role="counterparty", legal_entity_identifier="LEI-BANK-1")
TS = datetime(2026, 7, 15, 14, 30, tzinfo=timezone.utc)


@dataclass(frozen=True)
class _BatchInst:
    instrument_id: str
    version: str = "1.0.0"
    instrument_type: str = "swap"

    def get_terms(self) -> SimpleNamespace:
        return SimpleNamespace()


class TestRegistryResolutionNormalisationValidation:
    def test_registry_discovery_conflict_detection_policies_and_snapshots(self) -> None:
        reg = CashFlowRegistry()
        gen1 = CashFlowGenerationEngine()
        gen2 = CashFlowGenerationEngine()

        reg.register_generator("gen_swap_primary", gen1, instrument_types=("swap",), priority=10)
        reg.register_generator("gen_swap_fallback", gen2, instrument_types=("swap",), priority=50)
        reg.register_alias("swap_default", "gen_swap_primary")
        reg.register_policy("strict_rounding", AmountPrecisionPolicy(decimal_places=2), policy_kind="rounding")

        assert reg.get_generator("swap_default") is gen1
        assert reg.resolve_generator_for("swap") is gen1
        assert reg.get_policy("strict_rounding").decimal_places == 2

        snap = reg.create_snapshot()
        # Equal-priority conflict must raise ValueError rather than picking arbitrarily
        reg.register_generator("gen_swap_conflict", gen2, instrument_types=("swap",), priority=10)
        with pytest.raises(ValueError, match="Ambiguous"):
            reg.resolve_generator_for("swap")

        reg.restore_snapshot(snap)
        assert reg.resolve_generator_for("swap") is gen1

    def test_dependency_resolution_topological_order_and_cycle_rejection(self) -> None:
        cf_base = CashFlow(
            cashflow_id="CF-BASE",
            instrument_id="I1",
            cashflow_type=CashFlowType.DELIVERY_PAYMENT,
            amount=UnresolvedAmount(currency="USD", outstanding_inputs=("brent_fix",)),
            currency="USD",
            direction=CashFlowDirection.PAY,
            payment_date=None,
            payer=DESK,
            receiver=BANK,
            status=CashFlowStatus.UNRESOLVED,
        )
        cf_cond = CashFlow(
            cashflow_id="CF-BONUS",
            instrument_id="I1",
            cashflow_type=CashFlowType.REBATE,
            amount=ConditionalAmount(
                currency="USD",
                condition_expression="base >= 100000",
                if_true_amount=KnownAmount(value=Decimal("5000"), currency="USD"),
                if_false_amount=ZeroAmount(currency="USD"),
                outstanding_inputs=("CF-BASE",),
            ),
            currency="USD",
            direction=CashFlowDirection.RECEIVE,
            payment_date=date(2026, 8, 10),
            payer=BANK,
            receiver=DESK,
            status=CashFlowStatus.UNRESOLVED,
        )

        # CF-BONUS depends on CF-BASE -> CF-BASE resolves first, then CF-BONUS evaluates condition
        res = resolve_cashflow_dependencies(
            (cf_cond, cf_base),
            dependencies={"CF-BONUS": ("CF-BASE",)},
            date_resolvers={"CF-BASE": lambda cf, m: date(2026, 8, 5)},
            amount_resolvers={"CF-BASE": lambda cf, m: Decimal("120000")},
            condition_evaluators={"CF-BONUS": lambda cf, m: (m["CF-BASE"].amount.value or Decimal("0")) >= Decimal("100000")},
        )
        assert res.execution_order == ("CF-BASE", "CF-BONUS")
        assert res.cashflows["CF-BASE"].payment_date == date(2026, 8, 5)
        assert res.cashflows["CF-BASE"].amount.value == Decimal("120000")
        assert res.cashflows["CF-BONUS"].amount.value == Decimal("5000")
        assert res.unresolved_ids == ()

        with pytest.raises(ValueError, match="Circular"):
            topological_resolution_order(("A", "B"), {"A": ("B",), "B": ("A",)})

    def test_normalisation_and_validation(self) -> None:
        assert normalise_currency("GBp", allow_fractional=True) == "GBp"
        assert normalise_currency("GBp", allow_fractional=False) == "GBP"
        assert normalise_cashflow_type("  Swap-Settlement ") is CashFlowType.SWAP_SETTLEMENT
        assert isinstance(normalise_cashflow_type("bespoke_levy"), CustomCashFlowType)
        assert normalise_money_to_major(Money(Decimal("250"), "GBp")) == Money(Decimal("2.50"), "GBP")

        cf = CashFlow(
            cashflow_id="CF-N1",
            instrument_id="I1",
            cashflow_type=CashFlowType.FEE,
            amount=KnownAmount(value=Decimal("100.126"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 8, 1),
            payer=DESK,
            receiver=BANK,
            metadata=CashFlowMetadata(
                settlement_method=SettlementMethod.CLEARING_HOUSE,
                netting_eligibility=NettingEligibility.BILATERAL_ONLY,
            ),
        )
        norm = normalise_cashflow(cf, precision_policy=AmountPrecisionPolicy(decimal_places=2))
        assert norm.amount.value == Decimal("100.13")
        assert norm.state is not None

        # Contractual conflict (CLEARING_HOUSE + BILATERAL_ONLY) caught by validation
        rep = validate_cashflow(cf)
        assert rep.is_valid is False
        assert any(i.code == "CLEARING_BILATERAL_CONFLICT" for i in rep.errors)
        with pytest.raises(ValueError, match="CLEARING_BILATERAL_CONFLICT"):
            rep.raise_if_invalid()

        # Duplicate ID check
        dup_rep = validate_cashflows((cf, cf))
        assert any(i.code == "DUPLICATE_CASHFLOW_ID" for i in dup_rep.errors)


class TestSerialisationVersioningAndFingerprinting:
    def test_lossless_json_roundtrip_across_all_amount_types_and_rich_metadata(self) -> None:
        rich_cf = CashFlow(
            cashflow_id="CF-SER-1",
            instrument_id="INST-LNG-99",
            cashflow_type=CashFlowType.SWAP_SETTLEMENT,
            amount=ScenarioAmount(
                scenario_id="STRESS-UP",
                scenario_name="High Gas Stress",
                value=Decimal("123456.789012345678901234"),
                currency="USD",
                formula="10000 * (ttf_nov - 35.25)",
                payoff_reference=PayoffReference(payoff_id="PO-99", payoff_type="swap", version="2", currency="USD"),
                known_inputs={"fixed_price": Decimal("35.25"), "volume": Decimal("10000")},
                assumptions=(AmountAssumption(name="ttf_nov", value=Decimal("47.5956789012345678901234"), source="curve"),),
                observation_versions={"ttf_nov": "v3"},
                precision_policy=AmountPrecisionPolicy(decimal_places=4, rounding_mode=RoundingMode.HALF_EVEN),
                provenance=AmountProvenance(source="engine", methodology="swap", calculated_at=TS, input_references=("OBS-1",)),
            ),
            currency="USD",
            direction=CashFlowDirection.RECEIVE,
            payment_date=date(2026, 12, 5),
            determination_date=date(2026, 12, 1),
            accrual_start=date(2026, 11, 1),
            accrual_end=date(2026, 11, 30),
            payer=BANK,
            receiver=DESK,
            leg_id="LEG-FLOAT",
            obligation_id="OBL-LNG-99",
            payoff_reference=PayoffReference(payoff_id="PO-99", payoff_type="swap", version="2", currency="USD"),
            settlement_reference=SettlementReference(settlement_id="SET-1", clearing_house_id="ICEU"),
            status=CashFlowStatus.PROJECTED,
            state=CashFlowState(invoice_status=InvoiceStatus.PROVISIONAL, payment_status=PaymentStatus.UNPAID),
            components=(
                CashFlowComponent(
                    component_id="C1",
                    kind=CashFlowComponentKind.BASE_AMOUNT,
                    amount=Decimal("123456.789012345678901234"),
                    currency="USD",
                    direction=CashFlowDirection.RECEIVE,
                    attributes={"exact_qty": Decimal("10000.5")},
                ),
            ),
            metadata=CashFlowMetadata(
                trade_id="TRD-1",
                commodity_id="LNG-JKM",
                delivery_period=DateWindow(date(2026, 11, 1), date(2026, 11, 30)),
                invoice_reference=InvoiceReference(invoice_id="INV-1"),
                agreement_reference=AgreementReference(agreement_id="ISDA-1"),
                settlement_method=SettlementMethod.CASH_WIRE,
                calculated_at=TS,
                revision=RevisionLink(prior_cashflow_id="CF-SER-0", revision_reason="rerun"),
                source_specification_version="SPEC-2026.3",
                tags=frozenset({"stress", "lng"}),
                attributes={"custom_dec": Decimal("99.9999")},
            ),
            version=3,
        )

        raw = cashflow_to_json(rich_cf)
        restored = cashflow_from_json(raw)
        assert restored == rich_cf
        assert isinstance(restored.amount, ScenarioAmount)
        assert restored.amount.value == Decimal("123456.789012345678901234")
        assert restored.amount.scenario_id == "STRESS-UP"
        assert restored.metadata.calculated_at == TS
        assert restored.metadata.attributes["custom_dec"] == Decimal("99.9999")

        # Round-trip FormulaAmount, ConditionalAmount, PartialAmount, EstimatedAmount, ProjectedAmount, UnresolvedAmount, ZeroAmount
        for amt in (
            FormulaAmount(currency="USD", formula="Q*(S-K)", outstanding_inputs=("S",)),
            ConditionalAmount(currency="USD", condition_expression="S>80", if_true_amount=KnownAmount(value=Decimal("50"), currency="USD"), if_false_amount=ZeroAmount(currency="USD")),
            PartialAmount(currency="USD", known_value=Decimal("25"), resolved_component_ids=("r1",), unresolved_component_ids=("u1",)),
            EstimatedAmount(currency="USD", value=Decimal("75"), assumptions=(AmountAssumption(name="est", value="1"),)),
            ProjectedAmount(currency="USD", value=Decimal("80"), projection_date=date(2026, 8, 1)),
            UnresolvedAmount(currency="USD", outstanding_inputs=("fix1",), unresolved_reason="pending"),
            ZeroAmount(currency="USD", reason="at_the_money"),
        ):
            cf_test = replace(rich_cf, amount=amt, components=())
            assert cashflow_from_json(cashflow_to_json(cf_test)) == cf_test

    def test_schema_migrator_revision_history_and_stable_obligation_identity_vs_fingerprints(self) -> None:
        # Chained schema migration 0.8.0 -> 0.9.0 -> 1.0.0
        migrator = SchemaMigrator(target_version="1.0.0")
        migrator.register(SchemaMigrationStep(from_version="0.8.0", to_version="0.9.0", migrate=lambda d: {**d, "version": d.get("version", 1)}))
        migrator.register(SchemaMigrationStep(from_version="0.9.0", to_version="1.0.0", migrate=lambda d: d))

        cf_v1 = CashFlow(
            cashflow_id="CF-FP-1",
            instrument_id="INST-FP",
            obligation_id="OBL-FP-1",
            cashflow_type=CashFlowType.SWAP_SETTLEMENT,
            amount=UnresolvedAmount(currency="USD", outstanding_inputs=("brent_jul",)),
            currency="USD",
            direction=CashFlowDirection.RECEIVE,
            payment_date=date(2026, 8, 5),
            payer=BANK,
            receiver=DESK,
            status=CashFlowStatus.UNRESOLVED,
            version=1,
        )
        legacy_payload = {**serialise_cashflow(cf_v1), "schema_version": "0.8.0"}
        migrated = migrator.migrate(legacy_payload)
        assert migrated["schema_version"] == "1.0.0"
        assert migrated["metadata"]["attributes"]["schema_migrations_applied"] == ["0.8.0->0.9.0", "0.9.0->1.0.0"]
        assert deserialise_cashflow(migrated).cashflow_id == "CF-FP-1"

        # v2 resolves the fixing; v3 changes operational status to SETTLED without changing calculation
        cf_v2 = replace(cf_v1, amount=KnownAmount(value=Decimal("50000"), currency="USD"), status=CashFlowStatus.CONFIRMED, version=2)
        cf_v3 = replace(cf_v2, status=CashFlowStatus.SETTLED, version=3)

        # Stable obligation identity stays IDENTICAL across all 3 versions!
        assert stable_obligation_identity(cf_v1) == stable_obligation_identity(cf_v2) == stable_obligation_identity(cf_v3)
        # Calculation fingerprint changes from v1 -> v2 (fixing resolved), but stays IDENTICAL from v2 -> v3!
        assert calculation_fingerprint(cf_v1) != calculation_fingerprint(cf_v2)
        assert calculation_fingerprint(cf_v2) == calculation_fingerprint(cf_v3)
        # Record fingerprint is distinct for every persisted version!
        assert len({record_fingerprint(cf_v1), record_fingerprint(cf_v2), record_fingerprint(cf_v3)}) == 3
        assert fingerprint_cashflow(cf_v2).version == 2
        assert fingerprint_collection((cf_v1, cf_v2)) == fingerprint_collection((cf_v2, cf_v1))

        hist = CashFlowRevisionHistory().add_revision(cf_v1, recorded_at=TS).add_revision(cf_v2, recorded_at=TS)
        assert hist.is_superseded(1) is True
        assert hist.is_superseded(2) is False
        diff = hist.diff_versions(1, 2)
        assert diff.amount_changed is True
        assert diff.old_amount is None and diff.new_amount == "50000"


class TestBatchVectorisedFilteringAndQuerying:
    def test_batch_generation_with_leg_filter_and_error_isolation(self) -> None:
        inst1 = _BatchInst("INST-1")
        inst2 = _BatchInst("INST-2")
        ctx1 = GenContext(
            evaluation_time=TS,
            perspective_party=DESK,
            payment_schedule_entries=(
                ScheduledPaymentInput(schedule_key="leg-a", leg_id="LEG-A", currency="USD", cashflow_type=CashFlowType.FEE, payer=DESK, receiver=BANK, payment_date=date(2026, 8, 1), amount=Decimal("100")),
                ScheduledPaymentInput(schedule_key="leg-b", leg_id="LEG-B", currency="USD", cashflow_type=CashFlowType.FEE, payer=DESK, receiver=BANK, payment_date=date(2026, 8, 1), amount=Decimal("200")),
            ),
        )
        # Pass invalid context for inst2 to verify continue_on_error isolation
        batch = generate_cashflows_batch(
            (
                InstrumentBatchItem(instrument=inst1, context=ctx1, leg_ids=("LEG-A",)),
                InstrumentBatchItem(instrument=inst2, context="invalid_context"),
            ),
            continue_on_error=True,
        )
        assert batch.succeeded_count == 1
        assert batch.failed_count == 1
        assert batch.failed_instrument_ids == ("INST-2",)
        assert len(batch.combined_cashflows) == 1
        assert batch.combined_cashflows[0].leg_id == "LEG-A"

    def test_vectorised_explicit_axes_decimal_and_float64_with_missing_and_conditional_masks(self) -> None:
        cf_known_bull = CashFlow(cashflow_id="CF-1", instrument_id="INST-A", cashflow_type=CashFlowType.SWAP_SETTLEMENT, amount=ScenarioAmount(scenario_id="BULL", value=Decimal("100"), currency="USD"), currency="USD", direction=CashFlowDirection.RECEIVE, payment_date=date(2026, 9, 1), payer=BANK, receiver=DESK)
        cf_known_bear = replace(cf_known_bull, amount=ScenarioAmount(scenario_id="BEAR", value=Decimal("40"), currency="USD"), direction=CashFlowDirection.PAY)
        cf_missing_bull = CashFlow(cashflow_id="CF-2", instrument_id="INST-A", cashflow_type=CashFlowType.SWAP_SETTLEMENT, amount=UnresolvedAmount(currency="USD", outstanding_inputs=("missing_fix",)), currency="USD", direction=CashFlowDirection.RECEIVE, payment_date=date(2026, 9, 1), payer=BANK, receiver=DESK, status=CashFlowStatus.UNRESOLVED)
        cf_cond_bear = CashFlow(cashflow_id="CF-2", instrument_id="INST-A", cashflow_type=CashFlowType.OPTION_SETTLEMENT, amount=ConditionalAmount(currency="USD", condition_expression="S>90"), currency="USD", direction=CashFlowDirection.RECEIVE, payment_date=date(2026, 9, 1), payer=BANK, receiver=DESK, status=CashFlowStatus.UNRESOLVED)

        # 1. EXACT_DECIMAL mode
        t_dec = vectorise_scenario_cashflows(
            {"BULL": (cf_known_bull, cf_missing_bull), "BEAR": (cf_known_bear, cf_cond_bear)},
            currency="USD",
            precision_mode=NumericalPrecisionMode.EXACT_DECIMAL,
        )
        assert t_dec.axes == ("instrument", "cashflow", "scenario")
        assert t_dec.shape == (1, 2, 2)
        assert t_dec.value_at("INST-A", "CF-1", "BULL") == Decimal("100")
        assert t_dec.value_at("INST-A", "CF-1", "BEAR") == Decimal("-40")
        # Missing & conditional entries MUST NOT become zero!
        assert t_dec.value_at("INST-A", "CF-2", "BULL") is None
        assert t_dec.is_missing("INST-A", "CF-2", "BULL") is True
        assert t_dec.is_conditional("INST-A", "CF-2", "BEAR") is True
        assert t_dec.is_missing("INST-A", "CF-2", "BEAR") is True

        # Strict sum over cashflow axis propagates missingness (None)
        strict_sum = t_dec.sum_over_axis("cashflow", skip_missing=False)
        assert strict_sum.values[0][0] is None
        assert strict_sum.missing_mask[0][0] is True

        # Skip-missing sum aggregates valid cells while reporting excluded_missing_counts
        skip_sum = t_dec.sum_over_axis("cashflow", skip_missing=True)
        assert skip_sum.values[0][0] == Decimal("100")
        assert skip_sum.values[0][1] == Decimal("-40")
        assert skip_sum.excluded_missing_counts[0][0] == 1

        # 2. FLOAT64 mode uses NaN (never 0.0!) for missing values
        t_f64 = vectorise_scenario_cashflows(
            {"BULL": (cf_known_bull, cf_missing_bull), "BEAR": (cf_known_bear, cf_cond_bear)},
            currency="USD",
            precision_mode=NumericalPrecisionMode.FLOAT64,
        )
        assert math.isnan(t_f64.value_at("INST-A", "CF-2", "BULL"))
        assert t_f64.value_at("INST-A", "CF-1", "BULL") == 100.0

    def test_composable_filtering_predicates_and_structured_query(self) -> None:
        cfs = (
            CashFlow(cashflow_id="Q1", instrument_id="I1", cashflow_type=CashFlowType.FEE, amount=KnownAmount(value=Decimal("500"), currency="USD"), currency="USD", direction=CashFlowDirection.PAY, payment_date=date(2026, 8, 1), payer=DESK, receiver=BANK, metadata=CashFlowMetadata(tags=frozenset({"priority"}))),
            CashFlow(cashflow_id="Q2", instrument_id="I1", cashflow_type=CashFlowType.SWAP_SETTLEMENT, amount=KnownAmount(value=Decimal("2000"), currency="USD"), currency="USD", direction=CashFlowDirection.RECEIVE, payment_date=date(2026, 8, 10), payer=BANK, receiver=DESK),
            CashFlow(cashflow_id="Q3", instrument_id="I2", cashflow_type=CashFlowType.FEE, amount=KnownAmount(value=Decimal("3000"), currency="EUR"), currency="EUR", direction=CashFlowDirection.PAY, payment_date=date(2026, 8, 20), payer=DESK, receiver=BANK),
        )

        pred = by_currency("USD") & (amount_at_least(1000) | has_tag("priority")) & ~by_direction(CashFlowDirection.NEUTRAL)
        q_res = (
            query_cashflows()
            .where(pred)
            .where(is_determined())
            .order_by("amount", reverse=True)
            .limit(1)
            .execute(cfs)
        )
        assert q_res.total_matched == 2
        assert q_res.returned_count == 1
        assert q_res.matches[0].cashflow_id == "Q2"
        assert q_res.totals_by_currency == {"USD": Decimal("2000")}

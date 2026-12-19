"""Tests for commodex.instruments.base.types (Sections 3.1 - 3.4)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from fractions import Fraction
import json
import math

import pytest

from commodex.core.calendar.types import UTCTimestamp
from commodex.core.conventions.types import ConventionReference
from commodex.core.units.types import ExposureQuantity, PhysicalQuantity
from commodex.instruments.base import base as base_mod
from commodex.instruments.base.types import (
    CalendarReference,
    CashFlowReference,
    ContractId,
    InstrumentCapabilities,
    InstrumentCapability,
    InstrumentCompositionResult,
    InstrumentConstraint,
    InstrumentConstructionContext,
    InstrumentContext,
    InstrumentDependency,
    InstrumentDependencyGraph,
    InstrumentExposure,
    InstrumentFingerprint,
    InstrumentId,
    InstrumentLeg,
    InstrumentMetadata,
    InstrumentNormalisationResult,
    InstrumentNotional,
    InstrumentObligation,
    InstrumentOptionality,
    InstrumentQuantity,
    InstrumentReference,
    InstrumentResolutionContext,
    InstrumentRevision,
    InstrumentSnapshot,
    InstrumentTerms,
    InstrumentValidationContext,
    InstrumentValidationIssue,
    InstrumentValidationResult,
    InstrumentVersion,
    LegId,
    LifecycleReference,
    ObservationReference,
    ObservationRequirement,
    PartyReference,
    PayoffReference,
    PayoffRequirement,
    ProductId,
    SettlementDefinition,
    SimulationInput,
    SpecificationReference,
    UnderlyingReference,
    ValidationSeverity,
)
from commodex.instruments.specifications.enums import UnderlyingType


def test_section_3_1_identity_and_reference_types_reused_and_roundtrip() -> None:
    # Core / Specifications / Lifecycle types are reused directly (same classes, no duplication)
    assert base_mod.InstrumentTerms is InstrumentTerms
    assert base_mod.UnderlyingReference is UnderlyingReference
    assert base_mod.SettlementDefinition is SettlementDefinition

    iid = InstrumentId("SYNTH.BRENT.2027M")
    pid = ProductId("PROD.BRENT")
    cid = ContractId("CTR.BRENT.001")
    ver = InstrumentVersion("1.2.0")
    leg_id = LegId("LEG.FLOAT")
    assert str(iid) == "SYNTH.BRENT.2027M"
    assert str(pid) == "PROD.BRENT"
    assert str(cid) == "CTR.BRENT.001"
    assert str(ver) == "1.2.0"
    assert str(leg_id) == "LEG.FLOAT"

    spec_ref = SpecificationReference("SPEC.BRENT", "1.0.0")
    lc_ref = LifecycleReference(lifecycle_id="LC.BRENT.1", version="1.0.0")
    conv_ref = ConventionReference("SETT.CASH.1", "1.0.0")
    cal_ref = CalendarReference(calendar_id="CAL.ICE", version="2027.1", role="trading")
    inst_ref = InstrumentReference(
        instrument_id=iid,
        version=ver,
        specification_reference=spec_ref,
        role="underlying_future",
        provider_id="exchange_adapter",
    )
    party_ref = PartyReference(
        party_id="PARTY.A",
        role="buyer",
        legal_entity_identifier="549300SYNTHETIC00001",
        account_id="ACC.01",
        jurisdiction="GB",
    )
    obs_ref = ObservationReference(
        observation_id="OBS.BRENT.CLOSE",
        observation_type="benchmark_fixing",
        provider_id="pra",
        benchmark_id="BENCH.BRENT",
        unit="USD/bbl",
        currency="usd",
        calendar_id="CAL.PRA",
    )
    payoff_ref = PayoffReference(
        payoff_id="PAYOFF.LINEAR.1",
        payoff_type="linear_swap",
        is_linear=True,
        formula_reference="FORM.SWAP.V1",
        currency="usd",
        unit="USD/bbl",
        parameters={"strike": Decimal("80.25")},
    )
    cf_ref = CashFlowReference(
        cashflow_id="CF.1",
        currency="usd",
        direction="pay",
        payment_convention_id="PAY.NET5",
        calendar_id="CAL.USD",
        is_contingent=False,
    )
    und_ref = UnderlyingReference(
        reference_id="UND.BRENT",
        underlying_type=UnderlyingType.BENCHMARK,
        commodity_id="CRUDE_OIL",
        specification_reference=spec_ref,
        instrument_id=iid,
        benchmark_id="BENCH.BRENT",
        unit="bbl",
        currency="usd",
        weight=Fraction(1, 3),
    )

    assert obs_ref.currency == "USD"
    assert payoff_ref.currency == "USD"
    assert cf_ref.currency == "USD"
    assert und_ref.weight == Fraction(1, 3)
    assert lc_ref.lifecycle_id == "LC.BRENT.1"
    assert conv_ref.convention_id == "SETT.CASH.1"

    # Round-trip serialisation preserves Fraction, Decimal, and typed references
    assert InstrumentReference.from_dict(json.loads(json.dumps(inst_ref.to_dict()))) == inst_ref
    assert CalendarReference.from_dict(json.loads(json.dumps(cal_ref.to_dict()))) == cal_ref
    assert PartyReference.from_dict(json.loads(json.dumps(party_ref.to_dict()))) == party_ref
    assert ObservationReference.from_dict(json.loads(json.dumps(obs_ref.to_dict()))) == obs_ref
    assert PayoffReference.from_dict(json.loads(json.dumps(payoff_ref.to_dict()))) == payoff_ref
    assert CashFlowReference.from_dict(json.loads(json.dumps(cf_ref.to_dict()))) == cf_ref
    und_rt = UnderlyingReference.from_dict(json.loads(json.dumps(und_ref.to_dict())))
    assert und_rt == und_ref
    assert und_rt.weight == Fraction(1, 3)


def test_section_3_2_economic_and_contractual_types_with_core_units() -> None:
    # Physical quantity backed by Core Units PhysicalQuantity
    pq = PhysicalQuantity(Decimal("1000"), "barrel", commodity_id="CRUDE_OIL")
    iq = InstrumentQuantity(
        quantity=pq,
        basis="nominal",
        multiplier=Fraction(1, 1),
        lot_size=Decimal("1000"),
    )
    assert iq.is_unit_aware is True
    assert iq.physical_quantity is not None
    assert iq.quantity == Decimal("1000")
    assert str(iq.commodity_id) == "CRUDE_OIL"

    # Also auto-wraps when given Decimal + valid Core unit
    iq2 = InstrumentQuantity(quantity=Decimal("25"), unit="tonne", commodity_id="COPPER")
    assert iq2.is_unit_aware is True
    assert isinstance(iq2.physical_quantity, PhysicalQuantity)

    # Notional with exact Decimal & Fraction FX
    notional = InstrumentNotional(
        amount=Decimal("82500.50"),
        currency="usd",
        quantity=iq,
        reference_price=Decimal("82.5005"),
        price_unit="USD/bbl",
        fx_rate=Fraction(108, 100),
    )
    assert notional.currency == "USD"
    assert InstrumentNotional.from_dict(json.loads(json.dumps(notional.to_dict()))).amount == Decimal("82500.50")

    # Exposure backed by Core Units ExposureQuantity
    und = UnderlyingReference(reference_id="UND.CU", commodity_id="COPPER", unit="tonne", currency="USD")
    eq = ExposureQuantity(Decimal("-25"), "tonne", risk_factor="UND.CU")
    exp = InstrumentExposure(
        exposure_id="EXP.1",
        underlying_reference=und,
        direction="short",
        exposure_quantity=eq,
        ratio=Fraction(3, 4),
    )
    assert exp.exposure_quantity is not None
    assert exp.quantity_amount == Decimal("-25")
    assert exp.ratio == Fraction(3, 4)
    exp_rt = InstrumentExposure.from_dict(json.loads(json.dumps(exp.to_dict())))
    assert exp_rt.ratio == Fraction(3, 4)
    assert exp_rt.quantity_amount == Decimal("-25")

    # Obligations, constraints, optionalities, capabilities, legs, terms
    buyer = PartyReference(party_id="BUYER.1", role="buyer")
    seller = PartyReference(party_id="SELLER.1", role="seller")
    ob = InstrumentObligation(
        obligation_id="OB.1",
        obligation_type="physical_delivery",
        payer_reference=seller,
        receiver_reference=buyer,
        quantity=iq2,
        due_date=date(2027, 6, 15),
    )
    constraint = InstrumentConstraint(
        constraint_id="CON.TOL",
        constraint_type="quantity_tolerance",
        min_value=Decimal("24.5"),
        max_value=Decimal("25.5"),
        unit="tonne",
    )
    opt = InstrumentOptionality(
        optionality_id="OPT.SWING",
        optionality_type="quantity_swing",
        holder_reference=buyer,
        exercise_style="american",
        notice_period_days=2,
        window_start=date(2027, 6, 1),
        window_end=date(2027, 6, 30),
        settlement_options=("physical", "cash"),
    )
    caps = InstrumentCapabilities(frozenset({InstrumentCapability.PHYSICAL, InstrumentCapability.CONTINGENT}))
    assert caps.has(InstrumentCapability.PHYSICAL)
    assert caps.supports_all((InstrumentCapability.PHYSICAL, "contingent"))
    assert InstrumentCapability.CONTINGENT in caps
    assert len(caps.union({InstrumentCapability.DELIVERABLE})) == 3

    leg = InstrumentLeg(
        leg_id=LegId("LEG.1"),
        role="floating",
        direction="receive",
        underlying_references=(und,),
        quantity=iq2,
        notional=notional,
        settlement_definition=SettlementDefinition(settlement_method="cash", settlement_currency="USD"),
        weight=Fraction(1, 2),
        currency="USD",
        effective_date=date(2027, 6, 1),
        maturity_date=date(2027, 6, 30),
    )
    terms = InstrumentTerms(
        effective_date=date(2027, 6, 1),
        maturity_date=date(2027, 6, 30),
        currency="USD",
        quantity_definition=iq2,
        notional_definition=notional,
        settlement_definition=SettlementDefinition(settlement_method="physical", delivery_mechanism="warehouse_warrant"),
        observation_requirements=(
            ObservationRequirement(
                requirement_id="OBS.1",
                observation_type="benchmark_fixing",
                reference_id="BENCH.LME.CU",
                observation_reference=ObservationReference(observation_id="OBS.LME.CU"),
            ),
        ),
        payoff_requirements=(PayoffRequirement(payoff_type="linear_forward", required_inputs=("spot",)),),
        obligations=(ob,),
        constraints=(constraint,),
        optionalities=(opt,),
        parties=(buyer, seller),
        legs=(leg,),
    )
    terms_rt = InstrumentTerms.from_dict(json.loads(json.dumps(terms.to_dict())))
    assert len(terms_rt.legs) == 1
    assert terms_rt.legs[0].weight == Fraction(1, 2)
    assert terms_rt.obligations[0].due_date == date(2027, 6, 15)
    assert terms_rt.constraints[0].max_value == Decimal("25.5")
    assert terms_rt.optionalities[0].notice_period_days == 2


def test_section_3_3_and_3_4_infrastructure_types_and_strict_representations() -> None:
    now = UTCTimestamp(datetime(2027, 1, 15, 12, 0, tzinfo=timezone.utc))
    base_ctx = InstrumentContext(as_of=now, effective_date=date(2027, 1, 15), currency="usd")
    res_ctx = InstrumentResolutionContext(
        as_of=now,
        product_id="PROD.1",
        provider_ids=("exch", "internal"),
        allow_fallback=True,
    )
    con_ctx = InstrumentConstructionContext(
        as_of=now,
        specification_reference=SpecificationReference("SPEC.1", "1.0.0"),
        default_version="1.0.0",
    )
    val_ctx = InstrumentValidationContext(as_of=now, strict=True, require_settlement_definition=True)
    assert base_ctx.currency == "USD"
    assert res_ctx.allow_fallback is True
    assert con_ctx.strict_validation is True
    assert val_ctx.require_settlement_definition is True

    # Validation issues & result
    warn = InstrumentValidationIssue(code="W001", message="Optional metadata missing", severity=ValidationSeverity.WARNING)
    err = InstrumentValidationIssue(code="E001", message="Missing underlying", severity=ValidationSeverity.ERROR, field_path="underlying_references")
    ok_res = InstrumentValidationResult(is_valid=True, issues=(warn,), instrument_id="SYNTH.1", checked_at=now)
    assert len(ok_res.warnings) == 1 and len(ok_res.errors) == 0
    bad_res = InstrumentValidationResult(is_valid=False, issues=(warn, err), instrument_id="SYNTH.1")
    with pytest.raises(ValueError, match="E001"):
        bad_res.raise_for_errors()
    with pytest.raises(ValueError, match="cannot be is_valid=True"):
        InstrumentValidationResult(is_valid=True, issues=(err,))

    # Fingerprint, revision, snapshot
    fp1 = InstrumentFingerprint(digest="a" * 64, instrument_id="SYNTH.1", version="1.0.0")
    fp2 = InstrumentFingerprint(digest="b" * 64, instrument_id="SYNTH.1", version="1.1.0")
    assert str(fp1) == "a" * 64
    rev = InstrumentRevision(
        revision_id="REV.1",
        instrument_id="SYNTH.1",
        from_version="1.0.0",
        to_version="1.1.0",
        effective_date=date(2027, 2, 1),
        recorded_at=now,
        reason="Updated tick rule",
        previous_fingerprint=fp1,
        new_fingerprint=fp2,
        changes={"tick": Decimal("0.01")},
    )
    snap = InstrumentSnapshot(
        snapshot_id="SNAP.1",
        instrument_id="SYNTH.1",
        version="1.1.0",
        as_of=now,
        payload={"instrument_id": "SYNTH.1", "amount": Decimal("100")},
        metadata=InstrumentMetadata(source_type="internal"),
    )
    assert rev.to_version == "1.1.0"
    assert snap.fingerprint is not None and len(snap.fingerprint.digest) == 64

    # Dependency graph acyclic vs cyclic
    dep = InstrumentDependency(dependency_id="D1", dependency_type="specification", target_id="SPEC.1")
    graph_ok = InstrumentDependencyGraph(root_instrument_id="SYNTH.1", dependencies=(dep,))
    assert graph_ok.has_cycle() is False
    assert graph_ok.targets_of("SYNTH.1") == ("SPEC.1",)
    assert len(graph_ok.by_type("specification")) == 1
    graph_cyc = InstrumentDependencyGraph(
        root_instrument_id="SYNTH.A",
        edges=(("SYNTH.A", "SYNTH.B"), ("SYNTH.B", "SYNTH.A")),
    )
    assert graph_cyc.has_cycle() is True

    # Composition & normalisation results
    comp_res = InstrumentCompositionResult(
        instrument={"id": "COMP"},
        component_ids=("SYNTH.1", "SYNTH.2"),
        weights=(Fraction(1, 2), Fraction(1, 2)),
        fingerprint=fp2,
    )
    norm_res = InstrumentNormalisationResult(
        instrument={"id": "SYNTH.1"},
        original_fingerprint=fp1,
        normalised_fingerprint=fp2,
        applied_steps=("sort_references", "normalise_currency"),
    )
    assert comp_res.weights == (Fraction(1, 2), Fraction(1, 2))
    assert norm_res.changed is True

    # Section 3.4 strict representation guards
    # 1. Float rejected for contractual monetary amounts & exact ratios
    with pytest.raises(TypeError, match="not float"):
        InstrumentNotional(amount=100.5, currency="USD")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="not float"):
        UnderlyingReference(reference_id="U1", weight=0.5)  # type: ignore[arg-type]
    # 2. datetime rejected where exact civil date is required
    with pytest.raises(TypeError, match="exact civil date"):
        InstrumentTerms(effective_date=datetime(2027, 1, 1, tzinfo=timezone.utc))  # type: ignore[arg-type]
    # 3. Naive datetime rejected where timezone-aware intraday timestamp is required
    with pytest.raises(ValueError):
        InstrumentContext(as_of=datetime(2027, 1, 1, 12, 0))
    # 4. Documented SimulationInput accepts finite float and rejects non-finite float
    sim_in = SimulationInput(name="volatility", value=0.25, unit="annualised")
    assert sim_in.value == 0.25
    with pytest.raises(ValueError, match="finite"):
        SimulationInput(name="bad_vol", value=math.inf)

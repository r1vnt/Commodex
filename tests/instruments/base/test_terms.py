"""Tests for commodex.instruments.base.terms (Sections 11.1 & 11.2)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from fractions import Fraction
import json

import pytest

from commodex.core.calendar.types import UTCTimestamp
from commodex.core.conventions.types import ConventionReference
from commodex.instruments.base.enums import PriceType, QuantityType, ReferencePolicy
from commodex.instruments.base.references import (
    BenchmarkReference,
    CalendarReference,
    GradeReference,
    LifecycleReference,
    LocationReference,
    UnderlyingReference,
)
from commodex.instruments.base.terms import (
    CollateralReferences,
    CurrencyTerms,
    DeliveryTerms,
    DisruptionTerms,
    FinancingTerms,
    InstrumentTerms,
    LifecycleTerms,
    OptionalityTerms,
    PaymentTerms,
    PricingTerms,
    ProvenancedValue,
    QuantityTerms,
    SettlementTerms,
    TermOrigin,
    TermProvenance,
    TerminationTerms,
    UnderlyingTerms,
    build_instrument_terms,
    get_term_provenance,
    merge_terms,
    require_term,
    resolve_term_value,
)
from commodex.instruments.base.types import InstrumentConstraint, InstrumentOptionality


def test_section_11_1_all_thirteen_term_categories_and_roundtrip() -> None:
    terms = build_instrument_terms(
        quantity=QuantityTerms(
            quantity=Decimal("50000"),
            unit="bbl",
            quantity_type=QuantityType.FIXED,
            lot_size=Decimal("1000"),
            tolerance_lower=Fraction(2, 100),
            tolerance_upper=Fraction(2, 100),
        ),
        pricing=PricingTerms(
            price_type=PriceType.DIFFERENTIAL,
            currency="usd",
            quotation_unit="USD/bbl",
            benchmark_reference=BenchmarkReference(benchmark_id="BENCH.BRENT"),
            differential=Decimal("1.25"),
            floor_price=Decimal("50"),
            cap_price=Decimal("120"),
            provisional_pricing=True,
        ),
        delivery=DeliveryTerms(
            delivery_mechanism="vessel_loading",
            incoterm="fob",
            location_reference=LocationReference(location_id="LOC.SULLOM_VOE"),
            delivery_start=date(2027, 6, 1),
            delivery_end=date(2027, 6, 10),
            grade_reference=GradeReference(grade_id="GRADE.BRENT"),
            partial_delivery_permitted=False,
        ),
        settlement=SettlementTerms(
            settlement_method="physical",
            settlement_currency="usd",
            delivery_mechanism="vessel_loading",
            convention_reference=ConventionReference("SETT.PHYS.CRUDE", "1.0.0"),
            netting_permitted=False,
        ),
        payment=PaymentTerms(
            payment_currency="usd",
            payment_convention_id="PAY.BOL_PLUS_30",
            payment_lag_days=30,
            lag_day_basis="calendar_days",
            calendar_reference=CalendarReference(calendar_id="CAL.USD.SETT"),
            invoicing_required=True,
            provisional_payment_permitted=True,
        ),
        underlying=UnderlyingTerms(
            underlying_references=(UnderlyingReference(reference_id="UND.BRENT", commodity_id="CRUDE_OIL"),),
            reference_policy=ReferencePolicy.PINNED,
            substitution_permitted=False,
        ),
        optionality=OptionalityTerms(
            optionalities=(InstrumentOptionality(optionality_id="O1", optionality_type="quality_substitution"),),
            notice_period_days=5,
        ),
        lifecycle=LifecycleTerms(
            lifecycle_reference=LifecycleReference(lifecycle_id="LC.CARGO.1", version="1.0.0"),
            effective_date=date(2027, 5, 1),
            maturity_date=date(2027, 7, 15),
        ),
        currency=CurrencyTerms(
            quotation_currency="usd",
            contract_currency="usd",
            settlement_currency="eur",
            payment_currency="eur",
            fx_reference_id="FX.ECB.EURUSD",
            is_quanto=False,
        ),
        financing=FinancingTerms(
            financing_rate=Decimal("0.045"),
            day_count_convention_id="ACT/360",
            financing_currency="usd",
        ),
        collateral=CollateralReferences(
            agreement_reference="CSA.2026.01",
            margin_currency="usd",
            threshold=Decimal("500000"),
            minimum_transfer_amount=Decimal("50000"),
        ),
        disruption=DisruptionTerms(
            fallback_convention_id="FALLBACK.PRA.1",
            force_majeure_clause_ref="GTC.CLAUSE.14",
            deferral_limit_days=10,
        ),
        termination=TerminationTerms(
            early_termination_permitted=True,
            mutual_termination_permitted=True,
            termination_notice_days=15,
            close_out_convention_id="CLOSEOUT.ISDA",
        ),
        constraints=(
            InstrumentConstraint(
                constraint_id="C.QTY",
                constraint_type="quantity_bounds",
                min_value=Decimal("49000"),
                max_value=Decimal("51000"),
                unit="bbl",
            ),
        ),
        provenance={
            "quantity.lot_size": TermProvenance(
                field_path="quantity.lot_size",
                origin=TermOrigin.PRODUCT_SPECIFICATION,
                source_reference="SPEC.BRENT",
                version="1.0.0",
            ),
            "pricing.differential": TermProvenance(
                field_path="pricing.differential",
                origin=TermOrigin.EXPLICIT_CONTRACTUAL_TERM,
                source_reference="CONFIRM.2027.01",
            ),
        },
    )

    assert terms.delivery.incoterm == "FOB"
    assert terms.currency == "USD"
    assert terms.currency_terms.all_currencies == frozenset({"USD", "EUR"})
    assert terms.quantity_definition is not None and terms.quantity_definition.quantity == Decimal("50000")
    assert terms.settlement_definition is not None and terms.settlement_definition.settlement_method == "physical"

    # Full JSON round-trip preserves all 13 sections, Fractions, Decimals, and provenance
    rt = InstrumentTerms.from_dict(json.loads(json.dumps(terms.to_dict())))
    assert rt.quantity == terms.quantity
    assert rt.pricing == terms.pricing
    assert rt.delivery == terms.delivery
    assert rt.settlement == terms.settlement
    assert rt.payment == terms.payment
    assert rt.underlying == terms.underlying
    assert rt.optionality == terms.optionality
    assert rt.lifecycle == terms.lifecycle
    assert rt.currency_terms == terms.currency_terms
    assert rt.financing == terms.financing
    assert rt.collateral == terms.collateral
    assert rt.disruption == terms.disruption
    assert rt.termination == terms.termination
    assert get_term_provenance(rt, "quantity.lot_size").origin is TermOrigin.PRODUCT_SPECIFICATION  # type: ignore[union-attr]
    assert get_term_provenance(rt, "pricing.differential").origin is TermOrigin.EXPLICIT_CONTRACTUAL_TERM  # type: ignore[union-attr]


def test_section_11_2_all_six_origins_merge_provenance_and_no_silent_defaults() -> None:
    assert {o.value for o in TermOrigin} == {
        "product_specification",
        "market_convention",
        "explicit_contractual_term",
        "permitted_override",
        "derived_value",
        "externally_supplied_value",
    }

    pv = ProvenancedValue(
        value=Decimal("744"),
        origin=TermOrigin.DERIVED_VALUE,
        source_reference="CAL.POWER.HOURS",
        note="31 days * 24h",
    )
    assert pv.to_provenance("quantity.quantity").origin is TermOrigin.DERIVED_VALUE

    # Missing contractual term MUST stay None (never silently defaulted)
    sparse = InstrumentTerms(
        pricing=PricingTerms(price_type=PriceType.FIXED),
    )
    assert sparse.pricing.fixed_price is None
    assert sparse.currency is None
    assert sparse.settlement is None

    val, prov = resolve_term_value(sparse, "pricing.fixed_price")
    assert val is None and prov is None
    with pytest.raises(ValueError, match="will not silently substitute"):
        require_term(sparse, "pricing.fixed_price")

    # Merging permitted overrides tracks origin explicitly
    base_terms = build_instrument_terms(
        delivery=DeliveryTerms(location_reference=LocationReference(location_id="LOC.STANDARD")),
        provenance={
            "delivery": TermProvenance(
                field_path="delivery",
                origin=TermOrigin.PRODUCT_SPECIFICATION,
                source_reference="SPEC.GAS",
            )
        },
    )
    override_terms = build_instrument_terms(
        delivery=DeliveryTerms(location_reference=LocationReference(location_id="LOC.ALT_HUB")),
    )
    merged = merge_terms(
        base_terms,
        override_terms,
        override_origin=TermOrigin.PERMITTED_OVERRIDE,
        source_reference="BILATERAL.AMEND.1",
        effective_date=date(2027, 6, 1),
        as_of=UTCTimestamp(datetime(2027, 5, 15, 12, 0, tzinfo=timezone.utc)),
    )
    assert str(require_term(merged, "delivery.location_reference.location_id")) == "LOC.ALT_HUB"
    merged_prov = get_term_provenance(merged, "delivery")
    assert merged_prov is not None
    assert merged_prov.origin is TermOrigin.PERMITTED_OVERRIDE
    assert merged_prov.source_reference == "BILATERAL.AMEND.1"

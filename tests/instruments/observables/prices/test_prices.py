"""Tests for observables/prices/ package (Sections 7.1-7.4)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import importlib

import pytest

from commodex.core.calendar.types import DateRange, DeliveryPeriod
from commodex.instruments.observables.enums import ObservationStatus
from commodex.instruments.observables.history import get_observation_as_of
from commodex.instruments.observables.prices import (
    ContractualFixingEligibility,
    DEFAULT_POWER_BOUNDS,
    PriceObservation,
    PriceScale,
    PriceSourceKind,
    PriceType,
    SettlementClassification,
    apply_differential,
    convert_price_quotation_unit,
    create_assessed_price,
    create_auction_clearing_price,
    create_balancing_price,
    create_bid_offer,
    create_capacity_price,
    create_clearing_price,
    create_closing_price,
    create_daily_settlement_price,
    create_differential_price,
    create_final_settlement_price,
    create_forward_price,
    create_futures_price,
    create_imbalance_price,
    create_indicative_price,
    create_last_traded_price,
    create_model_derived_price,
    create_opening_price,
    create_option_premium_price,
    create_physical_price,
    create_price_range,
    create_provisional_price,
    create_settlement_price,
    create_spot_price,
    derive_midpoint_price,
    ensure_official_fixing,
    is_final_settlement,
    is_negative_price,
    is_preliminary_settlement,
    is_theoretical_settlement,
    is_zero_price,
    normalise_to_major_currency,
    validate_price_observation,
    validate_price_series,
)
from commodex.instruments.observables.types import ObservableReference


def _utc(year: int, month: int, day: int, hour: int = 16, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)


def test_section_7_1_all_twenty_six_price_modules_importable() -> None:
    expected_modules = (
        "base",
        "types",
        "enums",
        "spot",
        "forward",
        "futures",
        "options",
        "settlement",
        "closing",
        "opening",
        "indicative",
        "assessed",
        "auction",
        "transaction",
        "physical",
        "bid_offer",
        "midpoint",
        "price_range",
        "differential",
        "clearing",
        "imbalance",
        "balancing",
        "capacity",
        "negative_prices",
        "validation",
    )
    for mod_name in expected_modules:
        mod = importlib.import_module(f"commodex.instruments.observables.prices.{mod_name}")
        assert mod is not None


def test_section_7_2_and_7_3_price_representation_settlement_classes_and_constructors() -> None:
    # Exact Section 7.3 constructor call shape
    p = PriceObservation(
        observable_reference=ObservableReference(observable_id="PRICE.FUTURE.EXAMPLE.CRUDE.2027Z.SETTLEMENT"),
        amount=Decimal("75.20"),
        currency="USD",
        quotation_unit="bbl",
        price_type=PriceType.SETTLEMENT,
        observation_date=date(2027, 1, 4),
        published_at=_utc(2027, 1, 4, 19, 30),
        status=ObservationStatus.FINAL,
    )
    assert p.amount == Decimal("75.20")
    assert p.is_official_fixing_eligible() is True
    assert validate_price_observation(p, require_official_fixing=True, require_registered_unit=True).is_valid

    # Rejects float (exact Decimal preservation)
    with pytest.raises(TypeError, match="not float"):
        PriceObservation(
            observable_reference="PRICE.FUTURE.EXAMPLE.CRUDE",
            amount=75.20,  # type: ignore[arg-type]
            currency="USD",
            quotation_unit="bbl",
            price_type=PriceType.SETTLEMENT,
            observation_date=date(2027, 1, 4),
        )

    # CME-style settlement classifications: preliminary vs final vs theoretical
    prelim = create_daily_settlement_price(
        "PRICE.FUTURE.CRUDE.Z27",
        amount=Decimal("75.15"),
        currency="USD",
        quotation_unit="bbl",
        observation_date=date(2027, 1, 4),
        settlement_classification=SettlementClassification.PRELIMINARY,
        published_at=_utc(2027, 1, 4, 18, 30),
    )
    final_s = create_final_settlement_price(
        "PRICE.FUTURE.CRUDE.Z27",
        amount=Decimal("75.20"),
        currency="USD",
        quotation_unit="bbl",
        observation_date=date(2027, 1, 4),
        settlement_classification=SettlementClassification.FINAL,
        published_at=_utc(2027, 1, 4, 20, 0),
    )
    theoretical = create_settlement_price(
        "PRICE.FUTURE.CRUDE.Z27",
        amount=Decimal("75.18"),
        currency="USD",
        quotation_unit="bbl",
        observation_date=date(2027, 1, 4),
        settlement_classification=SettlementClassification.THEORETICAL,
        published_at=_utc(2027, 1, 4, 19, 0),
    )
    assert is_preliminary_settlement(prelim)
    assert is_final_settlement(final_s)
    assert is_theoretical_settlement(theoretical)
    assert theoretical.fixing_eligibility is ContractualFixingEligibility.INDICATIVE_ONLY
    with pytest.raises(ValueError, match="cannot substitute for an official contractual fixing"):
        ensure_official_fixing(theoretical)

    # Exercise all remaining price constructors across Section 7.2
    dp = DeliveryPeriod(DateRange(date(2027, 12, 1), date(2028, 1, 1)), timezone="UTC")
    spot = create_spot_price("PRICE.SPOT.GAS", amount=Decimal("32.50"), currency="EUR", quotation_unit="MWh", observation_date=date(2027, 1, 4))
    fwd = create_forward_price("PRICE.FWD.GAS", amount=Decimal("34.10"), currency="EUR", quotation_unit="MWh", delivery_period=dp, observation_date=date(2027, 1, 4))
    fut = create_futures_price("PRICE.FUT.CL", amount=Decimal("75.20"), currency="USD", quotation_unit="bbl", observation_date=date(2027, 1, 4))
    opt = create_option_premium_price("PRICE.OPT.CL", amount=Decimal("3.45"), currency="USD", quotation_unit="bbl", observation_date=date(2027, 1, 4))
    op = create_opening_price("PRICE.OPEN.CL", amount=Decimal("74.90"), currency="USD", quotation_unit="bbl", observation_date=date(2027, 1, 4))
    cl = create_closing_price("PRICE.CLOSE.CL", amount=Decimal("75.25"), currency="USD", quotation_unit="bbl", observation_date=date(2027, 1, 4))
    lt = create_last_traded_price("PRICE.LAST.CL", amount=Decimal("75.22"), currency="USD", quotation_unit="bbl", volume=Decimal("10"), observation_date=date(2027, 1, 4))
    ass = create_assessed_price("BM.DATED_BRENT", amount=Decimal("76.00"), currency="USD", quotation_unit="bbl", methodology_reference="METH.DATED_BRENT.V2", observation_date=date(2027, 1, 4))
    phys = create_physical_price("PRICE.PHYS.CARGO", amount=Decimal("77.50"), currency="USD", quotation_unit="bbl", observation_date=date(2027, 1, 4))
    prov = create_provisional_price("PRICE.PROV.CONC", amount=Decimal("8200"), currency="USD", quotation_unit="t", observation_date=date(2027, 1, 4))
    clr = create_clearing_price("PRICE.CLR.TTF", amount=Decimal("33.00"), currency="EUR", quotation_unit="MWh", observation_date=date(2027, 1, 4))
    cap = create_capacity_price("PRICE.CAP.PIPE", amount=Decimal("2.15"), currency="EUR", quotation_unit="MW", observation_date=date(2027, 1, 4))
    bo = create_bid_offer("PRICE.BO.BRENT", bid=Decimal("75.10"), ask=Decimal("75.30"), currency="USD", quotation_unit="bbl", observation_date=date(2027, 1, 4))
    mid = derive_midpoint_price(bo)
    rng = create_price_range("PRICE.RNG.BRENT", low=Decimal("74.50"), high=Decimal("76.10"), open_price=Decimal("74.90"), close_price=Decimal("75.25"), currency="USD", quotation_unit="bbl", observation_date=date(2027, 1, 4))
    diff = create_differential_price("DIFF.CRUDE.GRADE_A", reference_observable_id="BM.DATED_BRENT", amount=Decimal("-1.25"), currency="USD", quotation_unit="bbl", observation_date=date(2027, 1, 4))
    delivered = apply_differential(ass, diff)

    assert spot.price_type is PriceType.SPOT
    assert fwd.delivery_period == dp
    assert fut.price_type is PriceType.FUTURES
    assert opt.price_type is PriceType.OPTION_PREMIUM
    assert op.price_type is PriceType.OPENING and cl.price_type is PriceType.CLOSING
    assert lt.metadata["transaction_volume"] == "10"
    assert ass.methodology_reference == "METH.DATED_BRENT.V2"
    assert phys.price_type is PriceType.PHYSICAL
    assert prov.fixing_eligibility is ContractualFixingEligibility.PROVISIONAL_ONLY
    assert clr.price_type is PriceType.CLEARING
    assert cap.price_type is PriceType.CAPACITY
    assert mid.amount == Decimal("75.20") and bo.spread == Decimal("0.20")
    assert rng.width == Decimal("1.60") and rng.midpoint == Decimal("75.30")
    assert delivered.amount == Decimal("74.75")


def test_section_7_4_negative_prices_minor_units_corrections_and_no_model_substitution() -> None:
    # 1. Negative and zero commodity prices (WTI negative futures & negative power auction/imbalance/balancing)
    neg_wti = create_futures_price(
        "PRICE.FUTURE.WTI.2020K",
        amount=Decimal("-37.63"),
        currency="USD",
        quotation_unit="bbl",
        observation_date=date(2020, 4, 20),
    )
    neg_pwr = create_auction_clearing_price(
        "PRICE.AUCTION.EPEX.DE",
        amount=Decimal("-15.50"),
        currency="EUR",
        quotation_unit="MWh",
        observation_date=date(2027, 5, 1),
    )
    zero_imb = create_imbalance_price(
        "PRICE.IMBALANCE.UK",
        amount=Decimal("0.00"),
        currency="GBP",
        quotation_unit="MWh",
        imbalance_direction="short",
        observation_date=date(2027, 5, 1),
    )
    neg_bal = create_balancing_price(
        "PRICE.BALANCING.DE",
        amount=Decimal("-42.00"),
        currency="EUR",
        quotation_unit="MWh",
        regulation_direction="downward",
        observation_date=date(2027, 5, 1),
    )
    assert is_negative_price(neg_wti) and is_negative_price(neg_pwr) and is_negative_price(neg_bal)
    assert is_zero_price(zero_imb)
    assert validate_price_observation(neg_pwr, bounds=DEFAULT_POWER_BOUNDS).is_valid

    # Option premium rejects negative by default
    with pytest.raises(ValueError):
        create_option_premium_price(
            "PRICE.OPT.BAD",
            amount=Decimal("-1.00"),
            currency="USD",
            quotation_unit="bbl",
            observation_date=date(2027, 5, 1),
        )

    # 2. Minor-unit quotations (GBp/therm -> GBP/therm) & Core Units conversion (USD/kWh -> USD/MWh)
    gbp_scale = PriceScale(
        scale_label="GBp/therm",
        quote_currency="GBp",
        major_currency="GBP",
        minor_unit_factor=Decimal("0.01"),
    )
    nbp_pence = create_spot_price(
        "PRICE.SPOT.NBP",
        amount=Decimal("82.50"),
        currency="GBp",
        quotation_unit="therm",
        price_scale=gbp_scale,
        observation_date=date(2027, 1, 15),
    )
    assert nbp_pence.is_minor_unit_quoted is True
    assert nbp_pence.to_major_currency_amount() == (Decimal("0.8250"), "GBP")
    nbp_major = normalise_to_major_currency(nbp_pence)
    assert nbp_major.currency == "GBP"
    assert nbp_major.amount == Decimal("0.8250")

    pwr_kwh = create_spot_price(
        "PRICE.SPOT.PWR",
        amount=Decimal("0.085"),
        currency="EUR",
        quotation_unit="kWh",
        observation_date=date(2027, 1, 15),
    )
    pwr_mwh = convert_price_quotation_unit(pwr_kwh, "MWh")
    assert pwr_mwh.quotation_unit == "MWh"
    assert pwr_mwh.amount == Decimal("85.000")

    # 3. Indicative / model-derived price MUST NOT silently substitute for official fixing
    indic = create_indicative_price(
        "PRICE.INDIC.BRENT",
        amount=Decimal("75.00"),
        currency="USD",
        quotation_unit="bbl",
        observation_date=date(2027, 1, 4),
    )
    model_px = create_model_derived_price(
        "PRICE.MODEL.BRENT",
        amount=Decimal("75.10"),
        currency="USD",
        quotation_unit="bbl",
        model_reference="BLACK76_CURVE_V1",
        observation_date=date(2027, 1, 4),
    )
    assert indic.is_indicative and not indic.is_official_fixing_eligible()
    assert model_px.is_model_derived and not model_px.is_official_fixing_eligible()
    val_model = validate_price_observation(model_px, require_official_fixing=True)
    assert not val_model.is_valid
    assert any(i.code == "NON_OFFICIAL_PRICE_FOR_FIXING" for i in val_model.issues)

    # 4. External correction preserves original record & bridges cleanly into point-in-time history!
    orig = create_assessed_price(
        "BM.EXAMPLE.CRUDE",
        amount=Decimal("75.20"),
        currency="USD",
        quotation_unit="bbl",
        methodology_reference="METH.V1",
        observation_date=date(2027, 1, 4),
        published_at=_utc(2027, 1, 5, 10, 0),
        available_at=_utc(2027, 1, 5, 10, 0),
        revision_id="REV1",
    )
    corr = orig.correct(
        Decimal("75.35"),
        revised_at=_utc(2027, 1, 6, 11, 0),
        published_at=_utc(2027, 1, 6, 11, 0),
        revision_id="REV2",
    )
    assert orig.amount == Decimal("75.20")
    assert corr.supersedes_id == orig.observation_id
    pit_pool = (orig.to_observation(), corr.to_observation())
    assert get_observation_as_of(pit_pool, as_of=date(2027, 1, 5)).value.value == Decimal("75.20")
    assert get_observation_as_of(pit_pool, as_of=date(2027, 1, 6)).value.value == Decimal("75.35")

    # 5. Series validation catches mixed currencies
    series_bad = validate_price_series((neg_wti, neg_pwr))
    assert not series_bad.is_valid
    assert any(i.code == "INCONSISTENT_SERIES_CURRENCIES" for i in series_bad.issues)

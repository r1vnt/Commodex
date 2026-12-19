"""Tests for Section 13 foreign exchange observables (`commodex.instruments.observables.fx`)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import importlib

import pytest

from commodex.instruments.observables.fx import (
    ContractualFXRate,
    CurrencyPair,
    FXBidAskQuote,
    FXFixing,
    FXObservationRegistry,
    FXOriginKind,
    FXQuotationDirection,
    FXRateSet,
    FXRateType,
    compute_fx_midpoint,
    convert_at_fx_side,
    create_contractual_fx_rate,
    create_forward_fx,
    create_forward_points,
    create_fx_bid_ask,
    create_fx_fixing,
    create_spot_fx,
    derive_cross_rate,
    derive_forward_from_spot_and_points,
    derive_forward_points,
    ensure_historical_fx_fixing,
    ensure_live_fx_observation,
    from_core_fx_fixing,
    invert_fx_bid_ask,
    invert_fx_observation,
    is_crossed_fx_quote,
    parse_currency_pair,
    resolve_historical_fx_fixing,
    to_core_fx_fixing,
    to_core_fx_rate_set,
    triangulate_fx_rate,
    validate_fx_bid_ask,
    validate_fx_observation,
    validate_triangulation_compatibility,
)

FX_MODULES = (
    "__init__",
    "base",
    "types",
    "currency_pair",
    "spot",
    "forward",
    "fixing",
    "bid_ask",
    "midpoint",
    "inverse",
    "cross",
    "triangulation",
    "forward_points",
    "historical",
    "contractual_fx",
    "validation",
)


def test_all_sixteen_fx_modules_importable() -> None:
    for mod in FX_MODULES:
        target = (
            "commodex.instruments.observables.fx"
            if mod == "__init__"
            else f"commodex.instruments.observables.fx.{mod}"
        )
        assert importlib.import_module(target) is not None


def test_currency_pair_parsing_positive_rates_and_core_units_fx_bridge() -> None:
    t = datetime(2027, 6, 1, 15, 0, tzinfo=timezone.utc)
    vd = date(2027, 6, 3)

    p1 = parse_currency_pair("EUR/USD")
    p2 = parse_currency_pair("EURUSD")
    assert p1 == p2 == CurrencyPair("EUR", "USD")
    assert p1.symbol == "EUR/USD"
    assert p1.inverted() == CurrencyPair("USD", "EUR")

    # Rejects same-currency pair and non-positive rates
    with pytest.raises(ValueError, match="distinct currencies"):
        CurrencyPair("USD", "USD")
    with pytest.raises(ValueError, match="strictly positive"):
        create_spot_fx("EUR/USD", rate=Decimal("0"), reference_timestamp=t, provider="PROV")
    with pytest.raises(ValueError, match="strictly positive"):
        create_spot_fx("EUR/USD", rate=Decimal("-1.10"), reference_timestamp=t, provider="PROV")

    spot = create_spot_fx(
        "EUR/USD",
        rate=Decimal("1.1000"),
        reference_timestamp=t,
        value_date=vd,
        provider="MARKET_FEED",
        fixing_methodology="SPOT_COMPOSITE",
        revision=1,
    )
    assert spot.base_currency == "EUR"
    assert spot.quote_currency == "USD"
    assert spot.quotation_direction is FXQuotationDirection.QUOTE_PER_BASE
    assert spot.rate_type is FXRateType.SPOT
    assert spot.reference_timestamp == t
    assert spot.value_date == vd
    assert spot.tenor == "SPOT"
    assert spot.provider == "MARKET_FEED"
    assert spot.fixing_methodology == "SPOT_COMPOSITE"
    assert spot.revision == 1
    assert spot.convert_base_to_quote(Decimal("100")) == Decimal("110.0000")
    assert spot.convert_quote_to_base(Decimal("110")) == Decimal("100")

    # Core Units FXFixing and FXRateSet interoperability
    fix_eurusd = create_fx_fixing(
        "EUR/USD",
        rate=Decimal("1.1000"),
        reference_timestamp=t,
        value_date=vd,
        provider="OFFICIAL_FIX_PROVIDER",
        fixing_methodology="DAILY_1600_LONDON",
    )
    core_fix = to_core_fx_fixing(fix_eurusd)
    assert isinstance(core_fix, FXFixing)
    round_trip = from_core_fx_fixing(core_fix, value_date=vd)
    assert round_trip.pair == CurrencyPair("EUR", "USD")
    assert round_trip.rate == Decimal("1.1000")

    rate_set = to_core_fx_rate_set((fix_eurusd,), as_of=t + timedelta(minutes=5))
    assert isinstance(rate_set, FXRateSet)
    assert rate_set["EUR/USD"] == Decimal("1.1000")


def test_bid_ask_midpoint_and_correct_inversion() -> None:
    t = datetime(2027, 6, 1, 15, 0, tzinfo=timezone.utc)
    quote = create_fx_bid_ask(
        "EUR/USD",
        bid=Decimal("1.25"),
        ask=Decimal("1.60"),
        reference_timestamp=t,
        provider="DEALER_A",
    )
    assert isinstance(quote, FXBidAskQuote)
    assert is_crossed_fx_quote(quote) is False
    assert convert_at_fx_side(quote, base_amount=Decimal("100"), side="bid") == Decimal("125.00")
    assert convert_at_fx_side(quote, base_amount=Decimal("100"), side="ask") == Decimal("160.00")

    mid = compute_fx_midpoint(quote)
    assert mid.rate == Decimal("1.425")
    assert mid.rate_type is FXRateType.MIDPOINT
    assert mid.origin_kind is FXOriginKind.DERIVED_MIDPOINT

    # Single-rate inversion
    inv_mid = invert_fx_observation(mid)
    assert inv_mid.pair == CurrencyPair("USD", "EUR")
    assert inv_mid.rate == Decimal("1") / Decimal("1.425")
    assert inv_mid.origin_kind is FXOriginKind.DERIVED_INVERSE

    # Correct directional bid/ask inversion: inv_bid = 1/ask = 0.625, inv_ask = 1/bid = 0.8
    inv_q = invert_fx_bid_ask(quote)
    assert inv_q.pair == CurrencyPair("USD", "EUR")
    assert inv_q.bid == Decimal("0.625")
    assert inv_q.ask == Decimal("0.8")
    assert inv_q.is_crossed is False

    # Crossed FX quote is never silently repaired
    crossed = create_fx_bid_ask(
        "EUR/USD", bid=Decimal("1.12"), ask=Decimal("1.10"), reference_timestamp=t, provider="DEALER_A"
    )
    assert validate_fx_bid_ask(crossed).is_valid is False
    with pytest.raises(ValueError, match="crossed"):
        compute_fx_midpoint(crossed)


def test_forward_points_cross_rate_and_triangulation_with_timing_checks() -> None:
    t0 = datetime(2027, 6, 1, 15, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2027, 6, 1, 15, 0, 10, tzinfo=timezone.utc)
    t_late = datetime(2027, 6, 1, 15, 30, 0, tzinfo=timezone.utc)
    vd = date(2027, 9, 1)

    spot_eurusd = create_spot_fx("EUR/USD", rate=Decimal("1.1000"), reference_timestamp=t0, value_date=date(2027, 6, 3), provider="FEED")
    pts = create_forward_points("EUR/USD", points=Decimal("-45"), point_scale=Decimal("0.0001"), tenor="3M", reference_timestamp=t0, value_date=vd, provider="FEED")
    fwd = derive_forward_from_spot_and_points(spot_eurusd, pts)
    assert fwd.rate == Decimal("1.0955")
    assert fwd.origin_kind is FXOriginKind.DERIVED_FORWARD
    assert derive_forward_points(spot_eurusd, fwd).points == Decimal("-45")

    obs_fwd = create_forward_fx("EUR/USD", rate=Decimal("1.0955"), reference_timestamp=t0, value_date=vd, tenor="3M", provider="FEED")
    assert obs_fwd.rate_type is FXRateType.FORWARD

    # Cross rate & triangulation: EUR/USD (1.10) + USD/JPY (150) -> EUR/JPY (165)
    usdjpy = create_spot_fx("USD/JPY", rate=Decimal("150"), reference_timestamp=t1, value_date=date(2027, 6, 3), provider="FEED")
    gbpusd = create_spot_fx("GBP/USD", rate=Decimal("1.25"), reference_timestamp=t1, value_date=date(2027, 6, 3), provider="FEED")

    eurjpy = derive_cross_rate(
        spot_eurusd, usdjpy, target_pair="EUR/JPY", max_timing_mismatch=timedelta(seconds=30)
    )
    assert eurjpy.rate == Decimal("165.0000")
    assert eurjpy.provenance is not None and eurjpy.provenance.pivot_currency == "USD"
    assert eurjpy.provenance.timing_mismatch == timedelta(seconds=10)

    # Division-oriented cross: EUR/USD (1.10) & GBP/USD (1.25) -> EUR/GBP = 1.10 / 1.25 = 0.88
    eurgbp = triangulate_fx_rate(
        (spot_eurusd, gbpusd, usdjpy),
        target_pair="EUR/GBP",
        pivot_currency="USD",
        max_timing_mismatch=timedelta(seconds=30),
    )
    assert eurgbp.rate == Decimal("0.88")

    # Timing mismatch exceeding tolerance fails cleanly
    usdjpy_late = create_spot_fx("USD/JPY", rate=Decimal("150"), reference_timestamp=t_late, value_date=date(2027, 6, 3), provider="FEED")
    assert (
        validate_triangulation_compatibility(
            spot_eurusd, usdjpy_late, max_timing_mismatch=timedelta(minutes=5)
        ).is_valid
        is False
    )
    with pytest.raises(ValueError, match="timing mismatch"):
        derive_cross_rate(spot_eurusd, usdjpy_late, target_pair="EUR/JPY", max_timing_mismatch=timedelta(minutes=5))

    # Unrelated currencies never assume rate of 1
    with pytest.raises(ValueError, match="refusing to assume a rate of 1"):
        triangulate_fx_rate((spot_eurusd,), target_pair="CHF/AUD")


def test_historical_fixing_and_contractual_fx_separation() -> None:
    t_hist = datetime(2027, 5, 15, 16, 0, tzinfo=timezone.utc)
    t_live = datetime(2027, 6, 1, 10, 0, tzinfo=timezone.utc)

    live_spot = create_spot_fx("EUR/USD", rate=Decimal("1.11"), reference_timestamp=t_live, provider="LIVE")
    hist_fix = create_fx_fixing(
        "EUR/USD",
        rate=Decimal("1.09"),
        reference_timestamp=t_hist,
        provider="OFFICIAL",
        fixing_methodology="DAILY_1600",
    )

    # Must NEVER substitute live spot FX for a required historical fixing!
    with pytest.raises(ValueError, match="refusing to substitute current or live spot FX"):
        resolve_historical_fx_fixing((live_spot,), pair="EUR/USD", required_date=date(2027, 5, 15))
    with pytest.raises(ValueError, match="cross-date"):
        ensure_historical_fx_fixing(hist_fix, required_date=date(2027, 5, 16))

    found = resolve_historical_fx_fixing(
        (live_spot, hist_fix), pair="USD/EUR", required_date=date(2027, 5, 15), fixing_methodology="DAILY_1600"
    )
    assert found.pair == CurrencyPair("USD", "EUR")
    assert found.rate == Decimal("1") / Decimal("1.09")

    # Fixed contractual FX rate is strictly separated from live FX observations
    contract_fx = create_contractual_fx_rate(
        "CONTRACT-2027-001",
        pair="EUR/USD",
        fixed_rate=Decimal("1.0850"),
        agreed_date=date(2027, 1, 10),
    )
    assert isinstance(contract_fx, ContractualFXRate)
    assert contract_fx.is_live_market_observation is False
    assert contract_fx.convert_base_to_quote(Decimal("1000")) == Decimal("1085.0000")

    with pytest.raises(TypeError, match="fixed contractual term"):
        ensure_live_fx_observation(contract_fx)
    assert validate_fx_observation(contract_fx, require_live_market=True).is_valid is False

    reg = FXObservationRegistry()
    with pytest.raises(TypeError):
        reg.add(contract_fx)  # type: ignore[arg-type]
    reg.add(hist_fix)
    reg.add(live_spot)
    assert reg.get_as_of("EUR/USD", as_of=t_hist) == hist_fix
    assert reg.get_as_of("EUR/USD", as_of=t_live) == live_spot

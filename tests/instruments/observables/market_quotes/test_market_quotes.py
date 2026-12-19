"""Tests for Section 8 market quotes observables (`commodex.instruments.observables.market_quotes`)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import importlib

import pytest

from commodex.instruments.observables.market_quotes import (
    BidAskSpread,
    LastTradeQuote,
    LiquiditySnapshot,
    MarketQuoteRecord,
    OHLCQuote,
    OpenInterestObservation,
    QuoteCondition,
    QuoteSize,
    QuoteTimestamps,
    QuoteValidationPolicy,
    VolumeObservation,
    compute_bid_ask_spread,
    compute_midpoint,
    create_bid_ask_quote,
    create_indicative_quote,
    create_last_trade_quote,
    create_ohlc_quote,
    create_open_interest_observation,
    create_volume_observation,
    ensure_executable_quote,
    is_complete_pair,
    is_crossed_market,
    is_crossed_or_locked_condition,
    is_executable_condition,
    is_indicative_condition,
    is_indicative_quote,
    is_locked_market,
    is_ohlc_consistent,
    is_stale_quote,
    ohlc_range,
    quote_age,
    summarize_liquidity,
    validate_market_quote,
    validate_ohlc_quote,
)
from commodex.instruments.observables.types import ObservationWindow

MARKET_QUOTE_MODULES = (
    "__init__",
    "types",
    "bid_ask",
    "last_trade",
    "ohlc",
    "volume",
    "open_interest",
    "quote_size",
    "quote_status",
    "indicative",
    "liquidity",
    "spread",
    "timestamps",
    "validation",
)


def test_all_market_quotes_modules_importable() -> None:
    for mod in MARKET_QUOTE_MODULES:
        target = (
            "commodex.instruments.observables.market_quotes"
            if mod == "__init__"
            else f"commodex.instruments.observables.market_quotes.{mod}"
        )
        assert importlib.import_module(target) is not None


def test_bid_ask_midpoint_and_spread_exact_decimal_and_negative_prices() -> None:
    ts = QuoteTimestamps(
        quote_time=datetime(2027, 6, 1, 14, 30, tzinfo=timezone.utc),
        exchange_time=datetime(2027, 6, 1, 14, 30, 0, 50000, tzinfo=timezone.utc),
        observation_date=date(2027, 6, 1),
    )
    quote = create_bid_ask_quote(
        "QUOTE.FUTURE.CRUDE.2027Z",
        currency="USD",
        quotation_unit="bbl",
        bid=Decimal("78.25"),
        ask=Decimal("78.35"),
        bid_size=QuoteSize(amount=Decimal("25"), unit="lot"),
        ask_size=QuoteSize(amount=Decimal("15"), unit="lot"),
        last_trade_price=Decimal("78.30"),
        last_trade_size=QuoteSize(amount=Decimal("5"), unit="lot"),
        timestamps=ts,
        condition=QuoteCondition.EXECUTABLE,
        venue_id="EXCH_A",
    )

    assert isinstance(quote, MarketQuoteRecord)
    assert is_complete_pair(quote) is True
    assert is_crossed_market(quote) is False
    assert is_locked_market(quote) is False
    assert compute_midpoint(quote) == Decimal("78.30")

    spread = compute_bid_ask_spread(quote)
    assert isinstance(spread, BidAskSpread)
    assert spread.spread == Decimal("0.10")
    assert spread.midpoint == Decimal("78.30")
    assert spread.relative_spread == Decimal("0.10") / Decimal("78.30")
    assert spread.is_crossed is False
    assert spread.is_locked is False

    # Negative commodity prices (e.g. negative power or crude futures)
    neg_quote = create_bid_ask_quote(
        "QUOTE.POWER.ZONE_A.H03",
        currency="EUR",
        quotation_unit="MWh",
        bid=Decimal("-12.00"),
        ask=Decimal("-10.00"),
    )
    neg_spread = compute_bid_ask_spread(neg_quote)
    assert neg_spread.midpoint == Decimal("-11.00")
    assert neg_spread.spread == Decimal("2.00")
    assert neg_spread.relative_spread == Decimal("2.00") / Decimal("11.00")

    # Zero midpoint avoids division by zero
    zero_mid = create_bid_ask_quote(
        "QUOTE.POWER.ZERO_MID",
        currency="EUR",
        quotation_unit="MWh",
        bid=Decimal("-1.00"),
        ask=Decimal("1.00"),
    )
    zm_spread = compute_bid_ask_spread(zero_mid)
    assert zm_spread.midpoint == Decimal("0")
    assert zm_spread.spread == Decimal("2.00")
    assert zm_spread.relative_spread is None

    # Locked market
    locked = create_bid_ask_quote(
        "QUOTE.LOCKED",
        currency="USD",
        quotation_unit="bbl",
        bid=Decimal("75.00"),
        ask=Decimal("75.00"),
    )
    assert is_locked_market(locked) is True
    assert compute_bid_ask_spread(locked).spread == Decimal("0.00")
    assert compute_bid_ask_spread(locked).is_locked is True

    # Rejects floats, bools, and naive timestamps
    with pytest.raises(TypeError):
        create_bid_ask_quote("QUOTE.BAD", currency="USD", quotation_unit="bbl", bid=78.25)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        QuoteSize(amount=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        QuoteTimestamps(quote_time=datetime(2027, 6, 1, 14, 30))


def test_crossed_stale_and_incomplete_quotes_flagged_by_policy_never_silently_repaired() -> None:
    t0 = datetime(2027, 6, 1, 10, 0, tzinfo=timezone.utc)

    # 1. Crossed market preserved verbatim (bid=80.50 > ask=80.25)
    crossed = create_bid_ask_quote(
        "QUOTE.CROSSED",
        currency="USD",
        quotation_unit="bbl",
        bid=Decimal("80.50"),
        ask=Decimal("80.25"),
        timestamps=QuoteTimestamps(quote_time=t0),
    )
    assert crossed.bid == Decimal("80.50")
    assert crossed.ask == Decimal("80.25")
    assert is_crossed_market(crossed) is True

    with pytest.raises(ValueError, match="crossed"):
        compute_midpoint(crossed)
    with pytest.raises(ValueError, match="crossed"):
        compute_bid_ask_spread(crossed)

    # Explicit opt-in returns signed negative spread without swapping bid and ask
    crossed_spread = compute_bid_ask_spread(crossed, allow_crossed=True)
    assert crossed_spread.bid == Decimal("80.50")
    assert crossed_spread.ask == Decimal("80.25")
    assert crossed_spread.spread == Decimal("-0.25")
    assert crossed_spread.is_crossed is True

    strict_res = validate_market_quote(crossed, crossed_policy=QuoteValidationPolicy.STRICT)
    assert strict_res.is_valid is False
    assert "CROSSED_MARKET" in strict_res.error_codes

    flag_res = validate_market_quote(crossed, crossed_policy=QuoteValidationPolicy.FLAG)
    assert flag_res.is_valid is True
    assert flag_res.has_warnings is True
    assert "CROSSED_MARKET" in flag_res.warning_codes

    perm_res = validate_market_quote(crossed, crossed_policy=QuoteValidationPolicy.PERMISSIVE)
    assert perm_res.is_valid is True
    assert perm_res.issues == ()

    # 2. Incomplete one-sided quote pair
    one_sided = create_bid_ask_quote(
        "QUOTE.ONE_SIDED",
        currency="USD",
        quotation_unit="bbl",
        bid=Decimal("79.00"),
        ask=None,
        timestamps=QuoteTimestamps(quote_time=t0),
    )
    assert is_complete_pair(one_sided) is False
    with pytest.raises(ValueError, match="incomplete"):
        compute_midpoint(one_sided)

    res_flag = validate_market_quote(one_sided, incomplete_policy=QuoteValidationPolicy.FLAG)
    assert res_flag.is_valid is True
    assert "INCOMPLETE_QUOTE_PAIR" in res_flag.warning_codes

    res_strict = validate_market_quote(one_sided, incomplete_policy=QuoteValidationPolicy.STRICT)
    assert res_strict.is_valid is False
    assert "INCOMPLETE_QUOTE_PAIR" in res_strict.error_codes

    # 3. Stale quote and missing timestamp checked strictly against explicit as_of
    as_of_stale = t0 + timedelta(minutes=10)
    assert quote_age(one_sided.timestamps, as_of=as_of_stale) == timedelta(minutes=10)
    assert is_stale_quote(one_sided.timestamps, as_of=as_of_stale, max_age=timedelta(minutes=5)) is True
    assert is_stale_quote(one_sided.timestamps, as_of=t0 + timedelta(minutes=2), max_age=timedelta(minutes=5)) is False

    stale_res = validate_market_quote(
        create_bid_ask_quote(
            "QUOTE.STALE",
            currency="USD",
            quotation_unit="bbl",
            bid=Decimal("79.00"),
            ask=Decimal("79.10"),
            timestamps=QuoteTimestamps(quote_time=t0),
        ),
        as_of=as_of_stale,
        max_age=timedelta(minutes=5),
        stale_policy=QuoteValidationPolicy.STRICT,
    )
    assert stale_res.is_valid is False
    assert "STALE_QUOTE" in stale_res.error_codes

    no_ts = create_bid_ask_quote(
        "QUOTE.NO_TS",
        currency="USD",
        quotation_unit="bbl",
        bid=Decimal("79.00"),
        ask=Decimal("79.10"),
    )
    assert is_stale_quote(no_ts.timestamps, as_of=as_of_stale, max_age=timedelta(minutes=5)) is None
    missing_ts_res = validate_market_quote(
        no_ts,
        as_of=as_of_stale,
        max_age=timedelta(minutes=5),
        stale_policy=QuoteValidationPolicy.FLAG,
    )
    assert "MISSING_QUOTE_TIMESTAMP" in missing_ts_res.warning_codes

    with pytest.raises(ValueError, match="as_of"):
        validate_market_quote(no_ts, max_age=timedelta(minutes=5))


def test_indicative_quotes_and_executability_guards() -> None:
    assert is_executable_condition(QuoteCondition.FIRM) is True
    assert is_indicative_condition(QuoteCondition.DELAYED) is True
    assert is_crossed_or_locked_condition(QuoteCondition.CROSSED) is True

    ind = create_indicative_quote(
        "QUOTE.OTC.NG.IND",
        currency="USD",
        quotation_unit="MMBtu",
        bid=Decimal("3.10"),
        ask=Decimal("3.20"),
        condition=QuoteCondition.INDICATIVE,
    )
    assert is_indicative_quote(ind) is True
    with pytest.raises(ValueError, match="non-executable"):
        ensure_executable_quote(ind)

    res = validate_market_quote(ind, require_executable=True)
    assert res.is_valid is False
    assert "NON_EXECUTABLE_QUOTE" in res.error_codes

    with pytest.raises(ValueError):
        create_indicative_quote(
            "QUOTE.BAD",
            currency="USD",
            quotation_unit="MMBtu",
            condition=QuoteCondition.EXECUTABLE,
        )


def test_last_trade_ohlc_volume_open_interest_and_liquidity_summary() -> None:
    t0 = datetime(2027, 6, 1, 15, 0, tzinfo=timezone.utc)
    t1 = datetime(2027, 6, 1, 16, 0, tzinfo=timezone.utc)
    win = ObservationWindow(start=t0, end=t1)

    lt = create_last_trade_quote(
        "QUOTE.COPPER.LAST",
        price=Decimal("9420.50"),
        currency="USD",
        quotation_unit="t",
        size=QuoteSize(amount=Decimal("10"), unit="lot"),
        timestamps=QuoteTimestamps(quote_time=t1, observation_date=date(2027, 6, 1)),
        trade_id="TRD-1001",
    )
    assert isinstance(lt, LastTradeQuote)
    assert lt.price == Decimal("9420.50")

    ohlc = create_ohlc_quote(
        "QUOTE.COPPER.OHLC",
        open=Decimal("9400"),
        high=Decimal("9460"),
        low=Decimal("9380"),
        close=Decimal("9420.50"),
        currency="USD",
        quotation_unit="t",
        volume=Decimal("1250"),
        open_interest=Decimal("42000"),
        observation_date=date(2027, 6, 1),
        observation_window=win,
    )
    assert isinstance(ohlc, OHLCQuote)
    assert is_ohlc_consistent(ohlc) is True
    assert ohlc_range(ohlc) == Decimal("80")
    assert validate_ohlc_quote(ohlc).is_valid is True

    # Inconsistent OHLC is preserved without clamping and flagged by validation
    bad_ohlc = create_ohlc_quote(
        "QUOTE.COPPER.BAD_OHLC",
        open=Decimal("9500"),
        high=Decimal("9400"),
        low=Decimal("9450"),
        close=Decimal("9300"),
        currency="USD",
        quotation_unit="t",
    )
    assert bad_ohlc.low == Decimal("9450")
    assert bad_ohlc.high == Decimal("9400")
    assert is_ohlc_consistent(bad_ohlc) is False
    bad_res = validate_ohlc_quote(bad_ohlc, inconsistent_policy=QuoteValidationPolicy.STRICT)
    assert bad_res.is_valid is False
    assert set(bad_res.error_codes) == {
        "OHLC_LOW_EXCEEDS_HIGH",
        "OHLC_OPEN_OUT_OF_RANGE",
        "OHLC_CLOSE_OUT_OF_RANGE",
    }

    vol = create_volume_observation(
        "QUOTE.COPPER.VOL",
        quantity=Decimal("1250"),
        unit="lot",
        observation_date=date(2027, 6, 1),
        observation_window=win,
        trade_count=310,
    )
    oi = create_open_interest_observation(
        "QUOTE.COPPER.OI",
        contracts=Decimal("42000"),
        observation_date=date(2027, 6, 1),
        change=Decimal("-350"),
    )
    assert isinstance(vol, VolumeObservation)
    assert isinstance(oi, OpenInterestObservation)

    quote = create_bid_ask_quote(
        "QUOTE.COPPER.TOP",
        currency="USD",
        quotation_unit="t",
        bid=Decimal("9420.00"),
        ask=Decimal("9421.00"),
        bid_size=QuoteSize(amount=Decimal("30"), unit="lot"),
        ask_size=QuoteSize(amount=Decimal("10"), unit="lot"),
    )
    liq = summarize_liquidity(quote, volume=vol, open_interest=oi)
    assert isinstance(liq, LiquiditySnapshot)
    assert liq.is_two_sided is True
    assert liq.top_of_book_size == Decimal("40")
    assert liq.size_imbalance == Decimal("0.5")
    assert liq.spread is not None and liq.spread.spread == Decimal("1.00")
    assert liq.volume is vol
    assert liq.open_interest is oi

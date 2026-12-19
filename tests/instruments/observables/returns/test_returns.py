"""Tests for Section 15 return observables (`commodex.instruments.observables.returns`)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import importlib

import pytest

from commodex.instruments.observables.returns import (
    AnnualisationBasis,
    ExcessReturnMethodology,
    MissingPeriodPolicy,
    NegativePriceReturnPolicy,
    PricePoint,
    ReturnType,
    annualise_log_return,
    annualise_price_difference,
    annualise_simple_return,
    compute_cumulative_return,
    compute_cumulative_series,
    compute_excess_return,
    compute_futures_roll_excess_return,
    compute_log_return,
    compute_log_return_series,
    compute_normalised_return,
    compute_percentage_change,
    compute_price_difference,
    compute_price_difference_series,
    compute_rolling_returns,
    compute_scheduled_returns,
    compute_simple_return,
    compute_simple_return_series,
    compute_total_return,
    decimal_to_percentage_return,
    detect_missing_dates,
    percentage_to_decimal_return,
    validate_return_observation,
    validate_return_series,
)

RETURN_MODULES = (
    "__init__",
    "types",
    "simple",
    "logarithmic",
    "price_difference",
    "excess_return",
    "total_return",
    "cumulative",
    "rolling",
    "annualisation",
    "percentage_change",
    "normalised",
    "missing_periods",
    "validation",
)


def test_all_fourteen_return_modules_importable() -> None:
    for mod in RETURN_MODULES:
        target = (
            "commodex.instruments.observables.returns"
            if mod == "__init__"
            else f"commodex.instruments.observables.returns.{mod}"
        )
        assert importlib.import_module(target) is not None


def test_negative_commodity_prices_never_silently_shifted_or_misleading() -> None:
    d0 = date(2027, 4, 20)
    d1 = date(2027, 4, 21)

    # Simple return refuses negative denominator by default
    with pytest.raises(ValueError, match="negative denominator"):
        compute_simple_return("POWER.DE", start_date=d0, end_date=d1, start_price=Decimal("-10"), end_price=Decimal("5"))

    # Log return refuses non-positive prices and NEVER silently adds a constant
    with pytest.raises(ValueError, match="never silently add a constant"):
        compute_log_return("POWER.DE", start_date=d0, end_date=d1, start_price=Decimal("-10"), end_price=Decimal("5"))
    with pytest.raises(ValueError, match="never silently add a constant"):
        compute_log_return("POWER.DE", start_date=d0, end_date=d1, start_price=Decimal("10"), end_price=Decimal("0"))

    # Explicit shift IS supported and audited on the returned observation
    shifted_log = compute_log_return(
        "POWER.DE", start_date=d0, end_date=d1, start_price=Decimal("-10"), end_price=Decimal("10"), explicit_shift=Decimal("50")
    )
    assert shifted_log.explicit_shift == Decimal("50")
    assert shifted_log.value == (Decimal("60") / Decimal("40")).ln()

    shifted_simple = compute_simple_return(
        "POWER.DE",
        start_date=d0,
        end_date=d1,
        start_price=Decimal("-10"),
        end_price=Decimal("10"),
        policy=NegativePriceReturnPolicy.EXPLICIT_SHIFT,
        explicit_shift=Decimal("50"),
    )
    assert shifted_simple.value == Decimal("0.5")
    assert shifted_simple.explicit_shift == Decimal("50")

    # Price difference and explicitly normalised return work cleanly on negative prices
    diff = compute_price_difference(
        "POWER.DE", start_date=d0, end_date=d1, start_price=Decimal("-10"), end_price=Decimal("5"), currency="EUR", unit="MWh"
    )
    assert diff.value == Decimal("15")
    assert validate_return_observation(diff).is_valid is True

    norm = compute_normalised_return(
        "POWER.DE",
        start_date=d0,
        end_date=d1,
        start_price=Decimal("-10"),
        end_price=Decimal("5"),
        scale_reference=Decimal("50"),
        scale_label="reference_base_price",
        currency="EUR",
        unit="MWh",
    )
    assert norm.value == Decimal("0.3")
    assert norm.scale_reference == Decimal("50")


def test_simple_log_pct_excess_total_cumulative_rolling_and_annualisation() -> None:
    d0, d1, d2, d3 = date(2027, 6, 1), date(2027, 6, 2), date(2027, 6, 3), date(2027, 6, 4)
    pts = (
        PricePoint(reference_date=d0, value=Decimal("100"), currency="USD", unit="bbl"),
        PricePoint(reference_date=d1, value=Decimal("110"), currency="USD", unit="bbl"),
        PricePoint(reference_date=d2, value=Decimal("121"), currency="USD", unit="bbl"),
        PricePoint(reference_date=d3, value=Decimal("133.1"), currency="USD", unit="bbl"),
    )

    simple_s = compute_simple_return_series("CRUDE", pts)
    assert [r.value for r in simple_s] == [Decimal("0.1"), Decimal("0.1"), Decimal("0.1")]
    assert validate_return_series(simple_s, require_contiguous_dates=True).is_valid is True

    cum = compute_cumulative_return(simple_s)
    assert cum.value == Decimal("0.331")
    cum_s = compute_cumulative_series(simple_s)
    assert [c.value for c in cum_s] == [Decimal("0.1"), Decimal("0.21"), Decimal("0.331")]

    roll = compute_rolling_returns(simple_s, window_size=2)
    assert len(roll) == 2
    assert roll[0].value == Decimal("0.21") and roll[1].value == Decimal("0.21")

    log_s = compute_log_return_series("CRUDE", pts)
    cum_log = compute_cumulative_return(log_s)
    expected_log = (Decimal("133.1") / Decimal("100")).ln()
    assert cum_log.value is not None and abs(cum_log.value - expected_log) < Decimal("1e-25")

    diff_s = compute_price_difference_series("CRUDE", pts)
    assert compute_cumulative_return(diff_s).value == Decimal("33.1")

    pct = compute_percentage_change("CRUDE", start_date=d0, end_date=d1, start_price=Decimal("100"), end_price=Decimal("110"))
    assert pct.value == Decimal("10")
    assert decimal_to_percentage_return(Decimal("0.1")) == Decimal("10")
    assert percentage_to_decimal_return(Decimal("10")) == Decimal("0.1")

    # Excess and total returns
    ex = compute_excess_return(
        "CRUDE", start_date=d0, end_date=d1, asset_return=Decimal("0.05"), reference_return=Decimal("0.01")
    )
    assert ex.value == Decimal("0.04")
    roll_ex = compute_futures_roll_excess_return(
        "CRUDE.IDX",
        start_date=d0,
        end_date=d1,
        prev_front_price=Decimal("80"),
        curr_front_price=Decimal("82"),
        prev_next_price=Decimal("78"),
        curr_next_price=Decimal("80"),
        front_weight=Decimal("0.5"),
        next_weight=Decimal("0.5"),
    )
    assert roll_ex.value == (Decimal("81") / Decimal("79")) - Decimal("1")

    tot = compute_total_return(
        "CRUDE.TR",
        start_date=d0,
        end_date=d1,
        excess_return=Decimal("0.10"),
        collateral_return=Decimal("0.05"),
    )
    assert tot.value == Decimal("0.1550")

    # Annualisation via Core annualisation_factor
    assert annualise_simple_return(Decimal("0.10"), periods_observed=126, basis=AnnualisationBasis.TRADING_252) == Decimal("0.21")
    assert annualise_log_return(Decimal("0.01"), periods_observed=1, basis=AnnualisationBasis.TRADING_252) == Decimal("2.52")
    assert annualise_price_difference(Decimal("0.5"), periods_observed=1, basis=AnnualisationBasis.MONTHLY) == Decimal("6.0")


def test_missing_periods_handling_never_forward_fills_prices() -> None:
    d0, d1, d2, d3 = date(2027, 6, 1), date(2027, 6, 2), date(2027, 6, 3), date(2027, 6, 4)
    sched = (d0, d1, d2, d3)
    pts = (
        PricePoint(reference_date=d0, value=Decimal("100")),
        PricePoint(reference_date=d2, value=Decimal("110")),
        PricePoint(reference_date=d3, value=Decimal("121")),
    )
    assert detect_missing_dates(sched, pts) == (d1,)

    calc = lambda p0, p1: compute_simple_return(
        "CRUDE", start_date=p0.reference_date, end_date=p1.reference_date, start_price=p0.value, end_price=p1.value
    )

    with pytest.raises(ValueError, match="Missing observations"):
        compute_scheduled_returns("CRUDE", expected_dates=sched, points=pts, return_type=ReturnType.SIMPLE, calculator=calc, policy=MissingPeriodPolicy.RAISE)

    skipped = compute_scheduled_returns("CRUDE", expected_dates=sched, points=pts, return_type=ReturnType.SIMPLE, calculator=calc, policy=MissingPeriodPolicy.SKIP_PERIOD)
    assert len(skipped) == 1 and skipped[0].start_date == d2 and skipped[0].end_date == d3

    spanned = compute_scheduled_returns("CRUDE", expected_dates=sched, points=pts, return_type=ReturnType.SIMPLE, calculator=calc, policy=MissingPeriodPolicy.SPAN_GAP)
    assert len(spanned) == 2 and spanned[0].gap_days == 1 and spanned[0].value == Decimal("0.1")

    emitted = compute_scheduled_returns("CRUDE", expected_dates=sched, points=pts, return_type=ReturnType.SIMPLE, calculator=calc, policy=MissingPeriodPolicy.EMIT_MISSING)
    assert len(emitted) == 3
    assert emitted[0].is_missing is True and emitted[1].is_missing is True and emitted[2].is_missing is False
    assert validate_return_series(emitted, allow_missing=False).is_valid is False
    assert validate_return_series(emitted, allow_missing=True).is_valid is True

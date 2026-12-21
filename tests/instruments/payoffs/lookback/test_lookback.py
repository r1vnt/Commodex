"""Comprehensive unit tests for Section 12 — Lookback Commodity Option Payoffs."""

from __future__ import annotations

import importlib
from datetime import date
from decimal import Decimal

import pytest

from commodex.instruments.observables.enums import ObservationStatus
from commodex.instruments.payoffs.enums import EvaluationStatus, ObservationTreatment
from commodex.instruments.payoffs.lookback import (
    ExternalExtremaAttestation,
    FixedStrikeLookbackCallPayoff,
    FixedStrikeLookbackPutPayoff,
    FloatingStrikeLookbackCallPayoff,
    FloatingStrikeLookbackPutPayoff,
    LookbackObservation,
    LookbackRevisionPolicy,
    MultiWindowLookbackPayoff,
    PartialWindowLookbackPayoff,
    compute_lookback_maximum,
    compute_lookback_minimum,
    decompose_partial_lookback,
    running_maximum,
    running_minimum,
    validate_lookback_payoff,
)

ALL_13_SUBMODULES = (
    "base",
    "fixed_strike_call",
    "fixed_strike_put",
    "floating_strike_call",
    "floating_strike_put",
    "maximum",
    "minimum",
    "partial_window",
    "multi_window",
    "discrete",
    "continuous",
    "historical_extrema",
    "validation",
)


def test_all_14_lookback_modules_importable() -> None:
    root = importlib.import_module("commodex.instruments.payoffs.lookback")
    assert root is not None
    for name in ALL_13_SUBMODULES:
        mod = importlib.import_module(f"commodex.instruments.payoffs.lookback.{name}")
        assert mod is not None


# ---------------------------------------------------------------------------
# All 4 Canonical Lookback Payoffs
# ---------------------------------------------------------------------------


def test_four_canonical_lookback_payoffs_and_running_extrema() -> None:
    path = [Decimal("80"), Decimal("95"), Decimal("72"), Decimal("88")]
    # M_T = 95, m_T = 72, S_T = 88
    assert running_maximum(path) == (Decimal("80"), Decimal("95"), Decimal("95"), Decimal("95"))
    assert running_minimum(path) == (Decimal("80"), Decimal("80"), Decimal("72"), Decimal("72"))
    assert compute_lookback_maximum(path).final_maximum == Decimal("95")
    assert compute_lookback_minimum(path).final_minimum == Decimal("72")

    # 1. Fixed-strike call: Q * max(M_T - K, 0) = 1000 * max(95 - 85, 0) = 10,000
    fsc = FixedStrikeLookbackCallPayoff(
        payoff_id="fsc", path_key="path", strike_price=Decimal("85"), quantity=Decimal("1000"), currency="USD"
    )
    assert fsc.evaluate({"path": path}).value == Decimal("10000")

    # 2. Fixed-strike put: Q * max(K - m_T, 0) = 1000 * max(85 - 72, 0) = 13,000
    fsp = FixedStrikeLookbackPutPayoff(
        payoff_id="fsp", path_key="path", strike_price=Decimal("85"), quantity=Decimal("1000"), currency="USD"
    )
    assert fsp.evaluate({"path": path}).value == Decimal("13000")

    # 3. Floating-strike call: Q * max(S_T - m_T, 0) = 1000 * max(88 - 72, 0) = 16,000
    flc = FloatingStrikeLookbackCallPayoff(
        payoff_id="flc", path_key="path", terminal_price_key="S_T", quantity=Decimal("1000"), currency="USD"
    )
    assert flc.evaluate({"path": path, "S_T": Decimal("88")}).value == Decimal("16000")

    # 4. Floating-strike put: Q * max(M_T - S_T, 0) = 1000 * max(95 - 88, 0) = 7,000
    flp = FloatingStrikeLookbackPutPayoff(
        payoff_id="flp", path_key="path", terminal_price_key="S_T", quantity=Decimal("1000"), currency="USD"
    )
    assert flp.evaluate({"path": path, "S_T": Decimal("88")}).value == Decimal("7000")


# ---------------------------------------------------------------------------
# Partial Observation Windows, Irregular Schedules & Historical Corrections
# ---------------------------------------------------------------------------


def test_partial_lookback_preserves_known_extrema_separately_and_handles_revisions() -> None:
    fsc = FixedStrikeLookbackCallPayoff(
        payoff_id="lb-partial",
        path_key="path",
        strike_price=Decimal("80"),
        quantity=Decimal("100"),
        currency="USD",
        expected_observation_count=5,
    )
    # Only 3 of 5 observations realised so far -> PARTIAL with known_maximum=94 preserved separately!
    ctx_partial = {
        "path": [Decimal("82"), Decimal("94"), Decimal("79")],
        "monitoring_complete": False,
        "future_requirements": ("obs-4", "obs-5"),
    }
    decomp = decompose_partial_lookback(fsc, ctx_partial)
    assert decomp.is_complete is False
    assert decomp.known_maximum == Decimal("94")
    assert decomp.known_minimum == Decimal("79")
    assert decomp.final_maximum is None
    assert decomp.future_requirements == ("obs-4", "obs-5")

    res = fsc.evaluate(ctx_partial)
    assert res.status is EvaluationStatus.PARTIAL
    assert res.value is None
    assert res.resulting_state is not None
    assert res.resulting_state.values["known_maximum"] == Decimal("94")
    assert res.resulting_state.values["known_minimum"] == Decimal("79")
    assert "obs-4" in res.unresolved_requirements

    # Historical correction / revision on irregular observation schedule:
    # obs-2 initially published as 120 (erroneous spike), later corrected to 91!
    irregular_with_correction = [
        LookbackObservation(observation_id="obs-1", value=Decimal("82"), observation_date=date(2026, 6, 1), revision=0),
        LookbackObservation(observation_id="obs-2", value=Decimal("120"), observation_date=date(2026, 6, 4), revision=0, status=ObservationStatus.PRELIMINARY),
        LookbackObservation(observation_id="obs-2", value=Decimal("91"), observation_date=date(2026, 6, 4), revision=1, status=ObservationStatus.CORRECTED),
        LookbackObservation(observation_id="obs-3", value=Decimal("88"), observation_date=date(2026, 6, 11), revision=0),
    ]
    fsc_latest = FixedStrikeLookbackCallPayoff(
        payoff_id="lb-latest",
        path_key="path",
        strike_price=Decimal("80"),
        quantity=Decimal("100"),
        currency="USD",
        revision_policy=LookbackRevisionPolicy.LATEST_AVAILABLE,
    )
    assert fsc_latest.evaluate({"path": irregular_with_correction}).value == Decimal("1100")  # (91 - 80) * 100

    fsc_first = FixedStrikeLookbackCallPayoff(
        payoff_id="lb-first",
        path_key="path",
        strike_price=Decimal("80"),
        quantity=Decimal("100"),
        currency="USD",
        revision_policy=LookbackRevisionPolicy.FIRST_PUBLISHED,
    )
    assert fsc_first.evaluate({"path": irregular_with_correction}).value == Decimal("4000")  # (120 - 80) * 100


# ---------------------------------------------------------------------------
# Partial-Window Sub-Interval, Multi-Window, Continuous Monitoring & Validation
# ---------------------------------------------------------------------------


def test_partial_window_multi_window_continuous_and_validation() -> None:
    obs = [
        LookbackObservation(observation_id="d1", value=Decimal("110"), observation_date=date(2026, 6, 1)),  # outside window!
        LookbackObservation(observation_id="d2", value=Decimal("85"), observation_date=date(2026, 6, 12)),
        LookbackObservation(observation_id="d3", value=Decimal("92"), observation_date=date(2026, 6, 18)),
        LookbackObservation(observation_id="d4", value=Decimal("105"), observation_date=date(2026, 6, 28)),  # outside window!
    ]
    inner = FixedStrikeLookbackCallPayoff(
        payoff_id="inner-call", path_key="path", strike_price=Decimal("80"), quantity=Decimal("100"), currency="USD"
    )
    pw = PartialWindowLookbackPayoff(
        payoff_id="pw-call",
        currency="USD",
        inner_lookback=inner,
        window_start=date(2026, 6, 10),
        window_end=date(2026, 6, 20),
    )
    # Only Jun 12 (85) and Jun 18 (92) lie inside window -> M_W = 92 -> (92 - 80)*100 = 1200!
    assert pw.evaluate({"path": obs}).value == Decimal("1200")

    # Multi-window lookback combining two independent windows
    w1 = FixedStrikeLookbackCallPayoff(
        payoff_id="w1", path_key="p1", strike_price=Decimal("80"), quantity=Decimal("100"), currency="USD"
    )
    w2 = FixedStrikeLookbackCallPayoff(
        payoff_id="w2", path_key="p2", strike_price=Decimal("85"), quantity=Decimal("100"), currency="USD"
    )
    mw = MultiWindowLookbackPayoff(payoff_id="mw", currency="USD", windows=(w1, w2))
    # Only w1 present -> PARTIAL
    assert mw.evaluate({"p1": [Decimal("90")]}).status is EvaluationStatus.PARTIAL
    # Both present -> 1000 + 1500 = 2500
    r_mw = mw.evaluate({"p1": [Decimal("90")], "p2": [Decimal("100")]})
    assert r_mw.status is EvaluationStatus.COMPLETE and r_mw.value == Decimal("2500")
    assert len(r_mw.component_results) == 2

    # Continuous monitoring: sparse points without coverage attestation -> PARTIAL; with ExternalExtremaAttestation -> COMPLETE
    cont = FixedStrikeLookbackCallPayoff(
        payoff_id="cont-call",
        path_key="path",
        strike_price=Decimal("80"),
        quantity=Decimal("100"),
        currency="USD",
        monitoring=ObservationTreatment.CONTINUOUS,
        external_attestation_key="ext_hl",
    )
    assert cont.evaluate({"path": [Decimal("85"), Decimal("92")]}).status is EvaluationStatus.PARTIAL
    att = ExternalExtremaAttestation(attestation_id="ice-hl", maximum=Decimal("97"), minimum=Decimal("78"), is_complete=True)
    assert cont.evaluate({"ext_hl": att}).value == Decimal("1700")

    # Validation
    assert validate_lookback_payoff(mw, raise_on_error=True).is_valid
    assert validate_lookback_payoff(cont, raise_on_error=True).is_valid

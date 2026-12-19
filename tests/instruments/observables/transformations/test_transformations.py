"""Unit tests for Section 32 — Observable transformations (observables/transformations/)."""

from __future__ import annotations

import importlib
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.enums import ObservationOrigin
from commodex.instruments.observables.transformations import (
    CurrencyConversionTransformation,
    DryToWetTransformation,
    HeatingValueBasis,
    IntervalConversionMode,
    PriceScalingTransformation,
    ReturnTransformKind,
    SignTransformation,
    TransformableObservation,
    TransformationRegistry,
    UnitConversionTransformation,
    WetToDryTransformation,
    absolute_observation,
    apply_sign,
    compose_transformations,
    compute_observation_difference,
    compute_observation_ratio,
    compute_observation_return,
    convert_cumulative_to_incremental,
    convert_dry_to_wet,
    convert_incremental_to_cumulative,
    convert_interval_granularity,
    convert_minor_to_major_price,
    convert_observation_currency,
    convert_observation_unit,
    convert_rate_to_quantity,
    convert_volume_to_energy,
    convert_wet_to_dry,
    negate_observation,
    rebase_observation_series,
    validate_derived_observation_provenance,
)
from commodex.instruments.observables.types import ObservationWindow


def _utc(year: int, month: int, day: int, hour: int = 0) -> datetime:
    return datetime(year, month, day, hour, 0, tzinfo=timezone.utc)


def test_all_nineteen_transformation_modules_importable() -> None:
    modules = (
        "base",
        "types",
        "unit_conversion",
        "currency_conversion",
        "price_scaling",
        "sign",
        "differences",
        "ratios",
        "returns",
        "rebasing",
        "rate_to_quantity",
        "cumulative_to_incremental",
        "incremental_to_cumulative",
        "quality_basis",
        "energy_basis",
        "interval_conversion",
        "composable",
        "validation",
    )
    base = "commodex.instruments.observables.transformations"
    pkg = importlib.import_module(base)
    assert hasattr(pkg, "TransformableObservation")
    for mod in modules:
        imported = importlib.import_module(f"{base}.{mod}")
        assert imported is not None


def test_section_32_1_unit_currency_scaling_sign_diff_ratio_returns_and_rebasing() -> None:
    # 1. Unit conversion: USD/t -> USD/kg (1000 USD/t = 1 USD/kg) via Core Units
    copper = TransformableObservation(observation_id="CU-1", value=Decimal("9000"), unit="USD/t", currency="USD", is_additive=False)
    copper_kg = convert_observation_unit(copper, target_unit="USD/kg")
    assert copper_kg.value == Decimal("9")
    assert copper_kg.unit == "USD/kg"
    assert copper_kg.provenance is not None
    assert copper_kg.provenance.source_observations == (copper,)
    assert validate_derived_observation_provenance(copper_kg).is_valid

    # 2. Currency conversion: EUR/MWh -> GBP/MWh
    pwr_eur = TransformableObservation(observation_id="PWR-1", value=Decimal("100"), unit="EUR/MWh", currency="EUR", is_additive=False)
    pwr_gbp = convert_observation_currency(
        pwr_eur,
        target_currency="GBP",
        fx_rate=Decimal("0.85"),
        fx_pair="EUR/GBP",
        fx_observation_reference="FX-EURGBP-1",
    )
    assert pwr_gbp.value == Decimal("85.00")
    assert pwr_gbp.unit == "GBP/MWh"
    assert pwr_gbp.currency == "GBP"
    assert pwr_gbp.provenance is not None and pwr_gbp.provenance.assumptions["fx_rate"] == "0.85"

    # 3. Price scaling: US cents/bu -> USD/bu
    corn_usc = TransformableObservation(observation_id="CORN-1", value=Decimal("450"), unit="USc/bu", is_additive=False)
    corn_usd = convert_minor_to_major_price(corn_usc, major_currency="USD", target_unit="USD/bu")
    assert corn_usd.value == Decimal("4.50")
    assert corn_usd.currency == "USD"

    # 4. Sign / negation / abs
    neg = negate_observation(corn_usd)
    assert neg.value == Decimal("-4.50")
    assert absolute_observation(neg).value == Decimal("4.50")
    assert apply_sign(corn_usd, sign=1).value == Decimal("4.50")

    # 5. Difference (calendar spread) & Ratio (intercommodity)
    m1 = TransformableObservation(observation_id="CL-M1", value=Decimal("82"), unit="USD/bbl", currency="USD", is_additive=False)
    m2 = TransformableObservation(observation_id="CL-M2", value=Decimal("80"), unit="USD/bbl", currency="USD", is_additive=False)
    spread = compute_observation_difference(m1, m2)
    assert spread.value == Decimal("2")
    assert spread.provenance is not None and spread.provenance.source_observation_ids == ("CL-M1", "CL-M2")

    gold = TransformableObservation(observation_id="AU", value=Decimal("2400"), unit="USD/ozt", currency="USD", is_additive=False)
    silver = TransformableObservation(observation_id="AG", value=Decimal("30"), unit="USD/ozt", currency="USD", is_additive=False)
    ratio = compute_observation_ratio(gold, silver)
    assert ratio.value == Decimal("80")
    assert ratio.unit == "ratio"

    # 6. Returns (simple, log, absolute; negative price blocked for simple/log)
    r_simple = compute_observation_return(m2, m1, return_kind=ReturnTransformKind.SIMPLE)
    assert r_simple.value == Decimal("0.025")
    r_abs = compute_observation_return(m2, m1, return_kind=ReturnTransformKind.ABSOLUTE)
    assert r_abs.value == Decimal("2")
    r_log = compute_observation_return(m2, m1, return_kind=ReturnTransformKind.LOGARITHMIC)
    assert r_log.value > Decimal("0")

    neg_p = TransformableObservation(observation_id="NEG", value=Decimal("-5"), unit="EUR/MWh", currency="EUR")
    pos_p = TransformableObservation(observation_id="POS", value=Decimal("10"), unit="EUR/MWh", currency="EUR")
    with pytest.raises(ValueError, match="strictly positive"):
        compute_observation_return(neg_p, pos_p, return_kind=ReturnTransformKind.SIMPLE)
    assert compute_observation_return(neg_p, pos_p, return_kind=ReturnTransformKind.ABSOLUTE).value == Decimal("15")

    # 7. Index rebasing
    idx_series = (
        TransformableObservation(observation_id="I1", value=Decimal("250"), unit="index"),
        TransformableObservation(observation_id="I2", value=Decimal("300"), unit="index"),
    )
    rebased = rebase_observation_series(idx_series, anchor_observation_id="I1", new_base_level=Decimal("100"))
    assert rebased[0].value == Decimal("100")
    assert rebased[1].value == Decimal("120")
    assert validate_derived_observation_provenance(rebased[1]).is_valid


def test_section_32_1_rate_cumulative_quality_energy_interval_and_composable_pipeline() -> None:
    # 8. Rate-to-quantity (MW -> MWh over 4-hour interval)
    win_4h = ObservationWindow(start=_utc(2026, 6, 1, 0), end=_utc(2026, 6, 1, 4))
    mw_obs = TransformableObservation(observation_id="PWR-RATE", value=Decimal("50"), unit="MW", interval=win_4h, is_rate=True, is_additive=False)
    mwh_obs = convert_rate_to_quantity(mw_obs)
    assert mwh_obs.value == Decimal("200")
    assert mwh_obs.unit == "MWh"
    assert mwh_obs.is_additive is True
    assert validate_derived_observation_provenance(mwh_obs).is_valid

    # 9. Cumulative meter -> incremental -> cumulative round-trip (with rollover support)
    readings = (
        TransformableObservation(observation_id="M1", value=Decimal("900"), unit="m3", timestamp=_utc(2026, 6, 1, 0)),
        TransformableObservation(observation_id="M2", value=Decimal("980"), unit="m3", timestamp=_utc(2026, 6, 1, 1)),
        TransformableObservation(observation_id="M3", value=Decimal("30"), unit="m3", timestamp=_utc(2026, 6, 1, 2)),  # rollover @ 1000
    )
    with pytest.raises(ValueError, match="rollover_capacity"):
        convert_cumulative_to_incremental(readings)
    incs = convert_cumulative_to_incremental(readings, rollover_capacity=Decimal("1000"))
    assert tuple(i.value for i in incs) == (Decimal("80"), Decimal("50"))

    cums = convert_incremental_to_cumulative(incs)
    assert tuple(c.value for c in cums) == (Decimal("80"), Decimal("130"))

    # 10. Quality basis: wet <-> dry tonnes (10% moisture)
    wet_ore = TransformableObservation(observation_id="ORE-WET", value=Decimal("1000"), unit="t")
    dry_ore = convert_wet_to_dry(wet_ore, moisture_fraction=Decimal("0.10"), assay_reference="ASSAY-01")
    assert dry_ore.value == Decimal("900.00")
    back_wet = convert_dry_to_wet(dry_ore, moisture_fraction=Decimal("0.10"))
    assert back_wet.value == Decimal("1000")

    # 11. Energy basis: gas volume (m3) -> energy (MWh) using explicit CV (39.6 MJ/m3 -> 11 kWh/m3 -> 0.011 MWh/m3)
    gas_vol = TransformableObservation(observation_id="GAS-VOL", value=Decimal("10000"), unit="m3")
    gas_mwh = convert_volume_to_energy(
        gas_vol,
        calorific_value=Decimal("39.6"),
        energy_unit_of_cv="MJ",
        physical_unit_of_cv="m3",
        target_energy_unit="MWh",
        heating_value_basis=HeatingValueBasis.HHV,
        reference_conditions="15C/15C",
    )
    # 10000 * 39.6 MJ = 396000 MJ = 110 MWh
    assert abs(gas_mwh.value - Decimal("110")) < Decimal("1e-9")
    assert gas_mwh.unit == "MWh"
    assert validate_derived_observation_provenance(gas_mwh).is_valid

    # 12. Interval granularity conversion (two 1h intervals -> one 2h interval)
    i1 = TransformableObservation(
        observation_id="H1",
        value=Decimal("40"),
        unit="MWh",
        interval=ObservationWindow(start=_utc(2026, 6, 1, 0), end=_utc(2026, 6, 1, 1)),
    )
    i2 = TransformableObservation(
        observation_id="H2",
        value=Decimal("60"),
        unit="MWh",
        interval=ObservationWindow(start=_utc(2026, 6, 1, 1), end=_utc(2026, 6, 1, 2)),
    )
    target_2h = ObservationWindow(start=_utc(2026, 6, 1, 0), end=_utc(2026, 6, 1, 2))
    rolled_sum = convert_interval_granularity((i1, i2), target_window=target_2h, mode=IntervalConversionMode.SUM, output_id="B2H-SUM")
    rolled_tw = convert_interval_granularity((i1, i2), target_window=target_2h, mode=IntervalConversionMode.TIME_WEIGHTED_MEAN, output_id="B2H-TW")
    assert rolled_sum.value == Decimal("100")
    assert rolled_tw.value == Decimal("50")

    # 13. Composable multi-step pipeline + registry: EUR/t -> EUR/kg -> GBP/kg
    pipe = compose_transformations(
        "eur_t_to_gbp_kg",
        (
            UnitConversionTransformation("EUR/kg"),
            CurrencyConversionTransformation(target_currency="GBP", fx_rate=Decimal("0.85"), fx_pair="EUR/GBP"),
        ),
    )
    reg = TransformationRegistry()
    reg.register(pipe)
    reg.register(PriceScalingTransformation(scale_factor=Decimal("0.01"), target_unit="USD/bu", target_currency="USD"))
    reg.register(SignTransformation(-1))
    reg.register(WetToDryTransformation(Decimal("0.08")))
    reg.register(DryToWetTransformation(Decimal("0.08")))

    raw_eur_t = TransformableObservation(observation_id="RAW-1", value=Decimal("2000"), unit="EUR/t", currency="EUR", is_additive=False)
    derived = reg.get("eur_t_to_gbp_kg").apply(raw_eur_t)
    assert derived.value == Decimal("1.70")
    assert derived.unit == "GBP/kg"
    assert derived.currency == "GBP"
    assert derived.provenance is not None
    assert derived.provenance.source_observations == (raw_eur_t,)
    assert len(derived.provenance.prior_steps) == 2
    assert validate_derived_observation_provenance(derived).is_valid

    # Validation flags missing provenance on CALCULATED observations
    orphan = TransformableObservation(observation_id="ORPHAN", value=Decimal("10"), unit="MWh", origin=ObservationOrigin.CALCULATED)
    assert "MISSING_TRANSFORMATION_PROVENANCE" in validate_derived_observation_provenance(orphan).error_codes

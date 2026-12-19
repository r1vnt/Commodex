"""Tests for Section 16 physical quantity observables (`commodex.instruments.observables.quantities`)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import importlib

import pytest

from commodex.core.units.types import Quantity
from commodex.instruments.observables.quantities import (
    CalorificBasis,
    MeasurementBasis,
    MeasurementMethod,
    MeasurementUncertainty,
    QuantityObservationRegistry,
    QuantityProvenanceKind,
    QuantityReferenceConditions,
    QuantityStage,
    apply_quantity_correction,
    compute_outstanding_quantity,
    convert_quantity_to_energy_equivalent,
    convert_volume_to_standard_conditions,
    create_accepted_quantity,
    create_allocated_quantity,
    create_confirmed_quantity,
    create_contracted_quantity,
    create_delivered_quantity,
    create_dry_quantity,
    create_energy_equivalent_quantity,
    create_gross_quantity,
    create_metered_quantity,
    create_net_quantity,
    create_nominal_quantity,
    create_nominated_quantity,
    create_rejected_quantity,
    create_scheduled_quantity,
    create_settled_quantity,
    create_standard_conditions_quantity,
    create_wet_quantity,
    dry_to_wet_quantity,
    gross_to_net_quantity,
    net_to_gross_quantity,
    reconcile_scheduled_vs_metered,
    validate_quantity_observation,
    wet_to_dry_quantity,
)
from commodex.instruments.observables.types import ObservationWindow

QUANTITY_MODULES = (
    "__init__",
    "base",
    "types",
    "nominal",
    "nominated",
    "scheduled",
    "confirmed",
    "metered",
    "allocated",
    "delivered",
    "accepted",
    "rejected",
    "settled",
    "gross",
    "net",
    "dry",
    "wet",
    "standard_conditions",
    "energy_equivalent",
    "quantity_corrections",
    "validation",
)


def test_all_twenty_one_quantity_modules_importable() -> None:
    for mod in QUANTITY_MODULES:
        target = (
            "commodex.instruments.observables.quantities"
            if mod == "__init__"
            else f"commodex.instruments.observables.quantities.{mod}"
        )
        assert importlib.import_module(target) is not None


def test_all_section_16_1_quantity_stages_reconciliation_and_outstanding() -> None:
    d = date(2027, 6, 1)
    win = ObservationWindow(
        start=datetime(2027, 6, 1, 6, 0, tzinfo=timezone.utc),
        end=datetime(2027, 6, 2, 6, 0, tzinfo=timezone.utc),
    )

    contracted = create_contracted_quantity(Decimal("10000"), unit="bbl", reference_date=d, observable_id="CARGO.1")
    nominal = create_nominal_quantity(Decimal("10000"), unit="bbl", reference_date=d)
    nominated = create_nominated_quantity(Decimal("9800"), unit="bbl", reference_date=d)
    confirmed = create_confirmed_quantity(Decimal("9800"), unit="bbl", reference_date=d)
    scheduled = create_scheduled_quantity(Decimal("9800"), unit="bbl", reference_date=d)
    metered = create_metered_quantity(
        Quantity(Decimal("9745"), "bbl"),
        reference_date=d,
        measurement_interval=win,
        measurement_uncertainty=MeasurementUncertainty(standard_uncertainty=Decimal("5"), unit="bbl"),
        source_reference="FISCAL_METER_01",
    )
    allocated = create_allocated_quantity(Decimal("9745"), unit="bbl", reference_date=d, source_reference="ALLOC_01")
    delivered = create_delivered_quantity(Decimal("9745"), unit="bbl", reference_date=d, source_reference="BOL_01")
    accepted = create_accepted_quantity(Decimal("9700"), unit="bbl", reference_date=d)
    rejected = create_rejected_quantity(Decimal("45"), unit="bbl", reference_date=d, rejection_reason="Off-spec water")
    settled = create_settled_quantity(Decimal("9700"), unit="bbl", reference_date=d)

    assert contracted.provenance_kind is QuantityProvenanceKind.CONTRACTUAL_TERM
    assert metered.provenance_kind is QuantityProvenanceKind.EXTERNAL_OBSERVED
    assert nominal.quantity_stage is QuantityStage.NOMINAL
    assert nominated.quantity_stage is QuantityStage.NOMINATED
    assert confirmed.quantity_stage is QuantityStage.CONFIRMED
    assert allocated.quantity_stage is QuantityStage.ALLOCATED
    assert delivered.quantity_stage is QuantityStage.DELIVERED
    assert accepted.quantity_stage is QuantityStage.ACCEPTED
    assert rejected.quantity_stage is QuantityStage.REJECTED and rejected.metadata["rejection_reason"] == "Off-spec water"
    assert settled.quantity_stage is QuantityStage.SETTLED

    # Scheduled vs actual metered reconciliation (never assumed equal!)
    report = reconcile_scheduled_vs_metered(scheduled, metered, tolerance=Decimal("100"))
    assert report.variance == Decimal("-55")
    assert report.within_tolerance is True

    # Outstanding contractual quantity = contracted - settled = 300 bbl
    outstanding = compute_outstanding_quantity(contracted, settled)
    assert outstanding.quantity_stage is QuantityStage.OUTSTANDING
    assert outstanding.value == Decimal("300")

    # Core Units conversion directly on QuantityObservation (bbl -> gal: 1 bbl = 42 gal)
    in_gal = contracted.convert_unit("gal")
    assert in_gal.value == Decimal("420000") and in_gal.unit == "gal"

    assert (
        validate_quantity_observation(
            metered,
            require_registered_unit=True,
            require_external_source_for_actuals=True,
            require_uncertainty_for_metered=True,
        ).is_valid
        is True
    )

    # Registry
    reg = QuantityObservationRegistry()
    reg.add(scheduled)
    reg.add(metered)
    assert len(reg.list_by_stage(QuantityStage.METERED)) == 1


def test_gross_net_dry_wet_standard_conditions_energy_equivalent_and_corrections() -> None:
    d = date(2027, 6, 1)

    # Gross <-> Net with BS&W fraction (0.5% water/sediment)
    gross = create_gross_quantity(Decimal("10000"), unit="bbl", reference_date=d)
    net = gross_to_net_quantity(gross, bsw_fraction=Decimal("0.005"))
    assert net.measurement_basis is MeasurementBasis.NET
    assert net.value == Decimal("9950.000")
    back_gross = net_to_gross_quantity(net, bsw_fraction=Decimal("0.005"))
    assert back_gross.value == Decimal("10000")
    assert create_net_quantity(Decimal("500"), unit="t").measurement_basis is MeasurementBasis.NET

    # Wet <-> Dry mass with 10% moisture (1000 WMT -> 900 DMT)
    wet = create_wet_quantity(Decimal("1000"), unit="t", moisture_fraction=Decimal("0.10"), reference_date=d)
    dry = wet_to_dry_quantity(wet)
    assert dry.measurement_basis is MeasurementBasis.DRY
    assert dry.value == Decimal("900.00")
    back_wet = dry_to_wet_quantity(dry, moisture_fraction=Decimal("0.10"))
    assert back_wet.value == Decimal("1000")
    assert create_dry_quantity(Decimal("900"), unit="t").measurement_basis is MeasurementBasis.DRY

    # Standard temperature & pressure conversion (doubling pressure at constant T doubles standard volume)
    actual_rc = QuantityReferenceConditions(temperature=Decimal("15"), temperature_unit="degC", pressure=Decimal("202.65"), pressure_unit="kPa")
    std_rc = QuantityReferenceConditions(temperature=Decimal("15"), temperature_unit="degC", pressure=Decimal("101.325"), pressure_unit="kPa", standard_id="ISO_13443")
    act_vol = create_metered_quantity(
        Decimal("500"),
        unit="m^3",
        measurement_basis=MeasurementBasis.ACTUAL_CONDITIONS,
        reference_conditions=actual_rc,
        reference_date=d,
    )
    std_vol = convert_volume_to_standard_conditions(act_vol, standard_conditions=std_rc)
    assert std_vol.measurement_basis is MeasurementBasis.STANDARD_CONDITIONS
    assert std_vol.value == Decimal("1000")
    assert create_standard_conditions_quantity(Decimal("1000"), unit="m^3", reference_conditions=std_rc).value == Decimal("1000")

    # Energy equivalent conversion via Core Units (1000 m^3 * 36 MJ/m^3 = 36000 MJ = 10 MWh)
    energy = convert_quantity_to_energy_equivalent(
        std_vol,
        heating_value=Decimal("36"),
        heating_value_energy_unit="MJ",
        heating_value_denominator_unit="m^3",
        target_energy_unit="MWh",
        calorific_basis=CalorificBasis.GCV_HHV,
    )
    assert energy.measurement_basis is MeasurementBasis.ENERGY_EQUIVALENT
    assert abs(energy.value - Decimal("10")) < Decimal("1e-12") and energy.unit == "MWh"
    assert create_energy_equivalent_quantity(Decimal("10"), unit="MWh").measurement_basis is MeasurementBasis.ENERGY_EQUIVALENT

    # Audited quantity correction
    corr = apply_quantity_correction(
        act_vol,
        corrected_quantity=Decimal("505"),
        revised_at=datetime(2027, 6, 2, 9, 0, tzinfo=timezone.utc),
        reason="Meter calibration restatement",
    )
    assert corr.delta == Decimal("5")
    assert corr.corrected_observation.value == Decimal("505")
    assert corr.original_observation.value == Decimal("500")

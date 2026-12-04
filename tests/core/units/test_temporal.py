"""Time-dependent conversion schedules and historical as-of assay lookup contracts."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal as D
import pytest

import commodex.units as u
from commodex.units.advanced import (
    DEFAULT_HISTORICAL_ASSAY_CATALOG,
    HistoricalAssayCatalog,
    HistoricalAssayEntry,
    TemporalConversionSchedule,
    TimedConversionEntry,
    convert_at,
    historical_assay,
)


def test_temporal_step_and_linear_schedules_and_convert_at():
    step_sched = TemporalConversionSchedule(
        (
            TimedConversionEntry("2024-01-01", "2024-06-30", D("7.33"), source="H1"),
            TimedConversionEntry(date(2024, 7, 1), None, D("7.45"), source="H2"),
        ),
        source_unit="metric_ton",
        target_unit="bbl",
        mode="step",
    )
    assert len(step_sched.entries) == 2
    assert step_sched.resolve(as_of="2024-03-15") == D("7.33")
    assert step_sched.resolve(as_of=datetime(2024, 8, 1, 12, 0)) == D("7.45")

    q_h1 = convert_at(u.Q_(D(10), "metric_ton"), "bbl", schedule=step_sched, as_of="2024-05-01")
    q_h2 = convert_at(u.Q_(D(10), "metric_ton"), "bbl", schedule=step_sched, as_of="2024-09-01")
    assert q_h1.magnitude == D("73.30")
    assert q_h2.magnitude == D("74.50")

    # Schedule without explicit schedule.target_unit
    direct_sched = TemporalConversionSchedule((TimedConversionEntry("2024-01-01", None, 2.5),))
    assert convert_at(u.Q_(4.0, "kg"), "lb", schedule=direct_sched, as_of="2024-02-01").magnitude == pytest.approx(10.0)

    # Linear interpolation across a gap between entries
    lin_sched = TemporalConversionSchedule(
        (
            TimedConversionEntry("2024-01-01", "2024-01-10", D("10")),
            TimedConversionEntry("2024-01-20", "2024-01-31", D("20")),
        ),
        mode="linear",
    )
    assert lin_sched.resolve(as_of="2024-01-15") == D("15")


def test_temporal_assay_schedule_and_validation_errors():
    assay_sched = TemporalConversionSchedule(
        (
            TimedConversionEntry("2020-01-01", "2022-12-31", u.CrudeAssay.brent()),
            TimedConversionEntry("2023-01-01", None, u.CrudeAssay.wti()),
        )
    )
    mt_2021 = convert_at(u.Q_(D(1000), "bbl"), "metric_ton", schedule=assay_sched, as_of="2021-06-01")
    mt_2024 = convert_at(u.Q_(D(1000), "bbl"), "metric_ton", schedule=assay_sched, as_of="2024-06-01")
    assert mt_2021.magnitude != mt_2024.magnitude

    with pytest.raises(u.MissingReferenceConditionsError):
        assay_sched.resolve(as_of=None)
    with pytest.raises(u.MissingReferenceConditionsError):
        assay_sched.resolve(as_of="2015-01-01")
    with pytest.raises(TypeError):
        assay_sched.resolve(as_of=20240101)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        TimedConversionEntry("2024-05-01", "2024-01-01", D(1))
    with pytest.raises(TypeError):
        TimedConversionEntry("2024-01-01", None, True)
    with pytest.raises(ValueError):
        TimedConversionEntry("2024-01-01", None, -1.0)
    with pytest.raises(ValueError):
        TimedConversionEntry("2024-01-01", None, D("-2"))
    with pytest.raises(ValueError):
        TemporalConversionSchedule(())
    with pytest.raises(ValueError):
        TemporalConversionSchedule((TimedConversionEntry("2024-01-01", None, D(1)),), mode="cubic")
    with pytest.raises(TypeError):
        TemporalConversionSchedule((TimedConversionEntry("2024-01-01", None, u.CrudeAssay.brent()),), mode="linear")
    with pytest.raises(ValueError, match="Overlapping"):
        TemporalConversionSchedule((
            TimedConversionEntry("2024-01-01", "2024-06-30", D(1)),
            TimedConversionEntry("2024-06-01", "2024-12-31", D(2)),
        ))
    with pytest.raises(TypeError):
        convert_at(u.Q_(1, "kg"), "g", schedule="bad", as_of="2024-01-01")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        convert_at(100, "g", schedule=TemporalConversionSchedule((TimedConversionEntry("2024-01-01", None, D(1)),)), as_of="2024-01-01")


def test_historical_assay_catalog_vintages_and_overlap_rejection():
    brent_2015 = historical_assay("CrudeAssay.brent", as_of="2015-06-15")
    brent_2020 = historical_assay("CrudeAssay.brent", as_of="2020-06-15T08:30:00")
    brent_2025 = historical_assay("CrudeAssay.brent", as_of=date(2025, 1, 10))
    assert brent_2015.api_gravity == pytest.approx(38.0)
    assert brent_2020.api_gravity == pytest.approx(38.1)
    assert brent_2025 == u.CrudeAssay.brent()
    assert len(DEFAULT_HISTORICAL_ASSAY_CATALOG.vintages("CrudeAssay.brent")) == 3

    cat = HistoricalAssayCatalog()
    cat.register(HistoricalAssayEntry("Field.A", "2020-01-01", "2021-12-31", u.CrudeAssay.brent(), version="v1"))
    with pytest.raises(ValueError, match="Overlapping"):
        cat.register(HistoricalAssayEntry("Field.A", "2021-06-01", None, u.CrudeAssay.wti()))
    with pytest.raises(TypeError):
        cat.register("not_an_entry")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        HistoricalAssayEntry("", "2020-01-01", None, u.CrudeAssay.brent())
    with pytest.raises(ValueError):
        HistoricalAssayEntry("Field.B", "2022-01-01", "2021-01-01", u.CrudeAssay.brent())
    with pytest.raises(KeyError):
        cat.resolve_assay("Missing", as_of="2020-06-01")
    with pytest.raises(KeyError):
        cat.vintages("Missing")
    with pytest.raises(u.MissingReferenceConditionsError):
        cat.resolve_assay("Field.A", as_of="2018-01-01")

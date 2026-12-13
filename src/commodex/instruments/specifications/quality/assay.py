"""Adapt Core assay evidence without guessing analytical units."""

from ....core.conventions.quality import AssayRecord, AssayStage, resolve_splitting_limit_assay
from .measurement import QualityMeasurement


def assay_measurements(assay: AssayRecord, units):
    return {key: QualityMeasurement(value, units[key], assay.basis)
            for key, value in assay.measurements.items()}


__all__ = ["AssayRecord", "AssayStage", "resolve_splitting_limit_assay", "assay_measurements"]

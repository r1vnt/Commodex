"""Observable transformations package wrapping Core Units and Core Calendar engines (Section 32).

Every derived observation retains its original source observations and explicit
conversion assumptions in ``provenance``.
"""

from __future__ import annotations

from .base import BaseTransformation, TransformationRegistry
from .composable import TransformationPipeline, compose_transformations
from .cumulative_to_incremental import convert_cumulative_to_incremental
from .currency_conversion import (
    CurrencyConversionTransformation,
    convert_observation_currency,
)
from .differences import compute_observation_difference
from .energy_basis import (
    HeatingValueBasis,
    VolumeToEnergyTransformation,
    convert_volume_to_energy,
)
from .incremental_to_cumulative import convert_incremental_to_cumulative
from .interval_conversion import IntervalConversionMode, convert_interval_granularity
from .price_scaling import (
    PriceScalingTransformation,
    convert_minor_to_major_price,
    scale_price_observation,
)
from .quality_basis import (
    DryToWetTransformation,
    WetToDryTransformation,
    convert_dry_to_wet,
    convert_wet_to_dry,
)
from .rate_to_quantity import convert_rate_to_quantity
from .ratios import compute_observation_ratio
from .rebasing import rebase_observation_series
from .returns import ReturnTransformKind, compute_observation_return
from .sign import (
    SignTransformation,
    absolute_observation,
    apply_sign,
    negate_observation,
)
from .types import (
    TransformableObservation,
    TransformationKind,
    TransformationProvenance,
)
from .unit_conversion import UnitConversionTransformation, convert_observation_unit
from .validation import (
    TransformationValidationIssue,
    TransformationValidationResult,
    validate_derived_observation_provenance,
)

__all__ = (
    # types & base
    "TransformationKind",
    "TransformationProvenance",
    "TransformableObservation",
    "BaseTransformation",
    "TransformationRegistry",
    # unit, currency, price scaling, sign
    "UnitConversionTransformation",
    "convert_observation_unit",
    "CurrencyConversionTransformation",
    "convert_observation_currency",
    "PriceScalingTransformation",
    "scale_price_observation",
    "convert_minor_to_major_price",
    "SignTransformation",
    "apply_sign",
    "negate_observation",
    "absolute_observation",
    # differences, ratios, returns, rebasing
    "compute_observation_difference",
    "compute_observation_ratio",
    "ReturnTransformKind",
    "compute_observation_return",
    "rebase_observation_series",
    # rate/interval, cumulative/incremental, quality/energy basis, composable
    "convert_rate_to_quantity",
    "IntervalConversionMode",
    "convert_interval_granularity",
    "convert_cumulative_to_incremental",
    "convert_incremental_to_cumulative",
    "WetToDryTransformation",
    "DryToWetTransformation",
    "convert_wet_to_dry",
    "convert_dry_to_wet",
    "HeatingValueBasis",
    "VolumeToEnergyTransformation",
    "convert_volume_to_energy",
    "TransformationPipeline",
    "compose_transformations",
    # validation
    "TransformationValidationIssue",
    "TransformationValidationResult",
    "validate_derived_observation_provenance",
)

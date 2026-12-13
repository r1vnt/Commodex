"""Contractual benchmark averaging conventions (exact Decimal, negative-price safe)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from .enums import BenchmarkAveragingMethod

__all__ = [
    "BenchmarkAveragingConvention",
]


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, (int, str)):
        result = Decimal(value)
    else:
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


def _quantize(value: Decimal, places: int) -> Decimal:
    quantum = Decimal("1").scaleb(-places)
    return value.quantize(quantum, rounding=ROUND_HALF_UP)


@dataclass(frozen=True, slots=True)
class BenchmarkAveragingConvention:
    """Contractual rule governing aggregation of scheduled benchmark observations."""

    method: BenchmarkAveragingMethod = BenchmarkAveragingMethod.ARITHMETIC_MEAN
    min_observations_required: int = 1
    exclude_missing_observations: bool = False
    exclude_preliminary_observations: bool = True
    trim_fraction_low: Decimal | None = None
    trim_fraction_high: Decimal | None = None
    round_individual_observations: bool = False
    observation_decimal_places: int | None = None
    average_decimal_places: int | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        method = BenchmarkAveragingMethod(self.method)
        if isinstance(self.min_observations_required, bool) or not isinstance(
            self.min_observations_required, int
        ):
            raise TypeError("min_observations_required must be an int")
        if self.min_observations_required < 1:
            raise ValueError("min_observations_required must be >= 1")
        for flag_name in (
            "exclude_missing_observations",
            "exclude_preliminary_observations",
            "round_individual_observations",
        ):
            if type(getattr(self, flag_name)) is not bool:
                raise TypeError(f"{flag_name} must be bool")

        t_low = (
            _decimal(self.trim_fraction_low, "trim_fraction_low")
            if self.trim_fraction_low is not None
            else None
        )
        t_high = (
            _decimal(self.trim_fraction_high, "trim_fraction_high")
            if self.trim_fraction_high is not None
            else None
        )
        for label, frac in (("trim_fraction_low", t_low), ("trim_fraction_high", t_high)):
            if frac is not None and (frac < 0 or frac >= Decimal("0.5")):
                raise ValueError(f"{label} must be in [0, 0.5)")
        if t_low is not None and t_high is not None and (t_low + t_high) >= Decimal("1"):
            raise ValueError("trim_fraction_low + trim_fraction_high must be < 1")

        for places_name in ("observation_decimal_places", "average_decimal_places"):
            val = getattr(self, places_name)
            if val is not None:
                if isinstance(val, bool) or not isinstance(val, int):
                    raise TypeError(f"{places_name} must be an int")
                if val < 0:
                    raise ValueError(f"{places_name} must be non-negative")

        if self.round_individual_observations and self.observation_decimal_places is None:
            raise ValueError(
                "observation_decimal_places is required when round_individual_observations is True"
            )
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "method", method)
        object.__setattr__(self, "trim_fraction_low", t_low)
        object.__setattr__(self, "trim_fraction_high", t_high)

    def aggregate(
        self,
        observations: Iterable[Decimal | int | str],
        *,
        weights: Iterable[Decimal | int | str] | None = None,
    ) -> Decimal:
        """Aggregate eligible benchmark observations using exact ``Decimal`` arithmetic.

        Supports negative commodity prices across all defined methods.
        """
        values = [_decimal(v, "observations[]") for v in observations]
        if len(values) < self.min_observations_required:
            raise ValueError(
                f"Expected at least {self.min_observations_required} observations, got {len(values)}"
            )
        if self.round_individual_observations and self.observation_decimal_places is not None:
            values = [_quantize(v, self.observation_decimal_places) for v in values]

        if self.method is BenchmarkAveragingMethod.SINGLE_OBSERVATION:
            if len(values) != 1:
                raise ValueError(f"SINGLE_OBSERVATION requires exactly 1 observation, got {len(values)}")
            result = values[0]
        elif self.method is BenchmarkAveragingMethod.ARITHMETIC_MEAN:
            result = sum(values, Decimal("0")) / Decimal(len(values))
        elif self.method in (
            BenchmarkAveragingMethod.WEIGHTED_MEAN,
            BenchmarkAveragingMethod.VOLUME_WEIGHTED,
            BenchmarkAveragingMethod.TIME_WEIGHTED,
        ):
            if weights is None:
                raise ValueError(f"{self.method.value} requires weights")
            w_list = [_decimal(w, "weights[]") for w in weights]
            if len(w_list) != len(values):
                raise ValueError("weights length must match observations length")
            if any(w < 0 for w in w_list):
                raise ValueError("weights must be non-negative")
            total_w = sum(w_list, Decimal("0"))
            if total_w <= 0:
                raise ValueError("sum of weights must be positive")
            result = sum((v * w for v, w in zip(values, w_list, strict=True)), Decimal("0")) / total_w
        elif self.method is BenchmarkAveragingMethod.MEDIAN:
            ordered = sorted(values)
            n = len(ordered)
            mid = n // 2
            result = (
                ordered[mid]
                if n % 2 == 1
                else (ordered[mid - 1] + ordered[mid]) / Decimal("2")
            )
        elif self.method is BenchmarkAveragingMethod.TRIMMED_MEAN:
            ordered = sorted(values)
            n = len(ordered)
            low_trim = int(Decimal(n) * (self.trim_fraction_low or Decimal("0")))
            high_trim = int(Decimal(n) * (self.trim_fraction_high or Decimal("0")))
            kept = ordered[low_trim : n - high_trim if high_trim > 0 else n]
            if not kept:
                raise ValueError("Trimming excluded all observations")
            result = sum(kept, Decimal("0")) / Decimal(len(kept))
        else:
            raise ValueError(f"Averaging method {self.method.value!r} requires a custom calculator")

        if self.average_decimal_places is not None:
            result = _quantize(result, self.average_decimal_places)
        return result

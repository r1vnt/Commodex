"""Settlement pricing over contractual observation windows.

Supports equal-weighted arithmetic means, quantity-, volume-, time-, and
delivery-hour-weighted means, domain-validated geometric means, medians,
trimmed means, and user-provided custom aggregations.

Negative commodity prices are supported across linear, median, trimmed, and
custom aggregations. Geometric averaging performs explicit mathematical domain
validation and rejects negative observations rather than producing invalid or
undefined results.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, localcontext
from enum import StrEnum
from fractions import Fraction
from typing import TypeAlias, cast

from ...calendar.provenance import freeze_audit_value
from ..enums import RoundingMode
from .cash import CashReferenceMethod, CashReferencePrice
from .types import SettlementPeriod, SettlementPriceRule

__all__ = [
    "AveragingConvention",
    "AveragingMethod",
    "AveragingObservation",
    "AveragingResult",
    "CustomAggregator",
    "GeometricDomainPolicy",
    "MedianRule",
    "TrimRule",
    "arithmetic_mean",
    "calculate_settlement_average",
    "delivery_hour_weighted_mean",
    "geometric_mean",
    "median_price",
    "quantity_weighted_mean",
    "time_weighted_mean",
    "trimmed_mean",
    "volume_weighted_mean",
]

CustomAggregator: TypeAlias = Callable[
    [tuple["AveragingObservation", ...], Mapping[str, object]], Decimal
]


class AveragingMethod(StrEnum):
    """Contractual averaging methodology over a settlement observation window."""

    ARITHMETIC_MEAN = "arithmetic_mean"
    """Equal-weighted arithmetic average of eligible observations."""

    QUANTITY_WEIGHTED_MEAN = "quantity_weighted_mean"
    """Average weighted by delivered or contractual quantity."""

    VOLUME_WEIGHTED_MEAN = "volume_weighted_mean"
    """Average weighted by market transaction volume."""

    TIME_WEIGHTED_MEAN = "time_weighted_mean"
    """Average weighted by applicable time intervals."""

    DELIVERY_HOUR_WEIGHTED_MEAN = "delivery_hour_weighted_mean"
    """Average weighted by physical delivery exposure hours."""

    GEOMETRIC_MEAN = "geometric_mean"
    """Geometric average where expressly defined and mathematically valid."""

    MEDIAN = "median"
    """Contract-defined median of eligible observations."""

    TRIMMED_MEAN = "trimmed_mean"
    """Arithmetic mean after applying contract-defined tail exclusion rules."""

    CUSTOM_AGGREGATION = "custom_aggregation"
    """User-provided contractual aggregation methodology."""


class MedianRule(StrEnum):
    """Contractual tie-breaking rule for the median of an even number of observations."""

    MIDPOINT = "midpoint"
    """Arithmetic midpoint of the two central observations."""

    LOWER = "lower"
    """Lower of the two central observations."""

    UPPER = "upper"
    """Upper of the two central observations."""


class GeometricDomainPolicy(StrEnum):
    """Explicit mathematical domain rule for geometric averaging."""

    STRICTLY_POSITIVE = "strictly_positive"
    """Require every eligible price P_i > 0 (rejects zero and negative prices)."""

    ALLOW_ZERO = "allow_zero"
    """Require every eligible price P_i >= 0 (returns 0 if any P_i == 0; rejects negative prices)."""


_TO_CASH_REF_METHOD: dict[AveragingMethod, CashReferenceMethod] = {
    AveragingMethod.ARITHMETIC_MEAN: CashReferenceMethod.ARITHMETIC_AVERAGE,
    AveragingMethod.QUANTITY_WEIGHTED_MEAN: CashReferenceMethod.WEIGHTED_AVERAGE,
    AveragingMethod.VOLUME_WEIGHTED_MEAN: CashReferenceMethod.VWAP,
    AveragingMethod.TIME_WEIGHTED_MEAN: CashReferenceMethod.TWAP,
    AveragingMethod.DELIVERY_HOUR_WEIGHTED_MEAN: CashReferenceMethod.WEIGHTED_AVERAGE,
    AveragingMethod.GEOMETRIC_MEAN: CashReferenceMethod.FORMULA_SETTLEMENT,
    AveragingMethod.MEDIAN: CashReferenceMethod.FORMULA_SETTLEMENT,
    AveragingMethod.TRIMMED_MEAN: CashReferenceMethod.FORMULA_SETTLEMENT,
    AveragingMethod.CUSTOM_AGGREGATION: CashReferenceMethod.FORMULA_SETTLEMENT,
}


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


def _exact_bool(value: object, name: str) -> bool:
    if type(value) is not bool:
        raise TypeError(f"{name} must be a bool")
    return value


def _exact_int(value: object, name: str, *, allow_negative: bool = True) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if not allow_negative and value < 0:
        raise ValueError(f"{name} cannot be negative")
    return value


def _decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = True,
    allow_zero: bool = True,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    if not allow_zero and result == 0:
        raise ValueError(f"{name} must be non-zero")
    return result


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


def _fraction_to_decimal(value: Fraction) -> Decimal:
    return Decimal(value.numerator) / Decimal(value.denominator)


def _round_decimal(
    value: Decimal,
    rounding_mode: RoundingMode | str | None,
    decimal_places: int | None,
) -> Decimal:
    if decimal_places is None:
        return value
    places = _exact_int(decimal_places, "decimal_places", allow_negative=False)
    mode = RoundingMode.HALF_UP if rounding_mode is None else RoundingMode(rounding_mode)
    quantum = Decimal(1) if places == 0 else Decimal(1).scaleb(-places)
    return value.quantize(quantum, rounding=mode.decimal_rounding)


@dataclass(frozen=True, slots=True)
class AveragingObservation:
    """Single observation within a settlement pricing window."""

    price: Decimal
    observation_date: date | None = None
    quantity: Decimal | None = None
    volume: Decimal | None = None
    duration: timedelta | Decimal | int | None = None
    delivery_hours: Decimal | None = None
    eligible: bool = True
    source: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "price", _decimal(self.price, "price"))
        if self.observation_date is not None:
            _exact_date(self.observation_date, "observation_date")
        if self.quantity is not None:
            object.__setattr__(
                self, "quantity", _decimal(self.quantity, "quantity", allow_negative=False)
            )
        if self.volume is not None:
            object.__setattr__(
                self, "volume", _decimal(self.volume, "volume", allow_negative=False)
            )
        if self.duration is not None:
            if isinstance(self.duration, timedelta):
                if self.duration < timedelta(0):
                    raise ValueError("duration cannot be negative")
            else:
                object.__setattr__(
                    self, "duration", _decimal(self.duration, "duration", allow_negative=False)
                )
        if self.delivery_hours is not None:
            object.__setattr__(
                self,
                "delivery_hours",
                _decimal(self.delivery_hours, "delivery_hours", allow_negative=False),
            )
        _exact_bool(self.eligible, "eligible")
        object.__setattr__(self, "source", _opt_text(self.source, "source"))


@dataclass(frozen=True, slots=True)
class TrimRule:
    """Contract-defined exclusion rule for trimmed mean averaging."""

    trim_low_count: int = 0
    trim_high_count: int = 0
    trim_low_fraction: Decimal | None = None
    trim_high_fraction: Decimal | None = None

    def __post_init__(self) -> None:
        low_c = _exact_int(self.trim_low_count, "trim_low_count", allow_negative=False)
        high_c = _exact_int(self.trim_high_count, "trim_high_count", allow_negative=False)
        if self.trim_low_fraction is not None:
            low_f = _decimal(self.trim_low_fraction, "trim_low_fraction", allow_negative=False)
            if low_f >= Decimal("0.5"):
                raise ValueError("trim_low_fraction must be strictly less than 0.5")
            object.__setattr__(self, "trim_low_fraction", low_f)
            if low_c > 0:
                raise ValueError("Cannot specify both trim_low_count and trim_low_fraction")
        if self.trim_high_fraction is not None:
            high_f = _decimal(self.trim_high_fraction, "trim_high_fraction", allow_negative=False)
            if high_f >= Decimal("0.5"):
                raise ValueError("trim_high_fraction must be strictly less than 0.5")
            object.__setattr__(self, "trim_high_fraction", high_f)
            if high_c > 0:
                raise ValueError("Cannot specify both trim_high_count and trim_high_fraction")

    def resolve_counts(self, n: int) -> tuple[int, int]:
        """Resolve ``(drop_low, drop_high)`` observation counts for sample size ``n``."""
        if n <= 0:
            raise ValueError("At least one observation is required")
        drop_low = (
            math.floor(n * self.trim_low_fraction)
            if self.trim_low_fraction is not None
            else self.trim_low_count
        )
        drop_high = (
            math.floor(n * self.trim_high_fraction)
            if self.trim_high_fraction is not None
            else self.trim_high_count
        )
        if drop_low + drop_high >= n:
            raise ValueError(
                f"Trim rule excludes {drop_low + drop_high} of {n} observations, leaving none"
            )
        return drop_low, drop_high

    @classmethod
    def by_count(cls, low: int, high: int | None = None) -> TrimRule:
        """Exclude an exact number of lowest and highest observations."""
        return cls(trim_low_count=low, trim_high_count=low if high is None else high)

    @classmethod
    def by_fraction(cls, low: Decimal, high: Decimal | None = None) -> TrimRule:
        """Exclude a floor-rounded fraction of lowest and highest observations."""
        return cls(trim_low_fraction=low, trim_high_fraction=low if high is None else high)


@dataclass(frozen=True, slots=True)
class AveragingConvention:
    """Declarative convention for settlement averaging over an observation window."""

    method: AveragingMethod | str
    window: SettlementPeriod | None = None
    require_window_dates: bool = False
    trim_rule: TrimRule | None = None
    median_rule: MedianRule | str = MedianRule.MIDPOINT
    geometric_domain_policy: GeometricDomainPolicy | str = GeometricDomainPolicy.STRICTLY_POSITIVE
    rounding_mode: RoundingMode | str | None = None
    decimal_places: int | None = None
    currency: str | None = None
    price_unit: str | None = None
    benchmark_id: str | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        method = AveragingMethod(self.method)
        object.__setattr__(self, "method", method)
        if self.window is not None and not isinstance(self.window, SettlementPeriod):
            raise TypeError("window must be a SettlementPeriod")
        _exact_bool(self.require_window_dates, "require_window_dates")
        if self.trim_rule is not None and not isinstance(self.trim_rule, TrimRule):
            raise TypeError("trim_rule must be a TrimRule")
        if method is AveragingMethod.TRIMMED_MEAN and self.trim_rule is None:
            raise ValueError("trimmed_mean convention requires a TrimRule")
        object.__setattr__(self, "median_rule", MedianRule(self.median_rule))
        object.__setattr__(
            self,
            "geometric_domain_policy",
            GeometricDomainPolicy(self.geometric_domain_policy),
        )
        if self.rounding_mode is not None:
            object.__setattr__(self, "rounding_mode", RoundingMode(self.rounding_mode))
        if self.decimal_places is not None:
            _exact_int(self.decimal_places, "decimal_places", allow_negative=False)
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _opt_text(self.price_unit, "price_unit"))
        object.__setattr__(self, "benchmark_id", _opt_text(self.benchmark_id, "benchmark_id"))
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    def to_price_rule(self) -> SettlementPriceRule:
        """Project to a :class:`SettlementPriceRule` for use on :class:`SettlementConvention`."""
        merged_params: dict[str, object] = dict(self.parameters)
        merged_params["averaging_method"] = cast(AveragingMethod, self.method).value
        if self.method is AveragingMethod.MEDIAN:
            merged_params["median_rule"] = cast(MedianRule, self.median_rule).value
        if self.method is AveragingMethod.GEOMETRIC_MEAN:
            merged_params["geometric_domain_policy"] = cast(
                GeometricDomainPolicy, self.geometric_domain_policy
            ).value
        return SettlementPriceRule(
            rule_type=_TO_CASH_REF_METHOD[cast(AveragingMethod, self.method)].value,
            benchmark_id=self.benchmark_id,
            price_unit=self.price_unit,
            currency=self.currency,
            calendar_id=self.window.calendar_id if self.window is not None else None,
            rounding_mode=self.rounding_mode,
            decimal_places=self.decimal_places,
            parameters=merged_params,
        )


@dataclass(frozen=True, slots=True)
class AveragingResult:
    """Resolved settlement average with window and exclusion provenance."""

    price: Decimal
    unrounded_price: Decimal
    method: AveragingMethod
    observation_count: int
    total_observations: int
    excluded_count: int
    total_weight: Decimal | None = None
    window: SettlementPeriod | None = None
    currency: str | None = None
    price_unit: str | None = None
    benchmark_id: str | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "price", _decimal(self.price, "price"))
        object.__setattr__(
            self, "unrounded_price", _decimal(self.unrounded_price, "unrounded_price")
        )
        object.__setattr__(self, "method", AveragingMethod(self.method))
        _exact_int(self.observation_count, "observation_count", allow_negative=False)
        _exact_int(self.total_observations, "total_observations", allow_negative=False)
        _exact_int(self.excluded_count, "excluded_count", allow_negative=False)
        if self.total_weight is not None:
            object.__setattr__(
                self, "total_weight", _decimal(self.total_weight, "total_weight", allow_negative=False)
            )
        if self.window is not None and not isinstance(self.window, SettlementPeriod):
            raise TypeError("window must be a SettlementPeriod")
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _opt_text(self.price_unit, "price_unit"))
        object.__setattr__(self, "benchmark_id", _opt_text(self.benchmark_id, "benchmark_id"))
        object.__setattr__(self, "metadata", _freeze(self.metadata))

    def to_cash_reference_price(self) -> CashReferencePrice:
        """Convert to a :class:`CashReferencePrice` for downstream cash settlement evaluation."""
        ref_method = _TO_CASH_REF_METHOD[self.method]
        meta: dict[str, object] = dict(self.metadata)
        meta["averaging_method"] = self.method.value
        meta["excluded_count"] = self.excluded_count
        return CashReferencePrice(
            price=self.price,
            method=ref_method,
            requested_method=ref_method,
            observation_count=self.observation_count,
            used_fallback=False,
            unrounded_price=self.unrounded_price,
            currency=self.currency,
            price_unit=self.price_unit,
            benchmark_id=self.benchmark_id,
            metadata=meta,
        )


def _weighted_ratio(
    prices: Iterable[Decimal | int],
    weights: Iterable[Decimal | int],
    *,
    weight_name: str,
) -> tuple[Decimal, Decimal]:
    if isinstance(prices, (Mapping, str, bytes)) or isinstance(weights, (Mapping, str, bytes)):
        raise TypeError(f"Supply prices and {weight_name}s as ordered sequences")
    p_list = [_decimal(p, "price") for p in prices]
    w_list = [_decimal(w, weight_name, allow_negative=False) for w in weights]
    if not p_list:
        raise ValueError("At least one observation is required")
    if len(p_list) != len(w_list):
        raise ValueError(f"Each price observation requires exactly one {weight_name}")
    total_w = sum((Fraction(w) for w in w_list), Fraction())
    if total_w <= 0:
        raise ValueError(f"Total {weight_name} must be strictly positive")
    weighted_sum = sum(
        (Fraction(p) * Fraction(w) for p, w in zip(p_list, w_list, strict=True)),
        Fraction(),
    )
    return _fraction_to_decimal(weighted_sum / total_w), sum(w_list, Decimal(0))


def arithmetic_mean(prices: Iterable[Decimal | int]) -> Decimal:
    """Compute the equal-weighted arithmetic mean ``(1 / n) * sum(P_i)``."""
    if isinstance(prices, (Mapping, str, bytes)):
        raise TypeError("Supply prices as an ordered sequence")
    p_list = [_decimal(p, "price") for p in prices]
    if not p_list:
        raise ValueError("At least one price observation is required")
    total = sum((Fraction(p) for p in p_list), Fraction())
    return _fraction_to_decimal(total / len(p_list))


def quantity_weighted_mean(
    prices: Iterable[Decimal | int],
    quantities: Iterable[Decimal | int],
) -> Decimal:
    """Compute the quantity-weighted average ``sum(Q_i * P_i) / sum(Q_i)``."""
    avg, _ = _weighted_ratio(prices, quantities, weight_name="quantity")
    return avg


def volume_weighted_mean(
    prices: Iterable[Decimal | int],
    volumes: Iterable[Decimal | int],
) -> Decimal:
    """Compute the market volume-weighted average ``sum(V_i * P_i) / sum(V_i)``."""
    avg, _ = _weighted_ratio(prices, volumes, weight_name="volume")
    return avg


def time_weighted_mean(
    prices: Iterable[Decimal | int],
    durations: Iterable[timedelta | Decimal | int],
) -> Decimal:
    """Compute the time-weighted average over ``timedelta`` or numeric duration intervals."""
    if isinstance(prices, (Mapping, str, bytes)) or isinstance(durations, (Mapping, str, bytes)):
        raise TypeError("Supply prices and durations as ordered sequences")
    p_list = [_decimal(p, "price") for p in prices]
    d_raw = list(durations)
    if not p_list:
        raise ValueError("At least one observation is required")
    if len(p_list) != len(d_raw):
        raise ValueError("Each price observation requires exactly one duration")
    is_td = [isinstance(d, timedelta) for d in d_raw]
    if any(is_td) and not all(is_td):
        raise TypeError("Cannot mix timedelta and numeric durations")
    weights: list[Decimal] = []
    for d in d_raw:
        if isinstance(d, timedelta):
            if d < timedelta(0):
                raise ValueError("duration cannot be negative")
            weights.append(Decimal(d // timedelta.resolution))
        else:
            weights.append(_decimal(d, "duration", allow_negative=False))
    avg, _ = _weighted_ratio(p_list, weights, weight_name="duration")
    return avg


def delivery_hour_weighted_mean(
    prices: Iterable[Decimal | int],
    delivery_hours: Iterable[Decimal | int],
) -> Decimal:
    """Compute the delivery-hour-weighted average over physical delivery exposure."""
    avg, _ = _weighted_ratio(prices, delivery_hours, weight_name="delivery_hours")
    return avg


def geometric_mean(
    prices: Iterable[Decimal | int],
    *,
    domain_policy: GeometricDomainPolicy | str = GeometricDomainPolicy.STRICTLY_POSITIVE,
) -> Decimal:
    """Compute the geometric mean with explicit mathematical domain validation.

    Negative prices are always rejected. Zero prices are rejected under
    :attr:`GeometricDomainPolicy.STRICTLY_POSITIVE` (the default) and yield
    ``Decimal("0")`` under :attr:`GeometricDomainPolicy.ALLOW_ZERO`.
    """
    if isinstance(prices, (Mapping, str, bytes)):
        raise TypeError("Supply prices as an ordered sequence")
    policy = GeometricDomainPolicy(domain_policy)
    p_list = [_decimal(p, "price") for p in prices]
    if not p_list:
        raise ValueError("At least one price observation is required")

    for p in p_list:
        if p < 0:
            raise ValueError(
                f"Geometric mean is undefined for negative commodity price {p}"
            )
        if p == 0 and policy is GeometricDomainPolicy.STRICTLY_POSITIVE:
            raise ValueError(
                "Geometric mean requires strictly positive prices under domain_policy='strictly_positive'"
            )
    if any(p == 0 for p in p_list):
        return Decimal(0)

    if len(p_list) == 1:
        return p_list[0]

    with localcontext() as ctx:
        target_prec = ctx.prec
        ctx.prec = max(50, target_prec + 20)
        mean_log = sum((p.ln() for p in p_list), Decimal(0)) / Decimal(len(p_list))
        high_prec_result = mean_log.exp()
    return +high_prec_result


def median_price(
    prices: Iterable[Decimal | int],
    *,
    rule: MedianRule | str = MedianRule.MIDPOINT,
) -> Decimal:
    """Compute the contract-defined median of price observations (supports negative prices)."""
    if isinstance(prices, (Mapping, str, bytes)):
        raise TypeError("Supply prices as an ordered sequence")
    median_rule = MedianRule(rule)
    sorted_prices = sorted(_decimal(p, "price") for p in prices)
    n = len(sorted_prices)
    if n == 0:
        raise ValueError("At least one price observation is required")
    mid = n // 2
    if n % 2 == 1:
        return sorted_prices[mid]
    lower, upper = sorted_prices[mid - 1], sorted_prices[mid]
    if median_rule is MedianRule.LOWER:
        return lower
    if median_rule is MedianRule.UPPER:
        return upper
    return _fraction_to_decimal((Fraction(lower) + Fraction(upper)) / 2)


def trimmed_mean(
    prices: Iterable[Decimal | int],
    *,
    trim_rule: TrimRule,
) -> Decimal:
    """Compute the arithmetic mean after dropping tail observations per ``trim_rule``."""
    if isinstance(prices, (Mapping, str, bytes)):
        raise TypeError("Supply prices as an ordered sequence")
    if not isinstance(trim_rule, TrimRule):
        raise TypeError("trim_rule must be a TrimRule")
    sorted_prices = sorted(_decimal(p, "price") for p in prices)
    n = len(sorted_prices)
    drop_low, drop_high = trim_rule.resolve_counts(n)
    end = n - drop_high if drop_high > 0 else n
    retained = sorted_prices[drop_low:end]
    return arithmetic_mean(retained)


def calculate_settlement_average(
    method_or_convention: AveragingConvention | AveragingMethod | str,
    observations: Iterable[AveragingObservation],
    *,
    trim_rule: TrimRule | None = None,
    median_rule: MedianRule | str | None = None,
    geometric_domain_policy: GeometricDomainPolicy | str | None = None,
    custom_aggregator: CustomAggregator | None = None,
    rounding_mode: RoundingMode | str | None = None,
    decimal_places: int | None = None,
    parameters: Mapping[str, object] | None = None,
) -> AveragingResult:
    """Evaluate a settlement average over an observation window with full provenance."""
    if isinstance(method_or_convention, AveragingConvention):
        conv = method_or_convention
        method = cast(AveragingMethod, conv.method)
    else:
        method = AveragingMethod(method_or_convention)
        eff_trim = trim_rule
        conv = AveragingConvention(
            method=method,
            trim_rule=eff_trim,
            median_rule=MedianRule.MIDPOINT if median_rule is None else median_rule,
            geometric_domain_policy=(
                GeometricDomainPolicy.STRICTLY_POSITIVE
                if geometric_domain_policy is None
                else geometric_domain_policy
            ),
            rounding_mode=rounding_mode,
            decimal_places=decimal_places,
        )

    all_obs = tuple(observations)
    if not all(isinstance(item, AveragingObservation) for item in all_obs):
        raise TypeError("observations must contain AveragingObservation instances")

    eligible: list[AveragingObservation] = []
    for obs in all_obs:
        if not obs.eligible:
            continue
        if conv.window is not None:
            if obs.observation_date is None:
                if conv.require_window_dates:
                    raise ValueError(
                        "observation_date is required when require_window_dates=True"
                    )
            elif not conv.window.contains(obs.observation_date):
                continue
        eligible.append(obs)

    if not eligible:
        raise ValueError("No eligible observations available for settlement averaging")

    eff_trim_rule = trim_rule if trim_rule is not None else conv.trim_rule
    eff_median_rule = (
        MedianRule(median_rule)
        if median_rule is not None
        else cast(MedianRule, conv.median_rule)
    )
    eff_geo_policy = (
        GeometricDomainPolicy(geometric_domain_policy)
        if geometric_domain_policy is not None
        else cast(GeometricDomainPolicy, conv.geometric_domain_policy)
    )
    eff_rounding = rounding_mode if rounding_mode is not None else conv.rounding_mode
    eff_places = decimal_places if decimal_places is not None else conv.decimal_places

    merged_params: dict[str, object] = dict(conv.parameters)
    if parameters is not None:
        if not isinstance(parameters, Mapping):
            raise TypeError("parameters must be a mapping")
        merged_params.update(parameters)
    frozen_params = _freeze(merged_params)

    prices = [obs.price for obs in eligible]
    used_count = len(eligible)
    total_weight: Decimal | None = None
    metadata: dict[str, object] = {}

    if method is AveragingMethod.ARITHMETIC_MEAN:
        unrounded = arithmetic_mean(prices)
    elif method is AveragingMethod.QUANTITY_WEIGHTED_MEAN:
        if any(obs.quantity is None for obs in eligible):
            raise ValueError("quantity_weighted_mean requires quantity on every eligible observation")
        unrounded, total_weight = _weighted_ratio(
            prices,
            [cast(Decimal, obs.quantity) for obs in eligible],
            weight_name="quantity",
        )
    elif method is AveragingMethod.VOLUME_WEIGHTED_MEAN:
        if any(obs.volume is None for obs in eligible):
            raise ValueError("volume_weighted_mean requires volume on every eligible observation")
        unrounded, total_weight = _weighted_ratio(
            prices,
            [cast(Decimal, obs.volume) for obs in eligible],
            weight_name="volume",
        )
    elif method is AveragingMethod.TIME_WEIGHTED_MEAN:
        if any(obs.duration is None for obs in eligible):
            raise ValueError("time_weighted_mean requires duration on every eligible observation")
        durs = [cast(timedelta | Decimal | int, obs.duration) for obs in eligible]
        unrounded = time_weighted_mean(prices, durs)
        if isinstance(durs[0], timedelta):
            total_td = sum((cast(timedelta, d) for d in durs), timedelta(0))
            total_weight = Decimal(total_td // timedelta.resolution)
            metadata["duration_unit"] = "microseconds"
        else:
            total_weight = sum((cast(Decimal, d) for d in durs), Decimal(0))
    elif method is AveragingMethod.DELIVERY_HOUR_WEIGHTED_MEAN:
        if any(obs.delivery_hours is None for obs in eligible):
            raise ValueError(
                "delivery_hour_weighted_mean requires delivery_hours on every eligible observation"
            )
        unrounded, total_weight = _weighted_ratio(
            prices,
            [cast(Decimal, obs.delivery_hours) for obs in eligible],
            weight_name="delivery_hours",
        )
    elif method is AveragingMethod.GEOMETRIC_MEAN:
        unrounded = geometric_mean(prices, domain_policy=eff_geo_policy)
        metadata["geometric_domain_policy"] = eff_geo_policy.value
    elif method is AveragingMethod.MEDIAN:
        unrounded = median_price(prices, rule=eff_median_rule)
        metadata["median_rule"] = eff_median_rule.value
    elif method is AveragingMethod.TRIMMED_MEAN:
        if eff_trim_rule is None:
            raise ValueError("trimmed_mean requires a TrimRule")
        drop_low, drop_high = eff_trim_rule.resolve_counts(len(prices))
        unrounded = trimmed_mean(prices, trim_rule=eff_trim_rule)
        used_count = len(prices) - drop_low - drop_high
        metadata["trimmed_low_count"] = drop_low
        metadata["trimmed_high_count"] = drop_high
    elif method is AveragingMethod.CUSTOM_AGGREGATION:
        if custom_aggregator is None:
            raise ValueError("custom_aggregation requires a custom_aggregator callable")
        if not callable(custom_aggregator):
            raise TypeError("custom_aggregator must be callable")
        unrounded = _decimal(custom_aggregator(tuple(eligible), frozen_params), "custom aggregation result")
    else:
        raise ValueError(f"Unsupported averaging method: {method!r}")

    rounded = _round_decimal(unrounded, eff_rounding, eff_places)
    excluded_count = len(all_obs) - used_count

    return AveragingResult(
        price=rounded,
        unrounded_price=unrounded,
        method=method,
        observation_count=used_count,
        total_observations=len(all_obs),
        excluded_count=excluded_count,
        total_weight=total_weight,
        window=conv.window,
        currency=conv.currency,
        price_unit=conv.price_unit,
        benchmark_id=conv.benchmark_id,
        metadata=metadata,
    )

"""Cash settlement reference price resolution and payoff evaluation.

Supports all contractual cash settlement reference methods (single fixings,
averages, VWAP, TWAP, exchange/closing/opening/auction/benchmark prices,
spreads, baskets, custom formulas, and contractually authorised fallbacks).

The basic linear payoff ``C = s * Q * (P_final - P_contract)`` is provided as
one explicit payoff model (:class:`LinearPayoff` and
:func:`linear_cash_settlement_amount`), never assumed for all commodity
derivatives. Non-linear and exotic payoffs plug in through
:class:`CustomCashPayoff`. For futures that have already been marked to market,
variation and final settlement require the last settled reference price rather
than reusing the original trade/contract price.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Literal, TypeAlias, cast

from ...calendar.provenance import freeze_audit_value
from ..enums import RoundingMode
from .enums import SettlementEvent, SettlementMethod
from .types import (
    CashObligation,
    SettlementAdjustment,
    SettlementContext,
    SettlementConvention,
    SettlementPriceRule,
    SettlementResult,
)

__all__ = [
    "BasketComponent",
    "CashFallbackRule",
    "CashPayoffBasis",
    "CashReferenceMethod",
    "CashReferencePrice",
    "CustomCashPayoff",
    "InsufficientObservationsError",
    "LinearPayoff",
    "PositionSide",
    "PriceFormula",
    "PriceObservation",
    "SpreadReference",
    "evaluate_cash_settlement",
    "futures_variation_settlement_amount",
    "linear_cash_settlement_amount",
    "resolve_reference_price",
]

PriceFormula: TypeAlias = Callable[[tuple["PriceObservation", ...], Mapping[str, object]], Decimal]

_CASH_COMPATIBLE_METHODS = frozenset(
    {
        SettlementMethod.CASH,
        SettlementMethod.NET_CASH,
        SettlementMethod.GROSS_CASH,
        SettlementMethod.HYBRID,
    }
)

_VARIATION_EVENTS = frozenset(
    {
        SettlementEvent.DAILY_VARIATION,
        SettlementEvent.INTRADAY_VARIATION,
    }
)


class InsufficientObservationsError(ValueError):
    """Raised when eligible observations are unavailable for reference pricing."""


class CashReferenceMethod(StrEnum):
    """Contractual methodology for determining a cash settlement reference price."""

    SINGLE_FIXING = "single_fixing"
    """One reference price."""

    ARITHMETIC_AVERAGE = "arithmetic_average"
    """Mean of eligible observations."""

    WEIGHTED_AVERAGE = "weighted_average"
    """Contractually weighted observations."""

    VWAP = "vwap"
    """Volume-weighted transaction prices."""

    TWAP = "twap"
    """Time-weighted observations."""

    EXCHANGE_SETTLEMENT = "exchange_settlement"
    """Official supplied settlement price."""

    CLOSING_PRICE = "closing_price"
    """Contract-defined closing observation."""

    OPENING_PRICE = "opening_price"
    """Contract-defined opening observation."""

    BENCHMARK_INDEX = "benchmark_index"
    """External benchmark observation."""

    AUCTION_PRICE = "auction_price"
    """Relevant auction outcome."""

    SPREAD_SETTLEMENT = "spread_settlement"
    """Difference between two references."""

    BASKET_SETTLEMENT = "basket_settlement"
    """Weighted collection of references."""

    FORMULA_SETTLEMENT = "formula_settlement"
    """User-defined contractual formula."""

    FALLBACK_SETTLEMENT = "fallback_settlement"
    """Contractually authorised replacement methodology."""


_SINGLE_OBSERVATION_METHODS = frozenset(
    {
        CashReferenceMethod.SINGLE_FIXING,
        CashReferenceMethod.EXCHANGE_SETTLEMENT,
        CashReferenceMethod.CLOSING_PRICE,
        CashReferenceMethod.OPENING_PRICE,
        CashReferenceMethod.BENCHMARK_INDEX,
        CashReferenceMethod.AUCTION_PRICE,
    }
)


class PositionSide(StrEnum):
    """Directional side of a linear cash-settled position."""

    LONG = "long"
    SHORT = "short"

    @property
    def sign(self) -> Literal[1, -1]:
        """Return ``+1`` for a long position and ``-1`` for a short position."""
        return 1 if self is PositionSide.LONG else -1


class CashPayoffBasis(StrEnum):
    """Baseline reference price basis for a linear cash settlement payoff."""

    INCEPTION = "inception"
    """Full payoff against the original contract price (non-MTM contracts)."""

    VARIATION = "variation"
    """Incremental payoff against the last settled reference price (MTM futures)."""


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
class PriceObservation:
    """Single contractual price observation used in cash reference pricing."""

    price: Decimal
    observation_date: date | None = None
    weight: Decimal | None = None
    volume: Decimal | None = None
    duration: timedelta | Decimal | int | None = None
    source: str | None = None
    eligible: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "price", _decimal(self.price, "price"))
        if self.observation_date is not None:
            _exact_date(self.observation_date, "observation_date")
        if self.weight is not None:
            object.__setattr__(
                self, "weight", _decimal(self.weight, "weight", allow_negative=False)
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
        object.__setattr__(self, "source", _opt_text(self.source, "source"))
        _exact_bool(self.eligible, "eligible")


@dataclass(frozen=True, slots=True)
class SpreadReference:
    """Explicit two-leg reference for spread settlement (``multiplier * (primary - secondary)``)."""

    primary_price: Decimal
    secondary_price: Decimal
    primary_label: str | None = None
    secondary_label: str | None = None
    multiplier: Decimal = Decimal(1)

    def __post_init__(self) -> None:
        object.__setattr__(self, "primary_price", _decimal(self.primary_price, "primary_price"))
        object.__setattr__(
            self, "secondary_price", _decimal(self.secondary_price, "secondary_price")
        )
        object.__setattr__(self, "primary_label", _opt_text(self.primary_label, "primary_label"))
        object.__setattr__(
            self, "secondary_label", _opt_text(self.secondary_label, "secondary_label")
        )
        object.__setattr__(
            self, "multiplier", _decimal(self.multiplier, "multiplier", allow_zero=False)
        )


@dataclass(frozen=True, slots=True)
class BasketComponent:
    """One weighted reference leg in a basket cash settlement."""

    reference_id: str
    price: Decimal
    weight: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "reference_id", _text(self.reference_id, "reference_id"))
        object.__setattr__(self, "price", _decimal(self.price, "price"))
        object.__setattr__(self, "weight", _decimal(self.weight, "weight"))


@dataclass(frozen=True, slots=True)
class CashFallbackRule:
    """Contractually authorised fallback methodology when primary reference pricing is unavailable."""

    fallback_method: CashReferenceMethod | str
    reason: str
    observations: Iterable[PriceObservation] = ()
    spread: SpreadReference | None = None
    components: Iterable[BasketComponent] = ()
    formula: PriceFormula | None = None
    normalize_basket_weights: bool = False
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        method = CashReferenceMethod(self.fallback_method)
        if method is CashReferenceMethod.FALLBACK_SETTLEMENT:
            raise ValueError("fallback_method must be a concrete CashReferenceMethod")
        object.__setattr__(self, "fallback_method", method)
        object.__setattr__(self, "reason", _text(self.reason, "reason"))
        obs = tuple(self.observations)
        if not all(isinstance(item, PriceObservation) for item in obs):
            raise TypeError("observations must contain PriceObservation instances")
        object.__setattr__(self, "observations", obs)
        if self.spread is not None and not isinstance(self.spread, SpreadReference):
            raise TypeError("spread must be a SpreadReference")
        comps = tuple(self.components)
        if not all(isinstance(item, BasketComponent) for item in comps):
            raise TypeError("components must contain BasketComponent instances")
        object.__setattr__(self, "components", comps)
        if self.formula is not None and not callable(self.formula):
            raise TypeError("formula must be callable")
        _exact_bool(self.normalize_basket_weights, "normalize_basket_weights")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class CashReferencePrice:
    """Resolved contractual reference price with provenance metadata."""

    price: Decimal
    method: CashReferenceMethod
    requested_method: CashReferenceMethod
    observation_count: int
    used_fallback: bool = False
    unrounded_price: Decimal | None = None
    currency: str | None = None
    price_unit: str | None = None
    benchmark_id: str | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "price", _decimal(self.price, "price"))
        object.__setattr__(self, "method", CashReferenceMethod(self.method))
        object.__setattr__(self, "requested_method", CashReferenceMethod(self.requested_method))
        _exact_int(self.observation_count, "observation_count", allow_negative=False)
        _exact_bool(self.used_fallback, "used_fallback")
        if self.unrounded_price is not None:
            object.__setattr__(
                self, "unrounded_price", _decimal(self.unrounded_price, "unrounded_price")
            )
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _opt_text(self.price_unit, "price_unit"))
        object.__setattr__(self, "benchmark_id", _opt_text(self.benchmark_id, "benchmark_id"))
        object.__setattr__(self, "metadata", _freeze(self.metadata))


def _resolve_concrete_price(
    method: CashReferenceMethod,
    *,
    observations: Sequence[PriceObservation],
    spread: SpreadReference | None,
    components: Sequence[BasketComponent],
    formula: PriceFormula | None,
    normalize_basket_weights: bool,
    parameters: Mapping[str, object],
) -> tuple[Decimal, int]:
    if not all(isinstance(item, PriceObservation) for item in observations):
        raise TypeError("observations must contain PriceObservation instances")
    eligible = tuple(item for item in observations if item.eligible)

    if method in _SINGLE_OBSERVATION_METHODS:
        if not eligible:
            raise InsufficientObservationsError(
                f"{method.value} requires exactly one eligible price observation"
            )
        if len(eligible) != 1:
            raise ValueError(
                f"{method.value} requires exactly one eligible price observation, got {len(eligible)}"
            )
        return eligible[0].price, 1

    if method is CashReferenceMethod.ARITHMETIC_AVERAGE:
        if not eligible:
            raise InsufficientObservationsError(
                "arithmetic_average requires at least one eligible observation"
            )
        total = sum((obs.price for obs in eligible), Decimal(0))
        return total / Decimal(len(eligible)), len(eligible)

    if method is CashReferenceMethod.WEIGHTED_AVERAGE:
        if not eligible:
            raise InsufficientObservationsError(
                "weighted_average requires at least one eligible observation"
            )
        if any(obs.weight is None for obs in eligible):
            raise ValueError("weighted_average requires weight on every eligible observation")
        total_weight = sum((obs.weight for obs in eligible if obs.weight is not None), Decimal(0))
        if total_weight <= 0:
            raise ValueError("weighted_average total weight must be positive")
        weighted_sum = sum(
            (obs.price * obs.weight for obs in eligible if obs.weight is not None),
            Decimal(0),
        )
        return weighted_sum / total_weight, len(eligible)

    if method is CashReferenceMethod.VWAP:
        if not eligible:
            raise InsufficientObservationsError("vwap requires at least one eligible observation")
        if any(obs.volume is None for obs in eligible):
            raise ValueError("vwap requires volume on every eligible observation")
        total_volume = sum((obs.volume for obs in eligible if obs.volume is not None), Decimal(0))
        if total_volume <= 0:
            raise ValueError("vwap total volume must be positive")
        value_sum = sum(
            (obs.price * obs.volume for obs in eligible if obs.volume is not None),
            Decimal(0),
        )
        return value_sum / total_volume, len(eligible)

    if method is CashReferenceMethod.TWAP:
        if not eligible:
            raise InsufficientObservationsError("twap requires at least one eligible observation")
        if any(obs.duration is None for obs in eligible):
            raise ValueError("twap requires duration on every eligible observation")
        is_td = [isinstance(obs.duration, timedelta) for obs in eligible]
        if any(is_td) and not all(is_td):
            raise TypeError("twap cannot mix timedelta and numeric durations")
        durations: list[Decimal] = []
        for obs in eligible:
            if isinstance(obs.duration, timedelta):
                durations.append(Decimal(obs.duration // timedelta.resolution))
            else:
                assert isinstance(obs.duration, Decimal)
                durations.append(obs.duration)
        total_duration = sum(durations, Decimal(0))
        if total_duration <= 0:
            raise ValueError("twap total duration must be positive")
        weighted_sum = sum(
            (obs.price * dur for obs, dur in zip(eligible, durations, strict=True)),
            Decimal(0),
        )
        return weighted_sum / total_duration, len(eligible)

    if method is CashReferenceMethod.SPREAD_SETTLEMENT:
        if spread is None:
            raise InsufficientObservationsError("spread_settlement requires a SpreadReference")
        if not isinstance(spread, SpreadReference):
            raise TypeError("spread must be a SpreadReference")
        return spread.multiplier * (spread.primary_price - spread.secondary_price), 2

    if method is CashReferenceMethod.BASKET_SETTLEMENT:
        if not all(isinstance(item, BasketComponent) for item in components):
            raise TypeError("components must contain BasketComponent instances")
        if not components:
            raise InsufficientObservationsError(
                "basket_settlement requires at least one BasketComponent"
            )
        weighted_sum = sum((comp.price * comp.weight for comp in components), Decimal(0))
        if normalize_basket_weights:
            total_weight = sum((comp.weight for comp in components), Decimal(0))
            if total_weight == 0:
                raise ValueError("basket_settlement total weight cannot be zero when normalizing")
            return weighted_sum / total_weight, len(components)
        return weighted_sum, len(components)

    if method is CashReferenceMethod.FORMULA_SETTLEMENT:
        if formula is None:
            raise InsufficientObservationsError("formula_settlement requires a formula callable")
        if not callable(formula):
            raise TypeError("formula must be callable")
        raw = formula(eligible, parameters)
        return _decimal(raw, "formula result"), len(eligible)

    raise ValueError(f"Unsupported concrete reference method: {method!r}")


def resolve_reference_price(
    method: CashReferenceMethod | str | None = None,
    *,
    observations: Iterable[PriceObservation] = (),
    spread: SpreadReference | None = None,
    components: Iterable[BasketComponent] = (),
    formula: PriceFormula | None = None,
    normalize_basket_weights: bool = False,
    fallback: CashFallbackRule | None = None,
    price_rule: SettlementPriceRule | None = None,
    rounding_mode: RoundingMode | str | None = None,
    decimal_places: int | None = None,
    currency: str | None = None,
    price_unit: str | None = None,
    benchmark_id: str | None = None,
    parameters: Mapping[str, object] | None = None,
) -> CashReferencePrice:
    """Resolve a contractual cash settlement reference price for any supported method.

    When ``fallback`` is supplied and the primary method has insufficient
    observations (or when ``method`` is :attr:`CashReferenceMethod.FALLBACK_SETTLEMENT`),
    the contractually authorised fallback methodology is invoked and recorded
    in the returned :class:`CashReferencePrice`.
    """
    if price_rule is not None and not isinstance(price_rule, SettlementPriceRule):
        raise TypeError("price_rule must be a SettlementPriceRule")
    if fallback is not None and not isinstance(fallback, CashFallbackRule):
        raise TypeError("fallback must be a CashFallbackRule")
    _exact_bool(normalize_basket_weights, "normalize_basket_weights")

    if method is None:
        if price_rule is None:
            raise ValueError("Either method or price_rule must be provided")
        requested = CashReferenceMethod(price_rule.rule_type)
    else:
        requested = CashReferenceMethod(method)
        if (
            price_rule is not None
            and requested is not CashReferenceMethod.FALLBACK_SETTLEMENT
            and CashReferenceMethod(price_rule.rule_type) is not requested
        ):
            raise ValueError(
                f"method {requested.value!r} conflicts with price_rule.rule_type {price_rule.rule_type!r}"
            )

    obs_tuple = tuple(observations)
    comp_tuple = tuple(components)
    merged_params: dict[str, object] = {}
    if price_rule is not None:
        merged_params.update(price_rule.parameters)
    if parameters is not None:
        if not isinstance(parameters, Mapping):
            raise TypeError("parameters must be a mapping")
        merged_params.update(parameters)
    frozen_params = _freeze(merged_params)

    used_fallback = False
    actual_method = requested
    metadata: dict[str, object] = {}

    if requested is CashReferenceMethod.FALLBACK_SETTLEMENT:
        if fallback is None:
            raise ValueError("fallback_settlement requires a CashFallbackRule")
        actual_method = cast(CashReferenceMethod, fallback.fallback_method)
        used_fallback = True
        fb_params = _freeze({**merged_params, **fallback.parameters})
        unrounded, count = _resolve_concrete_price(
            actual_method,
            observations=fallback.observations,
            spread=fallback.spread,
            components=fallback.components,
            formula=fallback.formula,
            normalize_basket_weights=fallback.normalize_basket_weights,
            parameters=fb_params,
        )
        metadata["fallback_reason"] = fallback.reason
    else:
        try:
            unrounded, count = _resolve_concrete_price(
                requested,
                observations=obs_tuple,
                spread=spread,
                components=comp_tuple,
                formula=formula,
                normalize_basket_weights=normalize_basket_weights,
                parameters=frozen_params,
            )
        except InsufficientObservationsError:
            if fallback is None:
                raise
            actual_method = cast(CashReferenceMethod, fallback.fallback_method)
            used_fallback = True
            fb_params = _freeze({**merged_params, **fallback.parameters})
            unrounded, count = _resolve_concrete_price(
                actual_method,
                observations=fallback.observations,
                spread=fallback.spread,
                components=fallback.components,
                formula=fallback.formula,
                normalize_basket_weights=fallback.normalize_basket_weights,
                parameters=fb_params,
            )
            metadata["fallback_reason"] = fallback.reason

    eff_rounding = rounding_mode if rounding_mode is not None else (
        price_rule.rounding_mode if price_rule is not None else None
    )
    eff_places = decimal_places if decimal_places is not None else (
        price_rule.decimal_places if price_rule is not None else None
    )
    rounded = _round_decimal(unrounded, eff_rounding, eff_places)

    return CashReferencePrice(
        price=rounded,
        method=actual_method,
        requested_method=requested,
        observation_count=count,
        used_fallback=used_fallback,
        unrounded_price=unrounded,
        currency=currency if currency is not None else (price_rule.currency if price_rule else None),
        price_unit=(
            price_unit if price_unit is not None else (price_rule.price_unit if price_rule else None)
        ),
        benchmark_id=(
            benchmark_id
            if benchmark_id is not None
            else (price_rule.benchmark_id if price_rule else None)
        ),
        metadata=metadata,
    )


def linear_cash_settlement_amount(
    side: PositionSide | str,
    quantity: Decimal | int,
    final_price: Decimal | int,
    contract_price: Decimal | int,
    *,
    rounding_mode: RoundingMode | str | None = None,
    decimal_places: int | None = None,
) -> Decimal:
    """Compute the signed linear cash settlement payoff ``C = s * Q * (P_final - P_contract)``.

    ``s = +1`` for :attr:`PositionSide.LONG` and ``s = -1`` for
    :attr:`PositionSide.SHORT`. A positive result is receivable by the position
    holder; a negative result is payable by the position holder.

    This applies strictly to linear cash-settled positions; do not assume every
    commodity derivative uses this payoff structure.
    """
    position_side = PositionSide(side)
    qty = _decimal(quantity, "quantity", allow_negative=False)
    p_final = _decimal(final_price, "final_price")
    p_contract = _decimal(contract_price, "contract_price")
    raw = Decimal(position_side.sign) * qty * (p_final - p_contract)
    return _round_decimal(raw, rounding_mode, decimal_places)


def futures_variation_settlement_amount(
    side: PositionSide | str,
    quantity: Decimal | int,
    settlement_price: Decimal | int,
    last_settled_price: Decimal | int,
    *,
    rounding_mode: RoundingMode | str | None = None,
    decimal_places: int | None = None,
) -> Decimal:
    """Compute signed incremental variation settlement for a marked-to-market future.

    Uses ``last_settled_price`` (the prior daily/intraday settlement price, or
    entry price for a new position not yet settled) rather than the original
    inception contract price, avoiding double payment of previously settled P&L.
    """
    return linear_cash_settlement_amount(
        side=side,
        quantity=quantity,
        final_price=settlement_price,
        contract_price=last_settled_price,
        rounding_mode=rounding_mode,
        decimal_places=decimal_places,
    )


@dataclass(frozen=True, slots=True)
class LinearPayoff:
    """Linear cash payoff specification with explicit MTM baseline enforcement.

    When ``is_marked_to_market`` is ``True`` (e.g. exchange-cleared futures),
    ``last_settled_price`` is mandatory and is always used as the baseline so
    final variation settlement never re-pays inception-to-expiry P&L.
    """

    side: PositionSide | str
    quantity: Decimal
    contract_price: Decimal | None = None
    last_settled_price: Decimal | None = None
    is_marked_to_market: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "side", PositionSide(self.side))
        object.__setattr__(self, "quantity", _decimal(self.quantity, "quantity", allow_negative=False))
        if self.contract_price is not None:
            object.__setattr__(
                self, "contract_price", _decimal(self.contract_price, "contract_price")
            )
        if self.last_settled_price is not None:
            object.__setattr__(
                self,
                "last_settled_price",
                _decimal(self.last_settled_price, "last_settled_price"),
            )
        _exact_bool(self.is_marked_to_market, "is_marked_to_market")
        if self.is_marked_to_market:
            if self.last_settled_price is None:
                raise ValueError(
                    "Marked-to-market positions require last_settled_price to avoid "
                    "re-paying inception-to-expiry P&L"
                )
        elif self.contract_price is None:
            raise ValueError("Non-MTM linear positions require contract_price")

    @property
    def basis(self) -> CashPayoffBasis:
        return CashPayoffBasis.VARIATION if self.is_marked_to_market else CashPayoffBasis.INCEPTION

    def evaluate(
        self,
        reference_price: CashReferencePrice,
        *,
        event: SettlementEvent,
    ) -> Decimal:
        """Compute the unrounded signed linear payoff against ``reference_price``."""
        if not isinstance(reference_price, CashReferencePrice):
            raise TypeError("reference_price must be a CashReferencePrice")
        if self.is_marked_to_market or event in _VARIATION_EVENTS:
            if self.last_settled_price is None:
                raise ValueError(
                    f"{event.value} requires last_settled_price rather than contract_price"
                )
            return futures_variation_settlement_amount(
                side=self.side,
                quantity=self.quantity,
                settlement_price=reference_price.price,
                last_settled_price=self.last_settled_price,
            )
        assert self.contract_price is not None
        return linear_cash_settlement_amount(
            side=self.side,
            quantity=self.quantity,
            final_price=reference_price.price,
            contract_price=self.contract_price,
        )


@dataclass(frozen=True, slots=True)
class CustomCashPayoff:
    """Explicit contractual payoff callback for non-linear or structured cash derivatives."""

    calculator: Callable[[CashReferencePrice, SettlementContext | None], Decimal]
    label: str = "custom"

    def __post_init__(self) -> None:
        if not callable(self.calculator):
            raise TypeError("calculator must be callable")
        object.__setattr__(self, "label", _text(self.label, "label"))

    def evaluate(
        self,
        reference_price: CashReferencePrice,
        *,
        context: SettlementContext | None = None,
    ) -> Decimal:
        if not isinstance(reference_price, CashReferencePrice):
            raise TypeError("reference_price must be a CashReferencePrice")
        raw = self.calculator(reference_price, context)
        return _decimal(raw, "custom payoff amount")


def evaluate_cash_settlement(
    convention: SettlementConvention,
    *,
    contract_id: str,
    holder_id: str,
    counterparty_id: str,
    settlement_date: date,
    reference_price: CashReferencePrice,
    payoff: LinearPayoff | CustomCashPayoff,
    currency: str | None = None,
    event: SettlementEvent | str | None = None,
    obligation_id: str | None = None,
    context: SettlementContext | None = None,
    adjustments: Iterable[SettlementAdjustment] = (),
    is_provisional: bool = False,
    emit_zero_obligation: bool = False,
) -> SettlementResult:
    """Evaluate a cash settlement convention and emit typed :class:`CashObligation` records."""
    if not isinstance(convention, SettlementConvention):
        raise TypeError("convention must be a SettlementConvention")
    if convention.method not in _CASH_COMPATIBLE_METHODS:
        raise ValueError(
            f"SettlementConvention method {convention.method.value!r} does not support cash settlement"
        )
    if not isinstance(reference_price, CashReferencePrice):
        raise TypeError("reference_price must be a CashReferencePrice")
    if not isinstance(payoff, (LinearPayoff, CustomCashPayoff)):
        raise TypeError("payoff must be a LinearPayoff or CustomCashPayoff")
    if context is not None and not isinstance(context, SettlementContext):
        raise TypeError("context must be a SettlementContext")
    _exact_bool(is_provisional, "is_provisional")
    _exact_bool(emit_zero_obligation, "emit_zero_obligation")
    if is_provisional and not convention.allow_provisional:
        raise ValueError("Convention does not permit provisional settlement")

    contract = _text(contract_id, "contract_id")
    holder = _text(holder_id, "holder_id")
    counterparty = _text(counterparty_id, "counterparty_id")
    due = _exact_date(settlement_date, "settlement_date")
    resolved_event = convention.event if event is None else SettlementEvent(event)

    resolved_currency = (
        _opt_text(currency, "currency")
        or (convention.currency_rule.settlement_currency if convention.currency_rule else None)
        or reference_price.currency
        or (context.currency if context is not None else None)
    )
    if resolved_currency is None:
        raise ValueError("Settlement currency must be supplied or configured on the convention")

    if isinstance(payoff, LinearPayoff):
        base_amount = payoff.evaluate(reference_price, event=resolved_event)
        payoff_type = "linear"
        payoff_basis: str | None = payoff.basis.value
    else:
        base_amount = payoff.evaluate(reference_price, context=context)
        payoff_type = payoff.label
        payoff_basis = None

    adjustment_tuple = tuple(adjustments)
    adjustment_total = Decimal(0)
    for adj in adjustment_tuple:
        if not isinstance(adj, SettlementAdjustment):
            raise TypeError("adjustments must contain SettlementAdjustment instances")
        if adj.amount is None or adj.currency is None:
            raise ValueError("Cash settlement adjustments must carry a monetary amount and currency")
        if adj.currency != resolved_currency:
            raise ValueError(
                f"Adjustment currency {adj.currency!r} does not match settlement currency "
                f"{resolved_currency!r}"
            )
        adjustment_total += adj.amount

    unrounded_total = base_amount + adjustment_total
    if convention.currency_rule is not None:
        signed_total = _round_decimal(
            unrounded_total,
            convention.currency_rule.rounding_mode,
            convention.currency_rule.decimal_places,
        )
    else:
        signed_total = unrounded_total

    obligations: tuple[CashObligation, ...]
    if signed_total == 0 and not emit_zero_obligation:
        obligations = ()
    else:
        ob_id = (
            _text(obligation_id, "obligation_id")
            if obligation_id is not None
            else f"{contract}:{resolved_event.value}:{due.isoformat()}:cash"
        )
        if signed_total >= 0:
            payer, receiver, magnitude = counterparty, holder, signed_total
        else:
            payer, receiver, magnitude = holder, counterparty, -signed_total
        obligations = (
            CashObligation(
                obligation_id=ob_id,
                contract_id=contract,
                payer_id=payer,
                receiver_id=receiver,
                due_date=due,
                convention_id=convention.convention_id,
                reference_version=convention.version,
                amount=magnitude,
                currency=resolved_currency,
            ),
        )

    metadata: dict[str, object] = {
        "reference_price": reference_price.price,
        "reference_method": reference_price.method.value,
        "requested_reference_method": reference_price.requested_method.value,
        "used_fallback": reference_price.used_fallback,
        "observation_count": reference_price.observation_count,
        "payoff_type": payoff_type,
        "base_amount": base_amount,
        "adjustment_total": adjustment_total,
        "signed_amount": signed_total,
    }
    if reference_price.unrounded_price is not None:
        metadata["unrounded_reference_price"] = reference_price.unrounded_price
    if payoff_basis is not None:
        metadata["payoff_basis"] = payoff_basis
    if "fallback_reason" in reference_price.metadata:
        metadata["fallback_reason"] = reference_price.metadata["fallback_reason"]

    return SettlementResult(
        convention_id=convention.convention_id,
        reference_version=convention.version,
        event=resolved_event,
        method=convention.method,
        settlement_date=due,
        obligations=obligations,
        adjustments=adjustment_tuple,
        is_provisional=is_provisional,
        settlement_period=context.settlement_period if context is not None else None,
        metadata=metadata,
    )

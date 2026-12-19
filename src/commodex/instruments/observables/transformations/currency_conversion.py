"""Currency conversion transformation preserving explicit FX rate assumptions (Section 32.1)."""

from __future__ import annotations

from decimal import Decimal

from ..enums import ObservationOrigin
from .base import BaseTransformation
from .types import (
    TransformableObservation,
    TransformationKind,
    TransformationProvenance,
    _normalize_currency,
    _positive_decimal,
)

__all__ = (
    "CurrencyConversionTransformation",
    "convert_observation_currency",
)


def _split_pair(pair: str) -> tuple[str, str]:
    clean = pair.strip().upper().replace("-", "/")
    if "/" in clean:
        base, quote = clean.split("/", 1)
    elif len(clean) == 6:
        base, quote = clean[:3], clean[3:]
    else:
        raise ValueError(f"FX pair must be 'BASE/QUOTE' or 6-letter 'BASEQUOTE' (got {pair!r})")
    b = _normalize_currency(base, "base_currency")
    q = _normalize_currency(quote, "quote_currency")
    assert b is not None and q is not None
    return (b, q)


def _rewrite_unit_currency(unit: str, old_ccy: str, new_ccy: str) -> str:
    parts = unit.strip().split("/")
    if len(parts) == 2 and parts[0].strip().upper() == old_ccy:
        return f"{new_ccy}/{parts[1].strip()}"
    if unit.strip().upper() == old_ccy:
        return new_ccy
    return unit


def convert_observation_currency(
    obs: TransformableObservation,
    *,
    target_currency: str,
    fx_rate: Decimal | int | str,
    fx_pair: str,
    fx_observation_reference: str | None = None,
    output_id: str | None = None,
) -> TransformableObservation:
    """Convert monetary/price observation currency (e.g. ``EUR/MWh -> GBP/MWh``) using an explicit FX rate."""
    if not isinstance(obs, TransformableObservation):
        raise TypeError("obs must be a TransformableObservation")
    src_ccy = obs.currency
    if src_ccy is None:
        # Try inferring from unit prefix like EUR/MWh
        parts = obs.unit.strip().split("/")
        if len(parts) >= 1 and len(parts[0].strip()) == 3 and parts[0].strip().isalpha():
            src_ccy = parts[0].strip().upper()
        else:
            raise ValueError(f"Cannot convert currency for observation {obs.observation_id!r} without currency")

    dst_ccy = _normalize_currency(target_currency, "target_currency")
    assert dst_ccy is not None
    rate = _positive_decimal(fx_rate, "fx_rate")
    base_ccy, quote_ccy = _split_pair(fx_pair)

    if src_ccy == dst_ccy:
        new_value = obs.value
        direction = "identity"
    elif (base_ccy, quote_ccy) == (src_ccy, dst_ccy):
        new_value = obs.value * rate
        direction = "multiply"
    elif (base_ccy, quote_ccy) == (dst_ccy, src_ccy):
        new_value = obs.value / rate
        direction = "divide"
    else:
        raise ValueError(
            f"FX pair {base_ccy}/{quote_ccy} does not connect source currency {src_ccy} to target {dst_ccy}"
        )

    new_unit = _rewrite_unit_currency(obs.unit, src_ccy, dst_ccy)
    prov = TransformationProvenance(
        transformation_kind=TransformationKind.CURRENCY_CONVERSION,
        source_observation_ids=(obs.observation_id,),
        source_observations=(obs,),
        assumptions={
            "source_currency": src_ccy,
            "target_currency": dst_ccy,
            "fx_pair": f"{base_ccy}/{quote_ccy}",
            "fx_rate": str(rate),
            "direction": direction,
            "fx_observation_reference": fx_observation_reference,
        },
        core_engine_used="observables.transformations.currency_conversion",
        prior_steps=(obs.provenance,) if obs.provenance is not None else (),
    )
    return TransformableObservation(
        observation_id=output_id or f"{obs.observation_id}__ccy_{dst_ccy}",
        value=new_value,
        unit=new_unit,
        currency=dst_ccy,
        timestamp=obs.timestamp,
        observation_date=obs.observation_date,
        interval=obs.interval,
        is_rate=obs.is_rate,
        is_additive=obs.is_additive,
        origin=ObservationOrigin.CALCULATED,
        status=obs.status,
        provenance=prov,
    )


class CurrencyConversionTransformation(BaseTransformation):
    """Composable unary currency conversion transformation."""

    def __init__(
        self,
        *,
        target_currency: str,
        fx_rate: Decimal | int | str,
        fx_pair: str,
        fx_observation_reference: str | None = None,
        name: str | None = None,
    ) -> None:
        self._target_currency = target_currency
        self._fx_rate = fx_rate
        self._fx_pair = fx_pair
        self._fx_ref = fx_observation_reference
        self._name = name or f"currency_conversion:{target_currency}"

    @property
    def name(self) -> str:
        return self._name

    @property
    def kind(self) -> TransformationKind:
        return TransformationKind.CURRENCY_CONVERSION

    def apply(self, obs: TransformableObservation, *, output_id: str | None = None) -> TransformableObservation:
        return convert_observation_currency(
            obs,
            target_currency=self._target_currency,
            fx_rate=self._fx_rate,
            fx_pair=self._fx_pair,
            fx_observation_reference=self._fx_ref,
            output_id=output_id,
        )

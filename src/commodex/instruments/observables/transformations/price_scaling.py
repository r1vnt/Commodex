"""Price scaling and minor-to-major currency quotation transformations (e.g. USc/bu -> USD/bu) (Section 32.1)."""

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
    "PriceScalingTransformation",
    "scale_price_observation",
    "convert_minor_to_major_price",
)


def scale_price_observation(
    obs: TransformableObservation,
    *,
    scale_factor: Decimal | int | str,
    target_unit: str,
    target_currency: str | None = None,
    scaling_reason: str = "explicit_price_scaling",
    output_id: str | None = None,
) -> TransformableObservation:
    """Multiply a price observation by an explicit positive ``scale_factor`` with full provenance."""
    if not isinstance(obs, TransformableObservation):
        raise TypeError("obs must be a TransformableObservation")
    factor = _positive_decimal(scale_factor, "scale_factor")
    dst_ccy = _normalize_currency(target_currency, "target_currency") if target_currency is not None else obs.currency
    prov = TransformationProvenance(
        transformation_kind=TransformationKind.PRICE_SCALING,
        source_observation_ids=(obs.observation_id,),
        source_observations=(obs,),
        assumptions={
            "source_unit": obs.unit,
            "target_unit": target_unit,
            "scale_factor": str(factor),
            "scaling_reason": scaling_reason,
        },
        core_engine_used="observables.transformations.price_scaling",
        prior_steps=(obs.provenance,) if obs.provenance is not None else (),
    )
    return TransformableObservation(
        observation_id=output_id or f"{obs.observation_id}__scaled",
        value=obs.value * factor,
        unit=target_unit,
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


def convert_minor_to_major_price(
    obs: TransformableObservation,
    *,
    major_currency: str,
    target_unit: str,
    minor_units_per_major: Decimal | int | str = Decimal("100"),
    output_id: str | None = None,
) -> TransformableObservation:
    """Convert minor-currency quotation (e.g. US cents/bushel, GB pence/therm) to major currency."""
    divisor = _positive_decimal(minor_units_per_major, "minor_units_per_major")
    return scale_price_observation(
        obs,
        scale_factor=Decimal("1") / divisor,
        target_unit=target_unit,
        target_currency=major_currency,
        scaling_reason=f"minor_to_major_currency_div_{divisor}",
        output_id=output_id,
    )


class PriceScalingTransformation(BaseTransformation):
    """Composable unary price-scaling transformation."""

    def __init__(
        self,
        *,
        scale_factor: Decimal | int | str,
        target_unit: str,
        target_currency: str | None = None,
        scaling_reason: str = "explicit_price_scaling",
        name: str | None = None,
    ) -> None:
        self._scale_factor = scale_factor
        self._target_unit = target_unit
        self._target_currency = target_currency
        self._reason = scaling_reason
        self._name = name or f"price_scaling:{target_unit}"

    @property
    def name(self) -> str:
        return self._name

    @property
    def kind(self) -> TransformationKind:
        return TransformationKind.PRICE_SCALING

    def apply(self, obs: TransformableObservation, *, output_id: str | None = None) -> TransformableObservation:
        return scale_price_observation(
            obs,
            scale_factor=self._scale_factor,
            target_unit=self._target_unit,
            target_currency=self._target_currency,
            scaling_reason=self._reason,
            output_id=output_id,
        )

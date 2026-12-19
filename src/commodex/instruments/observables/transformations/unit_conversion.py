"""Unit conversion transformation wrapping Core Units (both quantities and price-per-unit quotes) (Section 32.1)."""

from __future__ import annotations

from decimal import Decimal

from ....core.units.conversions import convert as core_convert_units
from ....core.units.types import Quantity
from ..enums import ObservationOrigin
from .base import BaseTransformation
from .types import (
    TransformableObservation,
    TransformationKind,
    TransformationProvenance,
)

__all__ = (
    "UnitConversionTransformation",
    "convert_observation_unit",
)

_ONE = Decimal("1")


def _parse_price_unit(unit: str) -> tuple[str, str] | None:
    """If ``unit`` is of the form ``<CCY>/<physical_unit>`` (e.g. ``USD/t``), return ``(ccy, physical_unit)``."""
    parts = unit.strip().split("/")
    if len(parts) == 2 and len(parts[0].strip()) == 3 and parts[0].strip().isalpha() and parts[1].strip():
        return (parts[0].strip().upper(), parts[1].strip())
    return None


def _core_factor(src_unit: str, dst_unit: str) -> Decimal:
    q = core_convert_units(Quantity(_ONE, src_unit), dst_unit)
    return q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))


def convert_observation_unit(
    obs: TransformableObservation,
    *,
    target_unit: str,
    output_id: str | None = None,
) -> TransformableObservation:
    """Convert physical quantity units (e.g. ``t -> kg``) or price-per-unit denominators (e.g. ``USD/t -> USD/kg``)."""
    if not isinstance(obs, TransformableObservation):
        raise TypeError("obs must be a TransformableObservation")

    src_price = _parse_price_unit(obs.unit)
    dst_price = _parse_price_unit(target_unit)

    if src_price is not None and dst_price is not None:
        src_ccy, src_phys = src_price
        dst_ccy, dst_phys = dst_price
        if src_ccy != dst_ccy:
            raise ValueError(
                f"Unit conversion cannot silently change currency ({src_ccy} -> {dst_ccy}); "
                "use currency_conversion explicitly"
            )
        # Price per denominator unit scales inversely: e.g. 1000 USD/t / (1000 kg/t) = 1 USD/kg
        denom_factor = _core_factor(src_phys, dst_phys)
        new_value = obs.value / denom_factor
        assumptions = {
            "source_unit": obs.unit,
            "target_unit": target_unit,
            "denominator_from": src_phys,
            "denominator_to": dst_phys,
            "denominator_factor": str(denom_factor),
            "mode": "inverse_price_denominator",
        }
    elif src_price is None and dst_price is None:
        q = core_convert_units(Quantity(obs.value, obs.unit), target_unit)
        new_value = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))
        assumptions = {
            "source_unit": obs.unit,
            "target_unit": target_unit,
            "mode": "direct_physical_quantity",
        }
    else:
        raise ValueError(f"Cannot convert between price-per-unit {obs.unit!r} and physical unit {target_unit!r}")

    prov = TransformationProvenance(
        transformation_kind=TransformationKind.UNIT_CONVERSION,
        source_observation_ids=(obs.observation_id,),
        source_observations=(obs,),
        assumptions=assumptions,
        core_engine_used="core.units.conversions.convert",
        prior_steps=(obs.provenance,) if obs.provenance is not None else (),
    )
    return TransformableObservation(
        observation_id=output_id or f"{obs.observation_id}__unit_{target_unit.replace('/', '_per_')}",
        value=new_value,
        unit=target_unit,
        currency=obs.currency,
        timestamp=obs.timestamp,
        observation_date=obs.observation_date,
        interval=obs.interval,
        is_rate=obs.is_rate,
        is_additive=obs.is_additive,
        origin=ObservationOrigin.CALCULATED,
        status=obs.status,
        provenance=prov,
    )


class UnitConversionTransformation(BaseTransformation):
    """Composable unary transformation converting observation units via Core Units."""

    def __init__(self, target_unit: str, *, name: str | None = None) -> None:
        self._target_unit = target_unit
        self._name = name or f"unit_conversion:{target_unit}"

    @property
    def name(self) -> str:
        return self._name

    @property
    def kind(self) -> TransformationKind:
        return TransformationKind.UNIT_CONVERSION

    def apply(self, obs: TransformableObservation, *, output_id: str | None = None) -> TransformableObservation:
        return convert_observation_unit(obs, target_unit=self._target_unit, output_id=output_id)

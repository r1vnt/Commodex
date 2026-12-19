"""Generic industrial processing margin ``M = sum(y_i * P_out) - sum(x_j * P_in) - C`` (Section 13.4)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from .base import BaseSpreadPayoff, SpreadLegSpec
from .normalisation import LegNormalisationSpec

__all__ = (
    "ProcessingOutputLeg",
    "ProcessingInputLeg",
    "ProcessingSpreadPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ProcessingOutputLeg:
    """Output commodity leg with contractual yield ratio ``y_i > 0``."""

    leg_id: str
    price_key: str
    yield_ratio: Decimal
    normalisation: LegNormalisationSpec | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "leg_id", _text(self.leg_id, "leg_id"))
        object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        y = _exact_decimal(self.yield_ratio, "yield_ratio")
        if y <= Decimal("0"):
            raise ValueError(f"ProcessingOutputLeg.yield_ratio must be > 0 (got {y})")
        object.__setattr__(self, "yield_ratio", y)


@dataclass(frozen=True, slots=True, kw_only=True)
class ProcessingInputLeg:
    """Input feedstock/emissions leg with contractual input requirement ``x_j > 0``."""

    leg_id: str
    price_key: str
    input_ratio: Decimal
    normalisation: LegNormalisationSpec | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "leg_id", _text(self.leg_id, "leg_id"))
        object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        x = _exact_decimal(self.input_ratio, "input_ratio")
        if x <= Decimal("0"):
            raise ValueError(f"ProcessingInputLeg.input_ratio must be > 0 (got {x})")
        object.__setattr__(self, "input_ratio", x)


@dataclass(frozen=True, kw_only=True)
class ProcessingSpreadPayoff(BaseSpreadPayoff):
    """Generic conversion/processing margin ``M = sum(y_i * P_i^out) - sum(x_j * P_j^in) - C`` (Section 13.4)."""

    outputs: tuple[ProcessingOutputLeg, ...]
    inputs: tuple[ProcessingInputLeg, ...]

    def __post_init__(self) -> None:
        outs = tuple(self.outputs)
        ins = tuple(self.inputs)
        if not outs:
            raise ValueError("ProcessingSpreadPayoff requires at least one ProcessingOutputLeg")
        if not ins:
            raise ValueError("ProcessingSpreadPayoff requires at least one ProcessingInputLeg")
        object.__setattr__(self, "outputs", outs)
        object.__setattr__(self, "inputs", ins)
        super().__post_init__()

    def get_legs(self) -> tuple[SpreadLegSpec, ...]:
        out_specs = tuple(
            SpreadLegSpec(
                leg_id=o.leg_id,
                price_key=o.price_key,
                coefficient=o.yield_ratio,
                normalisation=o.normalisation,
                role="output",
            )
            for o in self.outputs
        )
        in_specs = tuple(
            SpreadLegSpec(
                leg_id=i.leg_id,
                price_key=i.price_key,
                coefficient=-i.input_ratio,
                normalisation=i.normalisation,
                role="input",
            )
            for i in self.inputs
        )
        return out_specs + in_specs

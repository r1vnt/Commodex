"""Shared generic input-output base for commodity processing payoffs (Section 22.3).

Supports Refinery, Power generation, Gas processing, Oilseed crushing, Smelting,
Hydrogen production, and Biofuel production without embedding process simulation
or dispatch optimisation.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..linear.base import RoundingConfig, _normalize_ccy, resolve_linear_input, validate_contract_multiplier
from ..primitives.dimensional import validate_unit_string
from ..primitives.types import _exact_decimal
from ..spread.normalisation import LegNormalisationSpec, normalise_leg_price
from ..vanilla.base import OptionPositionSide

__all__ = (
    "ProcessCategory",
    "ProcessStreamSpec",
    "BaseProcessingPayoff",
)


class ProcessCategory(StrEnum):
    """Generic commodity conversion / industrial process families (Section 22.3)."""

    REFINERY = "refinery"
    POWER_GENERATION = "power_generation"
    GAS_PROCESSING = "gas_processing"
    OILSEED_CRUSHING = "oilseed_crushing"
    SMELTING = "smelting"
    HYDROGEN_PRODUCTION = "hydrogen_production"
    BIOFUEL_PRODUCTION = "biofuel_production"
    CUSTOM = "custom"


@dataclass(frozen=True, slots=True, kw_only=True)
class ProcessStreamSpec:
    """Single input feedstock/energy stream or output product stream per unit of plant run quantity."""

    stream_id: str
    commodity_reference: str
    ratio_per_run_unit: Decimal  # Stoichiometric / contractual units per 1 run unit
    unit: str
    price_key: str | None = None
    fixed_price: Decimal | None = None
    normalisation: LegNormalisationSpec | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "stream_id", _text(self.stream_id, "stream_id"))
        object.__setattr__(self, "commodity_reference", _text(self.commodity_reference, "commodity_reference"))
        r = _exact_decimal(self.ratio_per_run_unit, "ratio_per_run_unit")
        if r < Decimal("0"):
            raise ValueError(f"ratio_per_run_unit must be >= 0 (got {r})")
        object.__setattr__(self, "ratio_per_run_unit", r)
        u = _text(self.unit, "unit")
        validate_unit_string(u)
        object.__setattr__(self, "unit", u)
        if self.price_key is not None:
            object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        if self.fixed_price is not None:
            object.__setattr__(self, "fixed_price", _exact_decimal(self.fixed_price, "fixed_price"))
        if self.price_key is None and self.fixed_price is None:
            raise ValueError(f"ProcessStreamSpec {self.stream_id!r} requires price_key or fixed_price")
        if self.normalisation is not None and not isinstance(self.normalisation, LegNormalisationSpec):
            raise TypeError("normalisation must be a LegNormalisationSpec or None")

    def resolve_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...]]:
        raw, ok = resolve_linear_input(context, self.price_key, static_value=self.fixed_price, is_parameter=True)
        if not ok or raw is None:
            return None, (self.price_key or f"{self.stream_id}:price",)
        norm, fx_miss = normalise_leg_price(raw, self.normalisation, context)
        if fx_miss or norm is None:
            return None, fx_miss
        return norm, ()


@dataclass(frozen=True, kw_only=True)
class BaseProcessingPayoff(NonLinearPayoff):
    """Common immutable base for generic input-output commodity processing payoffs."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.PHYSICAL, PayoffCapability.MULTI_ASSET, PayoffCapability.SCALAR}
    )

    currency: str
    run_unit: str  # Unit of externally supplied plant run/throughput quantity (e.g. bbl, t, MWh)
    process_category: ProcessCategory = ProcessCategory.CUSTOM
    run_quantity: Decimal | None = Decimal("1")
    run_quantity_key: str | None = None
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        ru = _text(self.run_unit, "run_unit")
        validate_unit_string(ru)
        object.__setattr__(self, "run_unit", ru)
        pc = (
            self.process_category
            if isinstance(self.process_category, ProcessCategory)
            else ProcessCategory(str(self.process_category))
        )
        object.__setattr__(self, "process_category", pc)
        if self.run_quantity is not None:
            rq = _exact_decimal(self.run_quantity, "run_quantity")
            if rq < Decimal("0"):
                raise ValueError("run_quantity must be >= 0")
            object.__setattr__(self, "run_quantity", rq)
        if self.run_quantity_key is not None:
            object.__setattr__(self, "run_quantity_key", _text(self.run_quantity_key, "run_quantity_key"))
        if self.run_quantity is None and self.run_quantity_key is None:
            raise ValueError("BaseProcessingPayoff requires run_quantity or run_quantity_key")
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)

    def _resolve_run_quantity(self, context: Any) -> tuple[Decimal | None, tuple[str, ...]]:
        q, ok = resolve_linear_input(
            context,
            self.run_quantity_key,
            static_value=None if self.run_quantity_key is not None else self.run_quantity,
            is_parameter=True,
        )
        if not ok or q is None:
            return None, (self.run_quantity_key or "run_quantity",)
        if q < Decimal("0"):
            raise ValueError(f"run_quantity cannot be negative (got {q})")
        return q, ()

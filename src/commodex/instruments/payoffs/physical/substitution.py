"""Physical grade/location substitution payoff applying approved substitute differentials (Section 18.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ....core.conventions.settlement.differential import (
    DifferentialCategory,
    PriceDifferential,
    apply_differentials,
)
from ...specifications.identifiers import _text
from ..linear.base import resolve_linear_input
from ..primitives.types import _exact_decimal
from .base import BasePhysicalPayoff

__all__ = (
    "SubstituteOptionSpec",
    "PhysicalSubstitutionPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SubstituteOptionSpec:
    """Approved alternative physical grade or location with its contractual price differential."""

    substitute_id: str
    commodity_reference: str
    price_differential: Decimal = Decimal("0")
    category: DifferentialCategory = DifferentialCategory.QUALITY

    def __post_init__(self) -> None:
        object.__setattr__(self, "substitute_id", _text(self.substitute_id, "substitute_id"))
        object.__setattr__(self, "commodity_reference", _text(self.commodity_reference, "commodity_reference"))
        object.__setattr__(
            self, "price_differential", _exact_decimal(self.price_differential, "price_differential")
        )
        cat = self.category if isinstance(self.category, DifferentialCategory) else DifferentialCategory(str(self.category))
        object.__setattr__(self, "category", cat)


@dataclass(frozen=True, kw_only=True)
class PhysicalSubstitutionPayoff(BasePhysicalPayoff):
    """Physical delivery permitting approved grade or location substitution with explicit price differentials."""

    base_price: Decimal | None = None
    price_key: str | None = None
    approved_substitutes: tuple[SubstituteOptionSpec, ...] = ()
    elected_substitute_key: str = "elected_substitute"

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.base_price is not None:
            object.__setattr__(self, "base_price", _exact_decimal(self.base_price, "base_price"))
        if self.price_key is not None:
            object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        if self.base_price is None and self.price_key is None:
            raise ValueError("PhysicalSubstitutionPayoff requires base_price or price_key")
        subs = tuple(self.approved_substitutes)
        seen: set[str] = set()
        for s in subs:
            if not isinstance(s, SubstituteOptionSpec):
                raise TypeError("All approved_substitutes must be SubstituteOptionSpec instances")
            if s.substitute_id in seen:
                raise ValueError(f"Duplicate substitute_id: {s.substitute_id!r}")
            seen.add(s.substitute_id)
        object.__setattr__(self, "approved_substitutes", subs)
        object.__setattr__(self, "elected_substitute_key", _text(self.elected_substitute_key, "elected_substitute_key"))

    def _resolve_elected_substitute(self, context: Any) -> SubstituteOptionSpec | None:
        raw: Any = None
        if isinstance(context, Mapping):
            raw = context.get(self.elected_substitute_key)
        elif context is not None:
            params = getattr(context, "contractual_parameters", None)
            if params is not None:
                raw = params.get(self.elected_substitute_key)
        if raw is None:
            return None
        sub_id = _text(raw, self.elected_substitute_key)
        by_id = {s.substitute_id: s for s in self.approved_substitutes}
        if sub_id not in by_id:
            raise ValueError(
                f"Elected substitute {sub_id!r} is not approved for {self.payoff_id!r} (approved: {sorted(by_id)})"
            )
        return by_id[sub_id]

    def _resolve_unit_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...], tuple[str, ...]]:
        bp, ok = resolve_linear_input(context, self.price_key, static_value=self.base_price, is_parameter=True)
        if not ok or bp is None:
            return None, (self.price_key or "base_price",), ()
        sub = self._resolve_elected_substitute(context)
        if sub is None:
            return bp, (), ("substitution=none",)
        unit = self.price_unit or f"{self.currency}/{self.quantity_unit}"
        res = apply_differentials(
            bp,
            benchmark_unit=unit,
            differentials=(
                PriceDifferential.additive(sub.category, sub.price_differential, unit=unit, name=sub.substitute_id),
            ),
        )
        return (
            res.physical_price,
            (),
            (
                f"substitution={sub.substitute_id}",
                f"substitute_commodity={sub.commodity_reference}",
                f"substitution_differential={format(sub.price_differential.normalize(), 'f')}",
            ),
        )

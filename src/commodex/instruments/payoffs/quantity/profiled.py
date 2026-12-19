"""Profiled / shaped delivery quantity payoff ``Q = sum_i R_i * delta_t_i`` (Section 19.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..linear.base import resolve_linear_input
from ..primitives.dimensional import validate_unit_string
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency
from .base import BaseQuantityPayoff, QuantityBasis, QuantityEvaluation
from .rate_based import compute_rate_quantity

__all__ = (
    "ProfileBlockSpec",
    "ProfiledQuantityPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ProfileBlockSpec:
    """Single shaped delivery block (e.g. peak/off-peak/hourly power block)."""

    block_id: str
    rate_unit: str
    duration_unit: str
    rate: Decimal | None = None
    rate_key: str | None = None
    duration: Decimal | None = None
    duration_key: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "block_id", _text(self.block_id, "block_id"))
        ru = _text(self.rate_unit, "rate_unit")
        du = _text(self.duration_unit, "duration_unit")
        validate_unit_string(ru)
        validate_unit_string(du)
        object.__setattr__(self, "rate_unit", ru)
        object.__setattr__(self, "duration_unit", du)
        if self.rate is not None:
            object.__setattr__(self, "rate", _exact_decimal(self.rate, "rate"))
        if self.rate_key is not None:
            object.__setattr__(self, "rate_key", _text(self.rate_key, "rate_key"))
        if self.rate is None and self.rate_key is None:
            raise ValueError(f"ProfileBlockSpec {self.block_id!r} requires rate or rate_key")
        if self.duration is not None:
            d = _exact_decimal(self.duration, "duration")
            if d < Decimal("0"):
                raise ValueError("duration must be >= 0")
            object.__setattr__(self, "duration", d)
        if self.duration_key is not None:
            object.__setattr__(self, "duration_key", _text(self.duration_key, "duration_key"))
        if self.duration is None and self.duration_key is None:
            raise ValueError(f"ProfileBlockSpec {self.block_id!r} requires duration or duration_key")


@dataclass(frozen=True, kw_only=True)
class ProfiledQuantityPayoff(BaseQuantityPayoff):
    """Shaped multi-block quantity ``Q = sum_i R_i * delta_t_i`` (e.g. shaped baseload/peak power)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.QUANTITY, PayoffCapability.PERIODIC, PayoffCapability.LINEAR}
    )

    blocks: tuple[ProfileBlockSpec, ...]

    def __post_init__(self) -> None:
        super().__post_init__()
        bs = tuple(self.blocks)
        if not bs:
            raise ValueError("ProfiledQuantityPayoff requires at least one ProfileBlockSpec")
        seen: set[str] = set()
        for b in bs:
            if not isinstance(b, ProfileBlockSpec):
                raise TypeError("All blocks must be ProfileBlockSpec instances")
            if b.block_id in seen:
                raise ValueError(f"Duplicate block_id: {b.block_id!r}")
            seen.add(b.block_id)
        object.__setattr__(self, "blocks", bs)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for b in self.blocks:
            if b.rate_key is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{b.block_id}:rate",
                        dependency_kind="observable",
                        target_reference=b.rate_key,
                    )
                )
            if b.duration_key is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{b.block_id}:duration",
                        dependency_kind="parameter",
                        target_reference=b.duration_key,
                    )
                )
        return tuple(deps)

    def resolve_quantity(self, context: Any) -> QuantityEvaluation:
        breakdown: list[tuple[str, Decimal]] = []
        unresolved: list[str] = []
        total = Decimal("0")

        for b in self.blocks:
            r, ok_r = resolve_linear_input(context, b.rate_key, static_value=b.rate, is_parameter=True)
            d, ok_d = resolve_linear_input(context, b.duration_key, static_value=b.duration, is_parameter=True)
            if not ok_r or r is None:
                unresolved.append(b.rate_key or f"{b.block_id}:rate")
                continue
            if not ok_d or d is None:
                unresolved.append(b.duration_key or f"{b.block_id}:duration")
                continue
            q_blk = compute_rate_quantity(r, b.rate_unit, d, b.duration_unit, self.quantity_unit)
            breakdown.append((b.block_id, q_blk))
            total += q_blk

        if unresolved:
            return QuantityEvaluation(
                is_complete=False,
                is_partial=(len(breakdown) > 0),
                unit=self.quantity_unit,
                basis=QuantityBasis.PROFILED,
                unresolved=tuple(dict.fromkeys(unresolved)),
                breakdown=tuple(breakdown),
                diagnostics=(f"resolved_blocks={len(breakdown)}/{len(self.blocks)}",),
            )
        return QuantityEvaluation(
            is_complete=True,
            quantity=total,
            unit=self.quantity_unit,
            basis=QuantityBasis.PROFILED,
            breakdown=tuple(breakdown),
            diagnostics=(f"block_count={len(self.blocks)}",),
        )

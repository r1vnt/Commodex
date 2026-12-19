"""Index-linked linear commodity payoff ``Pi = Q * (sum(w_j * I_j) + spread - K)`` (Section 7.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..enums import EvaluationStatus
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseLinearPayoff,
    _extract_mode,
    apply_cap_floor,
    apply_quantity_tiers,
    apply_quotation_scale,
    build_linear_result,
    resolve_linear_input,
    validate_contract_multiplier,
)

__all__ = (
    "IndexComponentSpec",
    "IndexedLinearPayoff",
)


@dataclass(frozen=True, slots=True)
class IndexComponentSpec:
    """Single weighted benchmark or commodity index component in an indexed linear formula."""

    index_key: str
    weight: Decimal = Decimal("1")
    base_level: Decimal | None = None
    unit: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "index_key", _text(self.index_key, "index_key"))
        object.__setattr__(self, "weight", _exact_decimal(self.weight, "weight"))
        if self.base_level is not None:
            bl = _exact_decimal(self.base_level, "base_level")
            if bl <= Decimal("0"):
                raise ValueError(f"base_level must be strictly positive (got {bl})")
            object.__setattr__(self, "base_level", bl)


@dataclass(frozen=True, kw_only=True)
class IndexedLinearPayoff(BaseLinearPayoff):
    """Index-linked linear payoff ``Pi = sign * Q * multiplier * (base_price * sum(w_j * I_j/I_0) + spread - K)``."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.LINEAR, PayoffCapability.MULTI_ASSET, PayoffCapability.TERMINAL}
    )

    components: tuple[IndexComponentSpec, ...]
    quantity: Decimal | None = None
    quantity_reference: str | None = None
    base_price: Decimal = Decimal("1")
    spread: Decimal = Decimal("0")
    strike_price: Decimal = Decimal("0")
    contract_multiplier: Decimal = Decimal("1")
    quantity_unit: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        comps = tuple(self.components)
        if not comps:
            raise ValueError("IndexedLinearPayoff requires at least one IndexComponentSpec")
        for c in comps:
            if not isinstance(c, IndexComponentSpec):
                raise TypeError("All components must be IndexComponentSpec instances")
        object.__setattr__(self, "components", comps)
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError(f"quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("IndexedLinearPayoff requires either quantity or quantity_reference")
        object.__setattr__(self, "base_price", _exact_decimal(self.base_price, "base_price"))
        object.__setattr__(self, "spread", _exact_decimal(self.spread, "spread"))
        object.__setattr__(self, "strike_price", _exact_decimal(self.strike_price, "strike_price"))
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:index:{idx}",
                dependency_kind="observable",
                target_reference=comp.index_key,
            )
            for idx, comp in enumerate(self.components)
        ]
        if self.quantity_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:quantity",
                    dependency_kind="observable",
                    target_reference=self.quantity_reference,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        missing: list[str] = []
        weighted_index = Decimal("0")

        for comp in self.components:
            val, ok = resolve_linear_input(context, comp.index_key, expected_unit=comp.unit)
            if not ok or val is None:
                missing.append(comp.index_key)
                continue
            self._validate_price_sign(val, f"index {comp.index_key}")
            term = (val / comp.base_level) if comp.base_level is not None else val
            weighted_index += comp.weight * term

        qty, ok_q = resolve_linear_input(
            context, self.quantity_reference, static_value=self.quantity, expected_unit=self.quantity_unit
        )
        if not ok_q or qty is None:
            missing.append(self.quantity_reference or "quantity")

        if missing:
            return build_linear_result(
                payoff_id=self.payoff_id,
                mode=mode,
                signed_value=None,
                currency=self.output_currency,
                status=EvaluationStatus.UNRESOLVED,
                unresolved=tuple(dict.fromkeys(missing)),
            )

        assert qty is not None
        total_qty = qty * self.contract_multiplier
        eff_price = apply_quotation_scale(self.base_price * weighted_index + self.spread, self.quotation_scale)
        eff_price = apply_quantity_tiers(eff_price, total_qty, self.quantity_tiers)
        eff_price = apply_cap_floor(eff_price, self.cap_floor, target="price")
        raw = total_qty * (eff_price - self.strike_price)

        final, fx_missing = self._finalize_amount(raw, context)
        if fx_missing:
            return build_linear_result(
                payoff_id=self.payoff_id,
                mode=mode,
                signed_value=None,
                currency=self.output_currency,
                quantity=total_qty,
                status=EvaluationStatus.UNRESOLVED,
                unresolved=fx_missing,
            )
        return build_linear_result(
            payoff_id=self.payoff_id,
            mode=mode,
            signed_value=final,
            currency=self.output_currency,
            quantity=total_qty,
        )

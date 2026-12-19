"""Shared immutable base and explicit weight-basis models for commodity basket payoffs (Section 14.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import BasePayoff, PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import (
    RoundingConfig,
    _extract_mode,
    _normalize_ccy,
    apply_rounding,
    resolve_linear_input,
    validate_contract_multiplier,
)
from ..primitives.types import _exact_decimal
from ..spread.base import SpreadPayoffMode
from ..spread.normalisation import LegNormalisationSpec, normalise_leg_price
from ..types import PayoffDependency, PayoffResult
from ..vanilla.base import OptionPositionSide
from ..vanilla.intrinsic import call_intrinsic_per_unit, put_intrinsic_per_unit

__all__ = (
    "BasketWeightBasis",
    "BasketConstituent",
    "BasketLevelEvaluation",
    "BaseBasketPayoff",
)


class BasketWeightBasis(StrEnum):
    """Explicit economic interpretation of basket constituent weights (Section 14.1)."""

    PHYSICAL_QUANTITY = "physical_quantity"
    MONETARY_NOTIONAL = "monetary_notional"
    NORMALISED_RETURN = "normalised_return"
    DIMENSIONLESS_ALLOCATION = "dimensionless_allocation"
    EQUAL = "equal"


@dataclass(frozen=True, slots=True, kw_only=True)
class BasketConstituent:
    """Single constituent asset inside a commodity basket."""

    constituent_id: str
    price_key: str
    weight: Decimal | None = Decimal("1")
    weight_reference: str | None = None
    initial_price: Decimal | None = None
    initial_price_key: str | None = None
    normalisation: LegNormalisationSpec | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "constituent_id", _text(self.constituent_id, "constituent_id"))
        object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        w = _exact_decimal(self.weight, "weight") if self.weight is not None else None
        object.__setattr__(self, "weight", w)
        if self.weight_reference is not None:
            object.__setattr__(self, "weight_reference", _text(self.weight_reference, "weight_reference"))
        if self.weight is None and self.weight_reference is None:
            raise ValueError("BasketConstituent requires either weight or weight_reference")
        if self.initial_price is not None:
            ip = _exact_decimal(self.initial_price, "initial_price")
            if ip <= Decimal("0"):
                raise ValueError(f"initial_price must be > 0 (got {ip})")
            object.__setattr__(self, "initial_price", ip)
        if self.initial_price_key is not None:
            object.__setattr__(self, "initial_price_key", _text(self.initial_price_key, "initial_price_key"))
        if self.normalisation is not None and not isinstance(self.normalisation, LegNormalisationSpec):
            raise TypeError("normalisation must be a LegNormalisationSpec or None")


@dataclass(frozen=True, slots=True, kw_only=True)
class BasketLevelEvaluation:
    """Result of computing a basket level ``B`` across its constituents."""

    is_complete: bool
    basket_value: Decimal | None
    constituent_contributions: tuple[tuple[str, Decimal], ...]
    weight_basis: BasketWeightBasis
    currency: str
    unresolved: tuple[str, ...] = ()
    is_partial: bool = False


@dataclass(frozen=True, kw_only=True)
class BaseBasketPayoff(BasePayoff):
    """Common immutable base class for commodity basket payoffs (Section 14.1)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.MULTI_ASSET, PayoffCapability.SCALAR}
    )

    currency: str
    weight_basis: BasketWeightBasis = BasketWeightBasis.DIMENSIONLESS_ALLOCATION
    mode: SpreadPayoffMode = SpreadPayoffMode.LINEAR
    strike: Decimal = Decimal("0")
    quantity: Decimal | None = Decimal("1")
    quantity_reference: str | None = None
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        m = self.mode if isinstance(self.mode, SpreadPayoffMode) else SpreadPayoffMode(str(self.mode))
        object.__setattr__(self, "mode", m)
        extra_cap = PayoffCapability.LINEAR if m is SpreadPayoffMode.LINEAR else PayoffCapability.NON_LINEAR
        object.__setattr__(self, "capabilities", frozenset(set(self.capabilities) | {extra_cap}))
        super().__post_init__()

        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        wb = (
            self.weight_basis
            if isinstance(self.weight_basis, BasketWeightBasis)
            else BasketWeightBasis(str(self.weight_basis))
        )
        object.__setattr__(self, "weight_basis", wb)
        object.__setattr__(self, "strike", _exact_decimal(self.strike, "strike"))
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError("quantity must be >= 0")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("Basket payoff requires either quantity or quantity_reference")
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)

    def get_constituents(self) -> tuple[BasketConstituent, ...]:
        raise NotImplementedError

    def compute_basket_level(self, context: Any) -> BasketLevelEvaluation:
        raise NotImplementedError

    def get_underlying_references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(c.price_key for c in self.get_constituents()))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for c in self.get_constituents():
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:{c.constituent_id}:price",
                    dependency_kind="observable",
                    target_reference=c.price_key,
                )
            )
            if c.weight_reference is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{c.constituent_id}:weight",
                        dependency_kind="observable",
                        target_reference=c.weight_reference,
                    )
                )
            if c.initial_price_key is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{c.constituent_id}:initial",
                        dependency_kind="observable",
                        target_reference=c.initial_price_key,
                    )
                )
            if c.normalisation is not None and c.normalisation.fx_reference is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{c.constituent_id}:fx",
                        dependency_kind="fx",
                        target_reference=c.normalisation.fx_reference,
                    )
                )
        return tuple(deps)

    def _resolve_constituent_price_and_weight(
        self, c: BasketConstituent, context: Any
    ) -> tuple[Decimal | None, Decimal | None, tuple[str, ...]]:
        missing: list[str] = []
        raw_p, ok_p = resolve_linear_input(context, c.price_key)
        if not ok_p or raw_p is None:
            missing.append(c.price_key)
            norm_p = None
        else:
            norm_p, fx_miss = normalise_leg_price(raw_p, c.normalisation, context)
            if fx_miss:
                missing.extend(fx_miss)

        w, ok_w = resolve_linear_input(context, c.weight_reference, static_value=c.weight, is_parameter=True)
        if not ok_w or w is None:
            missing.append(c.weight_reference or f"{c.constituent_id}:weight")
        return norm_p, w, tuple(missing)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        bl = self.compute_basket_level(context)
        q_val, ok_q = resolve_linear_input(context, self.quantity_reference, static_value=self.quantity)
        q_miss = () if (ok_q and q_val is not None) else (self.quantity_reference or "quantity",)

        if not bl.is_complete or bl.basket_value is None or q_miss:
            unres = tuple(dict.fromkeys((*bl.unresolved, *q_miss)))
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if bl.is_partial else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=unres,
            )

        assert q_val is not None
        total_qty = q_val * self.contract_multiplier
        if self.mode is SpreadPayoffMode.LINEAR:
            per_unit = bl.basket_value - self.strike
        elif self.mode is SpreadPayoffMode.CALL:
            per_unit = call_intrinsic_per_unit(bl.basket_value, self.strike)
        else:
            per_unit = put_intrinsic_per_unit(bl.basket_value, self.strike)

        signed = apply_rounding(
            per_unit * total_qty * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=total_qty,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"weight_basis={bl.weight_basis.value}",
                f"basket_value={format(bl.basket_value.normalize(), 'f')}",
                f"payoff_per_unit={format(per_unit.normalize(), 'f')}",
            ),
        )

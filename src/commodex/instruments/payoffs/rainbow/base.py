"""Shared immutable base and comparability rules for rainbow payoffs (Section 14.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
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
    "RainbowComparisonBasis",
    "RainbowAssetSpec",
    "RainbowComparableValues",
    "BaseRainbowPayoff",
)


class RainbowComparisonBasis(StrEnum):
    """Explicit economic basis ensuring assets in a rainbow payoff are comparable (Section 14.2)."""

    NORMALISED_PERFORMANCE = "normalised_performance"
    RETURN = "return"
    MONETARY_EXPOSURE = "monetary_exposure"
    COMMON_UNIT_PRICE = "common_unit_price"


@dataclass(frozen=True, slots=True, kw_only=True)
class RainbowAssetSpec:
    """Single underlying asset participating in a rainbow payoff."""

    asset_id: str
    price_key: str
    initial_price: Decimal | None = None
    initial_price_key: str | None = None
    exposure_quantity: Decimal = Decimal("1")
    unit: str | None = None
    normalisation: LegNormalisationSpec | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "asset_id", _text(self.asset_id, "asset_id"))
        object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        if self.initial_price is not None:
            ip = _exact_decimal(self.initial_price, "initial_price")
            if ip <= Decimal("0"):
                raise ValueError(f"initial_price must be > 0 (got {ip})")
            object.__setattr__(self, "initial_price", ip)
        if self.initial_price_key is not None:
            object.__setattr__(self, "initial_price_key", _text(self.initial_price_key, "initial_price_key"))
        eq = _exact_decimal(self.exposure_quantity, "exposure_quantity")
        if eq <= Decimal("0"):
            raise ValueError(f"exposure_quantity must be > 0 (got {eq})")
        object.__setattr__(self, "exposure_quantity", eq)
        if self.unit is not None:
            object.__setattr__(self, "unit", _text(self.unit, "unit"))
        if self.normalisation is not None and not isinstance(self.normalisation, LegNormalisationSpec):
            raise TypeError("normalisation must be a LegNormalisationSpec or None")

    @property
    def effective_unit(self) -> str | None:
        if self.normalisation is not None and self.normalisation.target_unit is not None:
            return self.normalisation.target_unit
        return self.unit


@dataclass(frozen=True, slots=True, kw_only=True)
class RainbowComparableValues:
    """Resolved economically comparable quantities ``X_i`` across rainbow assets."""

    is_complete: bool
    values: tuple[tuple[str, Decimal], ...]
    basis: RainbowComparisonBasis
    unresolved: tuple[str, ...] = ()
    is_partial: bool = False


@dataclass(frozen=True, kw_only=True)
class BaseRainbowPayoff(NonLinearPayoff):
    """Common immutable base for multi-asset rainbow payoffs (Section 14.2)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.MULTI_ASSET,
            PayoffCapability.SCALAR,
        }
    )

    assets: tuple[RainbowAssetSpec, ...]
    currency: str
    comparison_basis: RainbowComparisonBasis = RainbowComparisonBasis.NORMALISED_PERFORMANCE
    comparison_unit: str | None = None
    mode: SpreadPayoffMode = SpreadPayoffMode.CALL
    strike: Decimal = Decimal("0")
    quantity: Decimal | None = Decimal("1")
    quantity_reference: str | None = None
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        specs = tuple(self.assets)
        if len(specs) < 2:
            raise ValueError("Rainbow payoff requires at least two RainbowAssetSpec entries")
        seen_ids: set[str] = set()
        for s in specs:
            if not isinstance(s, RainbowAssetSpec):
                raise TypeError("All assets must be RainbowAssetSpec instances")
            if s.asset_id in seen_ids:
                raise ValueError(f"Duplicate rainbow asset_id: {s.asset_id!r}")
            seen_ids.add(s.asset_id)
        object.__setattr__(self, "assets", specs)
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))

        cb = (
            self.comparison_basis
            if isinstance(self.comparison_basis, RainbowComparisonBasis)
            else RainbowComparisonBasis(str(self.comparison_basis))
        )
        object.__setattr__(self, "comparison_basis", cb)
        if self.comparison_unit is not None:
            object.__setattr__(self, "comparison_unit", _text(self.comparison_unit, "comparison_unit"))

        # Enforce explicit economic comparability (Section 14.2 critical rule)
        if cb in (RainbowComparisonBasis.NORMALISED_PERFORMANCE, RainbowComparisonBasis.RETURN):
            for s in specs:
                if s.initial_price is None and s.initial_price_key is None:
                    raise ValueError(
                        f"Rainbow asset {s.asset_id!r} requires initial_price or initial_price_key "
                        f"under comparison_basis={cb.value!r}"
                    )
        elif cb is RainbowComparisonBasis.COMMON_UNIT_PRICE:
            effective_units = [s.effective_unit for s in specs]
            if self.comparison_unit is not None:
                for s, u in zip(specs, effective_units):
                    if u != self.comparison_unit:
                        raise ValueError(
                            f"Rainbow asset {s.asset_id!r} effective unit {u!r} does not match "
                            f"comparison_unit {self.comparison_unit!r}"
                        )
            else:
                if any(u is None for u in effective_units):
                    raise ValueError(
                        "COMMON_UNIT_PRICE requires explicit unit/target_unit on every asset "
                        "(do not compare unlabelled commodity prices directly)"
                    )
                if len(set(effective_units)) != 1:
                    raise ValueError(
                        f"COMMON_UNIT_PRICE requires identical effective units across assets "
                        f"(got {sorted(set(effective_units))})"
                    )

        m = self.mode if isinstance(self.mode, SpreadPayoffMode) else SpreadPayoffMode(str(self.mode))
        object.__setattr__(self, "mode", m)
        object.__setattr__(self, "strike", _exact_decimal(self.strike, "strike"))
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError("quantity must be >= 0")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("Rainbow payoff requires either quantity or quantity_reference")
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)

    def get_underlying_references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(a.price_key for a in self.assets))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for a in self.assets:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:{a.asset_id}:price",
                    dependency_kind="observable",
                    target_reference=a.price_key,
                )
            )
            if a.initial_price_key is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{a.asset_id}:initial",
                        dependency_kind="observable",
                        target_reference=a.initial_price_key,
                    )
                )
            if a.normalisation is not None and a.normalisation.fx_reference is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{a.asset_id}:fx",
                        dependency_kind="fx",
                        target_reference=a.normalisation.fx_reference,
                    )
                )
        return tuple(deps)

    def resolve_comparable_values(self, context: Any) -> RainbowComparableValues:
        """Resolve each asset's comparable quantity ``X_i`` under ``self.comparison_basis``."""
        vals: list[tuple[str, Decimal]] = []
        unresolved: list[str] = []

        for a in self.assets:
            raw_p, ok_p = resolve_linear_input(context, a.price_key)
            if not ok_p or raw_p is None:
                unresolved.append(a.price_key)
                continue
            norm_p, fx_miss = normalise_leg_price(raw_p, a.normalisation, context)
            if fx_miss or norm_p is None:
                unresolved.extend(fx_miss)
                continue

            if self.comparison_basis in (
                RainbowComparisonBasis.NORMALISED_PERFORMANCE,
                RainbowComparisonBasis.RETURN,
            ):
                s0, ok_s0 = resolve_linear_input(
                    context, a.initial_price_key, static_value=a.initial_price, is_parameter=True
                )
                if not ok_s0 or s0 is None:
                    unresolved.append(a.initial_price_key or f"{a.asset_id}:initial_price")
                    continue
                if s0 <= Decimal("0"):
                    raise ValueError(f"Rainbow asset {a.asset_id!r} initial_price must be > 0 (got {s0})")
                ratio = norm_p / s0
                x_i = ratio if self.comparison_basis is RainbowComparisonBasis.NORMALISED_PERFORMANCE else (ratio - Decimal("1"))
            elif self.comparison_basis is RainbowComparisonBasis.MONETARY_EXPOSURE:
                x_i = a.exposure_quantity * norm_p
            else:
                x_i = norm_p

            vals.append((a.asset_id, x_i))

        if unresolved:
            return RainbowComparableValues(
                is_complete=False,
                values=tuple(vals),
                basis=self.comparison_basis,
                unresolved=tuple(dict.fromkeys(unresolved)),
                is_partial=(len(vals) > 0),
            )
        return RainbowComparableValues(
            is_complete=True,
            values=tuple(vals),
            basis=self.comparison_basis,
        )

    def compute_rainbow_statistic(
        self, comparable: tuple[tuple[str, Decimal], ...]
    ) -> tuple[Decimal, tuple[str, ...]]:
        """Subclasses reduce comparable ``(asset_id, X_i)`` pairs into ``(stat_value, diagnostics)``."""
        raise NotImplementedError

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        comp = self.resolve_comparable_values(context)
        q_val, ok_q = resolve_linear_input(context, self.quantity_reference, static_value=self.quantity)
        q_miss = () if (ok_q and q_val is not None) else (self.quantity_reference or "quantity",)

        if not comp.is_complete or q_miss:
            unres = tuple(dict.fromkeys((*comp.unresolved, *q_miss)))
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if comp.is_partial else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=unres,
            )

        assert q_val is not None
        stat_val, extra_diag = self.compute_rainbow_statistic(comp.values)
        total_qty = q_val * self.contract_multiplier
        if self.mode is SpreadPayoffMode.LINEAR:
            per_unit = stat_val - self.strike
        elif self.mode is SpreadPayoffMode.CALL:
            per_unit = call_intrinsic_per_unit(stat_val, self.strike)
        else:
            per_unit = put_intrinsic_per_unit(stat_val, self.strike)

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
                f"comparison_basis={comp.basis.value}",
                f"rainbow_statistic={format(stat_val.normalize(), 'f')}",
                *extra_diag,
            ),
        )

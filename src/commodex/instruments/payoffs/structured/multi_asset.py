"""Multi-asset structured payoff (worst-of, best-of, or weighted commodity performance) (Section 28)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseStructuredPayoff, resolve_structured_value

__all__ = (
    "MultiAssetSelectionMode",
    "MultiAssetLegSpec",
    "MultiAssetStructuredPayoff",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


class MultiAssetSelectionMode(StrEnum):
    """How multiple commodity underlyings combine into the structured performance measure."""

    WORST_OF = "worst_of"
    BEST_OF = "best_of"
    WEIGHTED_AVERAGE = "weighted_average"


@dataclass(frozen=True, slots=True, kw_only=True)
class MultiAssetLegSpec:
    """Single underlying asset inside a multi-asset structured product."""

    asset_id: str
    price_key: str
    initial_level: Decimal
    weight: Decimal = _ONE

    def __post_init__(self) -> None:
        object.__setattr__(self, "asset_id", _text(self.asset_id, "asset_id"))
        object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        il = _exact_decimal(self.initial_level, "initial_level")
        w = _exact_decimal(self.weight, "weight")
        if il <= _ZERO or w <= _ZERO:
            raise ValueError("initial_level and weight must be > 0")
        object.__setattr__(self, "initial_level", il)
        object.__setattr__(self, "weight", w)


@dataclass(frozen=True, kw_only=True)
class MultiAssetStructuredPayoff(BaseStructuredPayoff):
    """Worst-of / best-of / weighted-basket structured note payoff with optional protection barrier and coupon."""

    assets: tuple[MultiAssetLegSpec, ...]
    selection_mode: MultiAssetSelectionMode = MultiAssetSelectionMode.WORST_OF
    protection_barrier_ratio: Decimal = Decimal("0.70")  # Relative performance barrier (e.g. 0.70 = 70% of initial)
    upside_participation: Decimal = _ZERO
    coupon_rate: Decimal = _ZERO
    cap_return: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        as_ = tuple(self.assets)
        if not as_:
            raise ValueError("MultiAssetStructuredPayoff requires at least one MultiAssetLegSpec")
        for a in as_:
            if not isinstance(a, MultiAssetLegSpec):
                raise TypeError("assets must contain MultiAssetLegSpec instances")
        object.__setattr__(self, "assets", as_)
        sm = (
            self.selection_mode
            if isinstance(self.selection_mode, MultiAssetSelectionMode)
            else MultiAssetSelectionMode(str(self.selection_mode))
        )
        object.__setattr__(self, "selection_mode", sm)
        for attr in ("protection_barrier_ratio", "upside_participation", "coupon_rate"):
            v = _exact_decimal(getattr(self, attr), attr)
            if v < _ZERO:
                raise ValueError(f"{attr} must be >= 0")
            object.__setattr__(self, attr, v)
        if self.cap_return is not None:
            cr = _exact_decimal(self.cap_return, "cap_return")
            if cr < _ZERO:
                raise ValueError("cap_return must be >= 0")
            object.__setattr__(self, "cap_return", cr)

    def get_underlying_references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(a.price_key for a in self.assets))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return tuple(
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:{a.asset_id}",
                dependency_kind="observable",
                target_reference=a.price_key,
            )
            for a in self.assets
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        ratios: list[tuple[MultiAssetLegSpec, Decimal]] = []
        missing: list[str] = []
        for a in self.assets:
            px, ok = resolve_structured_value(context, a.price_key)
            if not ok or px is None:
                missing.append(a.price_key)
                continue
            ratios.append((a, px / a.initial_level))

        if missing:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if ratios else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        if self.selection_mode is MultiAssetSelectionMode.WORST_OF:
            perf_ratio = min(r for _, r in ratios)
        elif self.selection_mode is MultiAssetSelectionMode.BEST_OF:
            perf_ratio = max(r for _, r in ratios)
        else:
            w_sum = sum((a.weight for a, _ in ratios), _ZERO)
            perf_ratio = sum((a.weight * r for a, r in ratios), _ZERO) / w_sum

        if perf_ratio < self.protection_barrier_ratio:
            red_factor = max(perf_ratio, _ZERO)
        else:
            upside = max(perf_ratio - _ONE, _ZERO) * self.upside_participation
            if self.cap_return is not None and upside > self.cap_return:
                upside = self.cap_return
            red_factor = _ONE + upside

        total = self.notional * (red_factor + self.coupon_rate)
        signed = apply_rounding(
            total * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"selection_mode={self.selection_mode.value}",
                f"selected_perf_ratio={format(perf_ratio.normalize(), 'f')}",
            ),
        )

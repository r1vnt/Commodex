"""Tiered quantity payoff allocating volumes across contractual rate bands (Section 19.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, _normalize_ccy, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffResult
from .base import BaseQuantityPayoff, QuantityBasis, QuantityEvaluation

__all__ = (
    "TierAllocationMode",
    "QuantityTierBand",
    "TieredQuantityOutcome",
    "TieredQuantityPayoff",
)


class TierAllocationMode(StrEnum):
    """Progressive marginal allocation per band vs all-units cliff rate."""

    MARGINAL = "marginal"
    ALL_UNITS = "all_units"


@dataclass(frozen=True, slots=True, kw_only=True)
class QuantityTierBand:
    """Single quantity tier ``[lower_bound, upper_bound]`` with contractual per-unit rate."""

    tier_id: str
    lower_bound: Decimal = Decimal("0")
    upper_bound: Decimal | None = None
    unit_rate: Decimal
    flat_charge: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        object.__setattr__(self, "tier_id", _text(self.tier_id, "tier_id"))
        lo = _exact_decimal(self.lower_bound, "lower_bound")
        if lo < Decimal("0"):
            raise ValueError("lower_bound must be >= 0")
        object.__setattr__(self, "lower_bound", lo)
        hi = _exact_decimal(self.upper_bound, "upper_bound") if self.upper_bound is not None else None
        if hi is not None and hi <= lo:
            raise ValueError(f"Tier {self.tier_id!r} upper_bound ({hi}) must be > lower_bound ({lo})")
        object.__setattr__(self, "upper_bound", hi)
        object.__setattr__(self, "unit_rate", _exact_decimal(self.unit_rate, "unit_rate"))
        object.__setattr__(self, "flat_charge", _exact_decimal(self.flat_charge, "flat_charge"))


@dataclass(frozen=True, slots=True, kw_only=True)
class TieredQuantityOutcome:
    """Allocated volume per tier alongside separately computed monetary total."""

    total_quantity: Decimal
    unit: str
    tier_quantities: tuple[tuple[str, Decimal], ...]
    tier_amounts: tuple[tuple[str, Decimal], ...]
    total_amount: Decimal
    currency: str


@dataclass(frozen=True, kw_only=True)
class TieredQuantityPayoff(BaseQuantityPayoff):
    """Allocates resolved quantity across ordered :class:`QuantityTierBand` tiers and computes tiered amount."""

    inner_quantity: BaseQuantityPayoff
    tiers: tuple[QuantityTierBand, ...]
    currency: str
    allocation_mode: TierAllocationMode = TierAllocationMode.MARGINAL

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.inner_quantity, BaseQuantityPayoff):
            raise TypeError("inner_quantity must be a BaseQuantityPayoff")
        if self.inner_quantity.quantity_unit != self.quantity_unit:
            raise ValueError("inner_quantity unit must match quantity_unit")
        ts = tuple(self.tiers)
        if not ts:
            raise ValueError("TieredQuantityPayoff requires at least one QuantityTierBand")
        seen: set[str] = set()
        for t in ts:
            if not isinstance(t, QuantityTierBand):
                raise TypeError("All tiers must be QuantityTierBand instances")
            if t.tier_id in seen:
                raise ValueError(f"Duplicate tier_id: {t.tier_id!r}")
            seen.add(t.tier_id)
        object.__setattr__(self, "tiers", ts)
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        am = (
            self.allocation_mode
            if isinstance(self.allocation_mode, TierAllocationMode)
            else TierAllocationMode(str(self.allocation_mode))
        )
        object.__setattr__(self, "allocation_mode", am)

    def evaluate_tiers(self, context: Any) -> TieredQuantityOutcome | None:
        inner = self.inner_quantity.resolve_quantity(context)
        if not inner.is_complete or inner.quantity is None:
            return None
        qty = inner.quantity
        t_qtys: list[tuple[str, Decimal]] = []
        t_amts: list[tuple[str, Decimal]] = []
        total_amt = Decimal("0")

        if self.allocation_mode is TierAllocationMode.MARGINAL:
            for tier in self.tiers:
                if qty <= tier.lower_bound:
                    band_q = Decimal("0")
                else:
                    hi = tier.upper_bound if tier.upper_bound is not None else qty
                    band_q = max(min(qty, hi) - tier.lower_bound, Decimal("0"))
                band_amt = (band_q * tier.unit_rate + tier.flat_charge) if band_q > Decimal("0") else Decimal("0")
                t_qtys.append((tier.tier_id, band_q))
                t_amts.append((tier.tier_id, band_amt))
                total_amt += band_amt
        else:
            # ALL_UNITS: single tier containing total quantity applies to all units
            matched = None
            for tier in self.tiers:
                if qty >= tier.lower_bound and (tier.upper_bound is None or qty <= tier.upper_bound):
                    matched = tier
                    break
            if matched is None:
                raise ValueError(f"Quantity {qty} does not match any tier band in {self.payoff_id!r}")
            for tier in self.tiers:
                if tier.tier_id == matched.tier_id:
                    amt = qty * tier.unit_rate + tier.flat_charge
                    t_qtys.append((tier.tier_id, qty))
                    t_amts.append((tier.tier_id, amt))
                    total_amt += amt
                else:
                    t_qtys.append((tier.tier_id, Decimal("0")))
                    t_amts.append((tier.tier_id, Decimal("0")))

        total_amt = apply_rounding(total_amt, self.rounding, unit=self.currency)
        return TieredQuantityOutcome(
            total_quantity=qty,
            unit=self.quantity_unit,
            tier_quantities=tuple(t_qtys),
            tier_amounts=tuple(t_amts),
            total_amount=total_amt,
            currency=self.currency,
        )

    def resolve_quantity(self, context: Any) -> QuantityEvaluation:
        inner = self.inner_quantity.resolve_quantity(context)
        if not inner.is_complete or inner.quantity is None:
            return QuantityEvaluation(
                is_complete=False,
                is_partial=inner.is_partial,
                unit=self.quantity_unit,
                basis=QuantityBasis.TIERED,
                unresolved=inner.unresolved,
            )
        tout = self.evaluate_tiers(context)
        assert tout is not None
        return QuantityEvaluation(
            is_complete=True,
            quantity=tout.total_quantity,
            unit=self.quantity_unit,
            basis=QuantityBasis.TIERED,
            breakdown=tout.tier_quantities,
            diagnostics=(
                f"allocation_mode={self.allocation_mode.value}",
                f"tiered_amount={format(tout.total_amount.normalize(), 'f')} {self.currency}",
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        tout = self.evaluate_tiers(context)
        if tout is None:
            inner = self.inner_quantity.resolve_quantity(context)
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if inner.is_partial else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unit=self.quantity_unit,
                unresolved_requirements=inner.unresolved,
            )
        qty_comp = PayoffResult(
            payoff_id=f"{self.payoff_id}:quantity",
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.QUANTITY,
            mode=eval_mode,
            value=None,
            quantity=tout.total_quantity,
            unit=self.quantity_unit,
        )
        cash_comp = PayoffResult(
            payoff_id=f"{self.payoff_id}:tiered_payment",
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=tout.total_amount,
            currency=self.currency,
            unit=self.currency,
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.COMPOSITE,
            mode=eval_mode,
            value=tout.total_amount,
            quantity=tout.total_quantity,
            currency=self.currency,
            unit=self.quantity_unit,
            component_results=(qty_comp, cash_comp),
            diagnostics=(
                f"allocation_mode={self.allocation_mode.value}",
                f"tiers={len(self.tiers)}",
            ),
        )

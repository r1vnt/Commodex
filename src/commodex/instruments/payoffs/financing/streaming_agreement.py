"""Commodity streaming agreement payoff — production-linked purchase rights with step-down (Section 26.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.dimensional import validate_unit_string
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseFinancingPayoff

__all__ = ("StreamingAgreementPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class StreamingAgreementPayoff(BaseFinancingPayoff):
    """Metal/commodity stream: right to buy ``stream_fraction * Q_prod`` at ``ongoing_price`` (fixed or % of spot).

    Supports contractual step-down once cumulative prior deliveries exceed ``step_down_threshold``,
    and standard ``min(fixed_ongoing_price, ongoing_spot_fraction * P_spot)`` ongoing payment rules.
    """

    production_quantity_key: str
    spot_price_key: str
    commodity_unit: str = "troy_ounce"
    stream_fraction: Decimal  # e.g. 0.10 = 10% of payable gold/silver/cobalt production
    ongoing_fixed_price: Decimal | None = None  # e.g. 400 USD/oz fixed ongoing payment
    ongoing_spot_fraction: Decimal | None = None  # e.g. 0.20 = 20% of prevailing spot price
    # Optional step-down once cumulative stream deliveries reach threshold
    prior_cumulative_delivered_key: str | None = None
    step_down_threshold: Decimal | None = None
    step_down_stream_fraction: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "production_quantity_key", _text(self.production_quantity_key, "production_quantity_key"))
        object.__setattr__(self, "spot_price_key", _text(self.spot_price_key, "spot_price_key"))
        cu = _text(self.commodity_unit, "commodity_unit")
        if cu.lower() not in ("toz", "troy_ounce"):
            validate_unit_string(cu)
        object.__setattr__(self, "commodity_unit", cu)
        sf = _exact_decimal(self.stream_fraction, "stream_fraction")
        if sf <= _ZERO or sf > Decimal("1"):
            raise ValueError("stream_fraction must lie in (0, 1]")
        object.__setattr__(self, "stream_fraction", sf)
        if self.ongoing_fixed_price is not None:
            ofp = _exact_decimal(self.ongoing_fixed_price, "ongoing_fixed_price")
            if ofp < _ZERO:
                raise ValueError("ongoing_fixed_price must be >= 0")
            object.__setattr__(self, "ongoing_fixed_price", ofp)
        if self.ongoing_spot_fraction is not None:
            osf = _exact_decimal(self.ongoing_spot_fraction, "ongoing_spot_fraction")
            if osf < _ZERO or osf > Decimal("1"):
                raise ValueError("ongoing_spot_fraction must lie in [0, 1]")
            object.__setattr__(self, "ongoing_spot_fraction", osf)
        if self.ongoing_fixed_price is None and self.ongoing_spot_fraction is None:
            raise ValueError("StreamingAgreementPayoff requires ongoing_fixed_price and/or ongoing_spot_fraction")
        if self.prior_cumulative_delivered_key is not None:
            object.__setattr__(
                self, "prior_cumulative_delivered_key", _text(self.prior_cumulative_delivered_key, "prior_cumulative_delivered_key")
            )
        if self.step_down_threshold is not None:
            sdt = _exact_decimal(self.step_down_threshold, "step_down_threshold")
            if sdt <= _ZERO:
                raise ValueError("step_down_threshold must be > 0")
            object.__setattr__(self, "step_down_threshold", sdt)
            if self.step_down_stream_fraction is None:
                raise ValueError("step_down_threshold requires step_down_stream_fraction")
            sdsf = _exact_decimal(self.step_down_stream_fraction, "step_down_stream_fraction")
            if sdsf < _ZERO or sdsf > sf:
                raise ValueError("step_down_stream_fraction must lie in [0, stream_fraction]")
            object.__setattr__(self, "step_down_stream_fraction", sdsf)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:production",
                dependency_kind="production_observable",
                target_reference=self.production_quantity_key,
            ),
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:spot_price",
                dependency_kind="observable",
                target_reference=self.spot_price_key,
            ),
        ]
        if self.prior_cumulative_delivered_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:prior_delivered",
                    dependency_kind="state_input",
                    target_reference=self.prior_cumulative_delivered_key,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q_prod, ok_q = resolve_linear_input(context, self.production_quantity_key)
        spot, ok_s = resolve_linear_input(context, self.spot_price_key)
        missing = [
            *([] if (ok_q and q_prod is not None) else [self.production_quantity_key]),
            *([] if (ok_s and spot is not None) else [self.spot_price_key]),
        ]

        prior_deliv = _ZERO
        if self.step_down_threshold is not None and self.prior_cumulative_delivered_key is not None:
            pd, ok_pd = resolve_linear_input(context, self.prior_cumulative_delivered_key)
            if not ok_pd or pd is None:
                missing.append(self.prior_cumulative_delivered_key)
            else:
                prior_deliv = pd

        if missing or q_prod is None or spot is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        # Compute streamed volume respecting step-down threshold if crossed mid-period
        if self.step_down_threshold is not None and self.step_down_stream_fraction is not None:
            if prior_deliv >= self.step_down_threshold:
                stream_qty = q_prod * self.step_down_stream_fraction
            else:
                remaining_pre = self.step_down_threshold - prior_deliv
                full_at_initial = q_prod * self.stream_fraction
                if full_at_initial <= remaining_pre:
                    stream_qty = full_at_initial
                else:
                    prod_used_pre = remaining_pre / self.stream_fraction
                    prod_post = q_prod - prod_used_pre
                    stream_qty = remaining_pre + prod_post * self.step_down_stream_fraction
        else:
            stream_qty = q_prod * self.stream_fraction

        # Ongoing delivery price per unit: min(fixed, pct * spot) if both supplied
        if self.ongoing_fixed_price is not None and self.ongoing_spot_fraction is not None:
            ongoing_px = min(self.ongoing_fixed_price, spot * self.ongoing_spot_fraction)
        elif self.ongoing_fixed_price is not None:
            ongoing_px = self.ongoing_fixed_price
        else:
            assert self.ongoing_spot_fraction is not None
            ongoing_px = spot * self.ongoing_spot_fraction

        net_margin = stream_qty * (spot - ongoing_px)
        signed = apply_rounding(
            net_margin * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.COMPOSITE,
            mode=eval_mode,
            value=signed,
            quantity=stream_qty * self.contract_multiplier,
            unit=self.commodity_unit,
            currency=self.currency,
            diagnostics=(
                f"stream_quantity={format(stream_qty.normalize(), 'f')}",
                f"ongoing_price={format(ongoing_px.normalize(), 'f')}",
                f"ongoing_cash_outlay={format((stream_qty * ongoing_px).normalize(), 'f')}",
            ),
        )

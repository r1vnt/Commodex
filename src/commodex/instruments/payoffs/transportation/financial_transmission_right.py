"""Financial Transmission Right (FTR) — obligation and option styles with proration (Section 22.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseTransportationPayoff, TransportMode

__all__ = (
    "FTRStyle",
    "FTRIntervalSpec",
    "FinancialTransmissionRightPayoff",
)


class FTRStyle(StrEnum):
    """Obligation-style ``Q_t*(P_sink - P_source)`` vs option-style ``Q_t*max(P_sink - P_source, 0)``."""

    OBLIGATION = "obligation"
    OPTION = "option"


@dataclass(frozen=True, slots=True, kw_only=True)
class FTRIntervalSpec:
    """Single settlement interval ``t`` inside a multi-interval FTR."""

    interval_id: str
    source_price_key: str
    sink_price_key: str
    quantity: Decimal | None = None
    quantity_key: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "interval_id", _text(self.interval_id, "interval_id"))
        object.__setattr__(self, "source_price_key", _text(self.source_price_key, "source_price_key"))
        object.__setattr__(self, "sink_price_key", _text(self.sink_price_key, "sink_price_key"))
        if self.quantity is not None:
            q = _exact_decimal(self.quantity, "quantity")
            if q < Decimal("0"):
                raise ValueError("interval quantity must be >= 0")
            object.__setattr__(self, "quantity", q)
        if self.quantity_key is not None:
            object.__setattr__(self, "quantity_key", _text(self.quantity_key, "quantity_key"))


@dataclass(frozen=True, kw_only=True)
class FinancialTransmissionRightPayoff(BaseTransportationPayoff):
    """FTR / CRR / TCR payoff supporting both obligation and option styles plus revenue-adequacy proration."""

    transport_mode: TransportMode = TransportMode.TRANSMISSION
    ftr_style: FTRStyle = FTRStyle.OBLIGATION
    intervals: tuple[FTRIntervalSpec, ...] = ()
    # Single-interval shorthand (used when intervals is empty)
    source_price_key: str | None = None
    sink_price_key: str | None = None
    quantity: Decimal | None = Decimal("1")
    quantity_key: str | None = None
    revenue_adequacy_factor: Decimal = Decimal("1")  # Market proration factor in (0, 1]
    revenue_adequacy_key: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        st = self.ftr_style if isinstance(self.ftr_style, FTRStyle) else FTRStyle(str(self.ftr_style))
        object.__setattr__(self, "ftr_style", st)
        ivs = tuple(self.intervals)
        if not ivs:
            if self.source_price_key is None or self.sink_price_key is None:
                raise ValueError("FinancialTransmissionRightPayoff requires intervals or source_price_key & sink_price_key")
            ivs = (
                FTRIntervalSpec(
                    interval_id="T1",
                    source_price_key=self.source_price_key,
                    sink_price_key=self.sink_price_key,
                    quantity=self.quantity,
                    quantity_key=self.quantity_key,
                ),
            )
        object.__setattr__(self, "intervals", ivs)
        raf = _exact_decimal(self.revenue_adequacy_factor, "revenue_adequacy_factor")
        if raf <= Decimal("0") or raf > Decimal("1"):
            raise ValueError("revenue_adequacy_factor must lie in (0, 1]")
        object.__setattr__(self, "revenue_adequacy_factor", raf)
        if self.revenue_adequacy_key is not None:
            object.__setattr__(self, "revenue_adequacy_key", _text(self.revenue_adequacy_key, "revenue_adequacy_key"))

    def get_underlying_references(self) -> tuple[str, ...]:
        refs: list[str] = []
        for iv in self.intervals:
            refs.append(iv.source_price_key)
            refs.append(iv.sink_price_key)
        return tuple(dict.fromkeys(refs))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for iv in self.intervals:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:{iv.interval_id}:source",
                    dependency_kind="observable",
                    target_reference=iv.source_price_key,
                )
            )
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:{iv.interval_id}:sink",
                    dependency_kind="observable",
                    target_reference=iv.sink_price_key,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        raf, ok_r = resolve_linear_input(
            context,
            self.revenue_adequacy_key,
            static_value=None if self.revenue_adequacy_key is not None else self.revenue_adequacy_factor,
            is_parameter=True,
        )
        unresolved: list[str] = [] if (ok_r and raf is not None) else [self.revenue_adequacy_key or "revenue_adequacy_factor"]
        comp_results: list[PayoffResult] = []
        total_val = Decimal("0")
        total_qty = Decimal("0")
        realised = 0

        for iv in self.intervals:
            p_src, ok_s = resolve_linear_input(context, iv.source_price_key)
            p_snk, ok_k = resolve_linear_input(context, iv.sink_price_key)
            q_static = iv.quantity if iv.quantity is not None else self.quantity
            q_key = iv.quantity_key if iv.quantity_key is not None else self.quantity_key
            q, ok_q = resolve_linear_input(
                context,
                q_key,
                static_value=None if q_key is not None else q_static,
                is_parameter=True,
            )

            iv_miss = [
                *([] if (ok_s and p_src is not None) else [iv.source_price_key]),
                *([] if (ok_k and p_snk is not None) else [iv.sink_price_key]),
                *([] if (ok_q and q is not None) else [q_key or f"{iv.interval_id}:quantity"]),
            ]
            if iv_miss or p_src is None or p_snk is None or q is None:
                unresolved.extend(iv_miss)
                comp_results.append(
                    PayoffResult(
                        payoff_id=f"{self.payoff_id}:{iv.interval_id}",
                        status=EvaluationStatus.UNRESOLVED,
                        outcome_type=PayoffOutcomeType.CASH,
                        mode=eval_mode,
                        value=None,
                        currency=self.currency,
                        unresolved_requirements=tuple(iv_miss),
                    )
                )
                continue

            spread = p_snk - p_src
            per_unit = spread if self.ftr_style is FTRStyle.OBLIGATION else max(spread, Decimal("0"))
            iv_val = q * per_unit
            total_val += iv_val
            total_qty += q
            realised += 1
            comp_results.append(
                PayoffResult(
                    payoff_id=f"{self.payoff_id}:{iv.interval_id}",
                    status=EvaluationStatus.COMPLETE,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=iv_val,
                    quantity=q,
                    currency=self.currency,
                    unit=self.currency,
                )
            )

        if unresolved or raf is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if realised > 0 else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(unresolved)),
                component_results=tuple(comp_results),
            )

        # Proration typically applies to positive FTR entitlements; apply uniformly when raf < 1
        prorated = total_val * raf if total_val > Decimal("0") else total_val
        signed = apply_rounding(
            prorated * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=total_qty * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            component_results=tuple(comp_results),
            diagnostics=(
                f"ftr_style={self.ftr_style.value}",
                f"revenue_adequacy_factor={format(raf.normalize(), 'f')}",
            ),
        )

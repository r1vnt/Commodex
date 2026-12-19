"""Option-style transmission right ``Q * max(P_sink - P_source - tariff, 0)`` (Section 22.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseTransportationPayoff, TransportMode

__all__ = ("TransmissionOptionPayoff",)


@dataclass(frozen=True, kw_only=True)
class TransmissionOptionPayoff(BaseTransportationPayoff):
    """Option-style transmission/pipeline arbitrage right ``Q * max(P_sink - P_source - variable_tariff, 0)``."""

    transport_mode: TransportMode = TransportMode.TRANSMISSION
    source_price_key: str
    sink_price_key: str
    quantity: Decimal | None = Decimal("1")
    quantity_key: str | None = None
    variable_tariff: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "source_price_key", _text(self.source_price_key, "source_price_key"))
        object.__setattr__(self, "sink_price_key", _text(self.sink_price_key, "sink_price_key"))
        if self.quantity is not None:
            q = _exact_decimal(self.quantity, "quantity")
            if q < Decimal("0"):
                raise ValueError("quantity must be >= 0")
            object.__setattr__(self, "quantity", q)
        if self.quantity_key is not None:
            object.__setattr__(self, "quantity_key", _text(self.quantity_key, "quantity_key"))
        if self.quantity is None and self.quantity_key is None:
            raise ValueError("TransmissionOptionPayoff requires quantity or quantity_key")
        vt = _exact_decimal(self.variable_tariff, "variable_tariff")
        if vt < Decimal("0"):
            raise ValueError("variable_tariff must be >= 0")
        object.__setattr__(self, "variable_tariff", vt)

    def get_underlying_references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((self.source_price_key, self.sink_price_key)))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:source",
                dependency_kind="observable",
                target_reference=self.source_price_key,
            ),
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:sink",
                dependency_kind="observable",
                target_reference=self.sink_price_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        p_src, ok_s = resolve_linear_input(context, self.source_price_key)
        p_snk, ok_k = resolve_linear_input(context, self.sink_price_key)
        q, ok_q = resolve_linear_input(
            context,
            self.quantity_key,
            static_value=None if self.quantity_key is not None else self.quantity,
            is_parameter=True,
        )
        missing = [
            *([] if (ok_s and p_src is not None) else [self.source_price_key]),
            *([] if (ok_k and p_snk is not None) else [self.sink_price_key]),
            *([] if (ok_q and q is not None) else [self.quantity_key or "quantity"]),
        ]
        if missing or p_src is None or p_snk is None or q is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if (p_src is not None or p_snk is not None) else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )
        per_unit = max(p_snk - p_src - self.variable_tariff, Decimal("0"))
        signed = apply_rounding(
            q * per_unit * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=q * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"net_option_spread={format(per_unit.normalize(), 'f')}",),
        )

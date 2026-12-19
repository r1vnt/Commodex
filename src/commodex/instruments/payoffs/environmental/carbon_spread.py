"""Carbon spread payoff between explicitly compatible carbon references (Section 25.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType, PayoffRight
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from ..vanilla.intrinsic import call_intrinsic_per_unit, put_intrinsic_per_unit
from .base import BaseEnvironmentalPayoff, EnvironmentalUnitIdentity, ensure_environmental_fungibility

__all__ = ("CarbonSpreadPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class CarbonSpreadPayoff(BaseEnvironmentalPayoff):
    """Spread ``Q * (a1 * P1 - a2 * P2 - K)`` enforcing explicit compatibility between carbon references.

    Rejects cross-scheme spreads (e.g. EUA vs UKA or EUA vs VCU) unless
    ``explicit_cross_scheme_spread=True`` is intentionally declared (confirming a financial
    price-differential spread without implying legal fungibility).
    """

    leg_1_identity: EnvironmentalUnitIdentity
    leg_2_identity: EnvironmentalUnitIdentity
    leg_1_price_key: str
    leg_2_price_key: str
    leg_1_ratio: Decimal = Decimal("1")
    leg_2_ratio: Decimal = Decimal("1")
    strike_spread: Decimal = _ZERO
    quantity: Decimal | None = Decimal("1")
    quantity_key: str | None = None
    option_type: PayoffRight | None = None
    explicit_cross_scheme_spread: bool = False  # Must be True to spread different schemes/registries

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.leg_1_identity, EnvironmentalUnitIdentity) or not isinstance(
            self.leg_2_identity, EnvironmentalUnitIdentity
        ):
            raise TypeError("leg_1_identity and leg_2_identity must be EnvironmentalUnitIdentity instances")
        if not self.explicit_cross_scheme_spread:
            ensure_environmental_fungibility(self.leg_1_identity, self.leg_2_identity, require_same_vintage=False)
        elif self.leg_1_identity.unit != self.leg_2_identity.unit:
            raise ValueError(
                f"Incompatible units in carbon spread: {self.leg_1_identity.unit!r} != {self.leg_2_identity.unit!r}"
            )
        object.__setattr__(self, "leg_1_price_key", _text(self.leg_1_price_key, "leg_1_price_key"))
        object.__setattr__(self, "leg_2_price_key", _text(self.leg_2_price_key, "leg_2_price_key"))
        object.__setattr__(self, "leg_1_ratio", _exact_decimal(self.leg_1_ratio, "leg_1_ratio"))
        object.__setattr__(self, "leg_2_ratio", _exact_decimal(self.leg_2_ratio, "leg_2_ratio"))
        object.__setattr__(self, "strike_spread", _exact_decimal(self.strike_spread, "strike_spread"))
        if self.quantity is not None:
            q = _exact_decimal(self.quantity, "quantity")
            if q < _ZERO:
                raise ValueError("quantity must be >= 0")
            object.__setattr__(self, "quantity", q)
        if self.quantity_key is not None:
            object.__setattr__(self, "quantity_key", _text(self.quantity_key, "quantity_key"))
        if self.quantity is None and self.quantity_key is None:
            raise ValueError("CarbonSpreadPayoff requires quantity or quantity_key")
        if self.option_type is not None:
            ot = self.option_type if isinstance(self.option_type, PayoffRight) else PayoffRight(str(self.option_type))
            object.__setattr__(self, "option_type", ot)

    def get_underlying_references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((self.leg_1_price_key, self.leg_2_price_key)))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:leg1",
                dependency_kind="environmental_observable",
                target_reference=self.leg_1_price_key,
            ),
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:leg2",
                dependency_kind="environmental_observable",
                target_reference=self.leg_2_price_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        p1, ok1 = resolve_linear_input(context, self.leg_1_price_key)
        p2, ok2 = resolve_linear_input(context, self.leg_2_price_key)
        q, ok_q = resolve_linear_input(
            context,
            self.quantity_key,
            static_value=None if self.quantity_key is not None else self.quantity,
            is_parameter=True,
        )
        missing = [
            *([] if (ok1 and p1 is not None) else [self.leg_1_price_key]),
            *([] if (ok2 and p2 is not None) else [self.leg_2_price_key]),
            *([] if (ok_q and q is not None) else [self.quantity_key or "quantity"]),
        ]
        if missing or p1 is None or p2 is None or q is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if (p1 is not None or p2 is not None) else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        spread = self.leg_1_ratio * p1 - self.leg_2_ratio * p2
        if self.option_type is None:
            per_unit = spread - self.strike_spread
        elif self.option_type is PayoffRight.CALL:
            per_unit = call_intrinsic_per_unit(spread, self.strike_spread)
        else:
            per_unit = put_intrinsic_per_unit(spread, self.strike_spread)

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
            diagnostics=(
                f"leg_1={self.leg_1_identity.canonical_label}",
                f"leg_2={self.leg_2_identity.canonical_label}",
                f"cross_scheme={self.explicit_cross_scheme_spread}",
                f"spread={format(spread.normalize(), 'f')}",
            ),
        )

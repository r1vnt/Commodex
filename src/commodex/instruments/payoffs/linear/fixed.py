"""Fixed linear payoff ``Pi = C`` for fees, premiums, and predetermined amounts (Section 7.2)."""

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
    build_linear_result,
    resolve_linear_input,
    validate_contract_multiplier,
)

__all__ = (
    "FixedPayoff",
    "evaluate_fixed_payoff",
)


@dataclass(frozen=True, kw_only=True)
class FixedPayoff(BaseLinearPayoff):
    """Predetermined fixed contractual payoff ``Pi = sign * C * multiplier`` (Section 7.2)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.LINEAR, PayoffCapability.SCALAR, PayoffCapability.TERMINAL}
    )

    amount: Decimal | None = None
    amount_reference: str | None = None
    contract_multiplier: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        super().__post_init__()
        amt = _exact_decimal(self.amount, "amount") if self.amount is not None else None
        object.__setattr__(self, "amount", amt)
        if self.amount_reference is not None:
            object.__setattr__(self, "amount_reference", _text(self.amount_reference, "amount_reference"))
        if self.amount is None and self.amount_reference is None:
            raise ValueError("FixedPayoff requires either amount or amount_reference")
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        if self.amount_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:amount",
                    dependency_kind="parameter",
                    target_reference=self.amount_reference,
                )
            )
        if self.fx_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:fx",
                    dependency_kind="fx",
                    target_reference=self.fx_reference,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any = None) -> PayoffResult:
        mode = _extract_mode(context)
        amt, ok = resolve_linear_input(
            context,
            self.amount_reference,
            static_value=self.amount,
            is_parameter=True,
        )
        if not ok or amt is None:
            return build_linear_result(
                payoff_id=self.payoff_id,
                mode=mode,
                signed_value=None,
                currency=self.output_currency,
                status=EvaluationStatus.UNRESOLVED,
                unresolved=(self.amount_reference or "amount",),
            )
        raw = amt * self.contract_multiplier
        final, missing = self._finalize_amount(raw, context)
        if missing:
            return build_linear_result(
                payoff_id=self.payoff_id,
                mode=mode,
                signed_value=None,
                currency=self.output_currency,
                status=EvaluationStatus.UNRESOLVED,
                unresolved=missing,
            )
        return build_linear_result(
            payoff_id=self.payoff_id,
            mode=mode,
            signed_value=final,
            currency=self.output_currency,
        )


def evaluate_fixed_payoff(
    amount: Decimal | int | str,
    *,
    currency: str,
    payoff_id: str = "fixed",
    **kwargs: Any,
) -> PayoffResult:
    """Functional convenience helper for evaluating ``Pi = C``."""
    return FixedPayoff(payoff_id=payoff_id, amount=_exact_decimal(amount, "amount"), currency=currency, **kwargs).evaluate()

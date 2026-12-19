"""Structural and contractual validation for commodity basket payoffs (Section 14.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .base import BaseBasketPayoff, BasketWeightBasis
from .geometric import GeometricBasketPayoff
from .return_weighted import ReturnWeightedBasketPayoff

__all__ = (
    "BasketValidationIssue",
    "BasketValidationReport",
    "validate_basket_payoff",
)


@dataclass(frozen=True, slots=True)
class BasketValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class BasketValidationReport:
    payoff_id: str
    issues: tuple[BasketValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_basket_payoff(
    payoff: BaseBasketPayoff,
    *,
    raise_on_error: bool = False,
) -> BasketValidationReport:
    """Validate structural invariants, weight basis consistency, and constituent uniqueness."""
    if not isinstance(payoff, BaseBasketPayoff):
        raise TypeError("payoff must be a BaseBasketPayoff instance")

    issues: list[BasketValidationIssue] = []
    constituents = payoff.get_constituents()
    if not constituents:
        issues.append(BasketValidationIssue("EMPTY_BASKET", "Basket has no constituents"))

    seen_ids: set[str] = set()
    for c in constituents:
        if c.constituent_id in seen_ids:
            issues.append(
                BasketValidationIssue(
                    "DUPLICATE_CONSTITUENT",
                    f"Duplicate constituent_id {c.constituent_id!r}",
                    severity="WARNING",
                )
            )
        seen_ids.add(c.constituent_id)

        if payoff.weight_basis is BasketWeightBasis.NORMALISED_RETURN or isinstance(
            payoff, ReturnWeightedBasketPayoff
        ):
            if c.initial_price is None and c.initial_price_key is None:
                issues.append(
                    BasketValidationIssue(
                        "MISSING_INITIAL_PRICE",
                        f"Return-weighted constituent {c.constituent_id!r} requires initial_price or initial_price_key",
                    )
                )

        if isinstance(payoff, GeometricBasketPayoff):
            if c.weight is not None and c.weight < Decimal("0"):
                issues.append(
                    BasketValidationIssue(
                        "NEGATIVE_GEOMETRIC_WEIGHT",
                        f"Geometric basket constituent {c.constituent_id!r} has negative weight {c.weight}",
                    )
                )

    report = BasketValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"Basket payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report

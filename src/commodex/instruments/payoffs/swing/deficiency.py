"""Swing deficiency volume and separate contractual deficiency payment evaluation (Section 20.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..quantity.deficiency import DeficiencyPaymentSpec, compute_deficiency_quantity

__all__ = (
    "SwingDeficiencyRule",
    "SwingDeficiencyOutcome",
    "evaluate_swing_deficiency",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SwingDeficiencyRule:
    """Links swing cumulative shortfall ``max(Q_min - Q_cum, 0)`` to a separate :class:`DeficiencyPaymentSpec`."""

    payment_spec: DeficiencyPaymentSpec | None = None
    grants_make_up_right: bool = True

    def __post_init__(self) -> None:
        if self.payment_spec is not None and not isinstance(self.payment_spec, DeficiencyPaymentSpec):
            raise TypeError("payment_spec must be a DeficiencyPaymentSpec or None")
        if not isinstance(self.grants_make_up_right, bool):
            raise TypeError("grants_make_up_right must be a bool")


@dataclass(frozen=True, slots=True, kw_only=True)
class SwingDeficiencyOutcome:
    """Computed swing minimum-take deficiency volume, separate penalty/payment, and make-up grant."""

    deficiency_quantity: Decimal
    payment_amount: Decimal
    make_up_granted: Decimal
    currency: str | None = None
    unresolved: tuple[str, ...] = ()


def evaluate_swing_deficiency(
    cumulative_quantity: Decimal,
    min_cumulative: Decimal,
    rule: SwingDeficiencyRule,
    context: Any,
    *,
    carry_forward_offset: Decimal = Decimal("0"),
) -> SwingDeficiencyOutcome:
    """Compute net swing deficiency quantity and apply ``rule.payment_spec`` if configured."""
    raw_def = compute_deficiency_quantity(cumulative_quantity, min_cumulative)
    net_def = max(raw_def - carry_forward_offset, Decimal("0"))
    if net_def == Decimal("0"):
        return SwingDeficiencyOutcome(
            deficiency_quantity=Decimal("0"),
            payment_amount=Decimal("0"),
            make_up_granted=Decimal("0"),
            currency=rule.payment_spec.currency if rule.payment_spec is not None else None,
        )

    pay = Decimal("0")
    unres: tuple[str, ...] = ()
    ccy = rule.payment_spec.currency if rule.payment_spec is not None else None
    if rule.payment_spec is not None:
        amt, miss = rule.payment_spec.compute_payment(net_def, context)
        if miss or amt is None:
            unres = miss
        else:
            pay = amt

    return SwingDeficiencyOutcome(
        deficiency_quantity=net_def,
        payment_amount=pay,
        make_up_granted=net_def if rule.grants_make_up_right else Decimal("0"),
        currency=ccy,
        unresolved=unres,
    )

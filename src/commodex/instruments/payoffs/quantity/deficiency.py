"""Deficiency quantity ``Q_def = max(Q_min - Q_eligible, 0)`` separated from payment methodology (Section 19.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, _normalize_ccy, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffResult
from .base import BaseQuantityPayoff, QuantityBasis, QuantityEvaluation

__all__ = (
    "DeficiencyPaymentBasis",
    "DeficiencyPaymentSpec",
    "DeficiencyOutcome",
    "compute_deficiency_quantity",
    "DeficiencyQuantityPayoff",
)


class DeficiencyPaymentBasis(StrEnum):
    """Separately applicable contractual payment methodology applied to ``Q_def`` (Section 19.1)."""

    FIXED_RATE = "fixed_rate"  # Q_def * fixed_rate
    CONTRACT_PRICE_FRACTION = "contract_price_fraction"  # Q_def * P_contract * fraction
    REPLACEMENT_SPREAD = "replacement_spread"  # Q_def * max(P_replacement - P_contract, 0)
    EXTERNAL_RATE = "external_rate"  # Q_def * resolved(rate_key)


@dataclass(frozen=True, slots=True, kw_only=True)
class DeficiencyPaymentSpec:
    """Separate contractual payment methodology invoked on the computed deficiency quantity ``Q_def``."""

    basis: DeficiencyPaymentBasis
    currency: str
    fixed_rate: Decimal | None = None
    contract_price: Decimal | None = None
    contract_price_key: str | None = None
    price_fraction: Decimal = Decimal("1")
    replacement_price_key: str | None = None
    external_rate_key: str | None = None
    payment_cap: Decimal | None = None

    def __post_init__(self) -> None:
        b = self.basis if isinstance(self.basis, DeficiencyPaymentBasis) else DeficiencyPaymentBasis(str(self.basis))
        object.__setattr__(self, "basis", b)
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        if self.fixed_rate is not None:
            fr = _exact_decimal(self.fixed_rate, "fixed_rate")
            if fr < Decimal("0"):
                raise ValueError("fixed_rate must be >= 0")
            object.__setattr__(self, "fixed_rate", fr)
        if self.contract_price is not None:
            object.__setattr__(self, "contract_price", _exact_decimal(self.contract_price, "contract_price"))
        if self.contract_price_key is not None:
            object.__setattr__(self, "contract_price_key", _text(self.contract_price_key, "contract_price_key"))
        pf = _exact_decimal(self.price_fraction, "price_fraction")
        if pf < Decimal("0"):
            raise ValueError("price_fraction must be >= 0")
        object.__setattr__(self, "price_fraction", pf)
        if self.replacement_price_key is not None:
            object.__setattr__(
                self, "replacement_price_key", _text(self.replacement_price_key, "replacement_price_key")
            )
        if self.external_rate_key is not None:
            object.__setattr__(self, "external_rate_key", _text(self.external_rate_key, "external_rate_key"))
        if self.payment_cap is not None:
            pc = _exact_decimal(self.payment_cap, "payment_cap")
            if pc < Decimal("0"):
                raise ValueError("payment_cap must be >= 0")
            object.__setattr__(self, "payment_cap", pc)

        if b is DeficiencyPaymentBasis.FIXED_RATE and self.fixed_rate is None:
            raise ValueError("FIXED_RATE requires fixed_rate")
        if b is DeficiencyPaymentBasis.CONTRACT_PRICE_FRACTION and (
            self.contract_price is None and self.contract_price_key is None
        ):
            raise ValueError("CONTRACT_PRICE_FRACTION requires contract_price or contract_price_key")
        if b is DeficiencyPaymentBasis.REPLACEMENT_SPREAD and self.replacement_price_key is None:
            raise ValueError("REPLACEMENT_SPREAD requires replacement_price_key")
        if b is DeficiencyPaymentBasis.EXTERNAL_RATE and self.external_rate_key is None:
            raise ValueError("EXTERNAL_RATE requires external_rate_key")

    def compute_payment(self, deficiency_qty: Decimal, context: Any) -> tuple[Decimal | None, tuple[str, ...]]:
        q_def = _exact_decimal(deficiency_qty, "deficiency_qty")
        if q_def == Decimal("0"):
            return Decimal("0"), ()

        if self.basis is DeficiencyPaymentBasis.FIXED_RATE:
            assert self.fixed_rate is not None
            amt = q_def * self.fixed_rate
        elif self.basis is DeficiencyPaymentBasis.CONTRACT_PRICE_FRACTION:
            cp, ok = resolve_linear_input(
                context, self.contract_price_key, static_value=self.contract_price, is_parameter=True
            )
            if not ok or cp is None:
                return None, (self.contract_price_key or "contract_price",)
            amt = q_def * cp * self.price_fraction
        elif self.basis is DeficiencyPaymentBasis.REPLACEMENT_SPREAD:
            cp, ok_c = resolve_linear_input(
                context, self.contract_price_key, static_value=self.contract_price, is_parameter=True
            )
            rp, ok_r = resolve_linear_input(context, self.replacement_price_key)
            miss: list[str] = []
            if not ok_c or cp is None:
                miss.append(self.contract_price_key or "contract_price")
            if not ok_r or rp is None:
                miss.append(self.replacement_price_key or "replacement_price")
            if miss or cp is None or rp is None:
                return None, tuple(miss)
            amt = q_def * max(rp - cp, Decimal("0"))
        else:
            rt, ok = resolve_linear_input(context, self.external_rate_key)
            if not ok or rt is None:
                return None, (self.external_rate_key or "external_rate",)
            amt = q_def * rt

        if self.payment_cap is not None and amt > self.payment_cap:
            amt = self.payment_cap
        return amt, ()


@dataclass(frozen=True, slots=True, kw_only=True)
class DeficiencyOutcome:
    """Explicit separation between computed deficiency quantity ``Q_def`` and optional payment amount."""

    eligible_quantity: Decimal
    minimum_quantity: Decimal
    deficiency_quantity: Decimal
    unit: str
    payment_amount: Decimal | None = None
    currency: str | None = None
    payment_basis: DeficiencyPaymentBasis | None = None


def compute_deficiency_quantity(eligible_quantity: Decimal, minimum_quantity: Decimal) -> Decimal:
    """Compute exact minimum-quantity shortfall ``Q_def = max(Q_min - Q_eligible, 0)`` (Section 19.1)."""
    q_elig = _exact_decimal(eligible_quantity, "eligible_quantity")
    q_min = _exact_decimal(minimum_quantity, "minimum_quantity")
    if q_elig < Decimal("0") or q_min < Decimal("0"):
        raise ValueError("eligible_quantity and minimum_quantity must be >= 0")
    return max(q_min - q_elig, Decimal("0"))


@dataclass(frozen=True, kw_only=True)
class DeficiencyQuantityPayoff(BaseQuantityPayoff):
    """Computes ``Q_def = max(Q_min - Q_eligible, 0)`` and optionally applies a separate :class:`DeficiencyPaymentSpec`."""

    eligible_quantity: BaseQuantityPayoff
    minimum_quantity: Decimal
    payment_spec: DeficiencyPaymentSpec | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.eligible_quantity, BaseQuantityPayoff):
            raise TypeError("eligible_quantity must be a BaseQuantityPayoff")
        if self.eligible_quantity.quantity_unit != self.quantity_unit:
            raise ValueError("eligible_quantity unit must match quantity_unit")
        mq = _exact_decimal(self.minimum_quantity, "minimum_quantity")
        if mq < Decimal("0"):
            raise ValueError("minimum_quantity must be >= 0")
        object.__setattr__(self, "minimum_quantity", mq)
        if self.payment_spec is not None and not isinstance(self.payment_spec, DeficiencyPaymentSpec):
            raise TypeError("payment_spec must be a DeficiencyPaymentSpec or None")

    def resolve_quantity(self, context: Any) -> QuantityEvaluation:
        elig = self.eligible_quantity.resolve_quantity(context)
        if not elig.is_complete or elig.quantity is None:
            return QuantityEvaluation(
                is_complete=False,
                is_partial=elig.is_partial,
                unit=self.quantity_unit,
                basis=QuantityBasis.DEFICIENCY,
                unresolved=elig.unresolved,
            )
        q_def = compute_deficiency_quantity(elig.quantity, self.minimum_quantity)
        return QuantityEvaluation(
            is_complete=True,
            quantity=q_def,
            unit=self.quantity_unit,
            basis=QuantityBasis.DEFICIENCY,
            diagnostics=(
                f"eligible_quantity={format(elig.quantity.normalize(), 'f')}",
                f"minimum_quantity={format(self.minimum_quantity.normalize(), 'f')}",
                f"deficiency_quantity={format(q_def.normalize(), 'f')}",
            ),
        )

    def evaluate_deficiency(self, context: Any) -> DeficiencyOutcome | None:
        elig = self.eligible_quantity.resolve_quantity(context)
        if not elig.is_complete or elig.quantity is None:
            return None
        q_def = compute_deficiency_quantity(elig.quantity, self.minimum_quantity)
        if self.payment_spec is None:
            return DeficiencyOutcome(
                eligible_quantity=elig.quantity,
                minimum_quantity=self.minimum_quantity,
                deficiency_quantity=q_def,
                unit=self.quantity_unit,
            )
        pay_amt, miss = self.payment_spec.compute_payment(q_def, context)
        if miss or pay_amt is None:
            return None
        return DeficiencyOutcome(
            eligible_quantity=elig.quantity,
            minimum_quantity=self.minimum_quantity,
            deficiency_quantity=q_def,
            unit=self.quantity_unit,
            payment_amount=apply_rounding(pay_amt, self.rounding, unit=self.payment_spec.currency),
            currency=self.payment_spec.currency,
            payment_basis=self.payment_spec.basis,
        )

    def evaluate(self, context: Any) -> PayoffResult:
        if self.payment_spec is None:
            return super().evaluate(context)

        eval_mode = _extract_mode(context)
        qe = self.resolve_quantity(context)
        if not qe.is_complete or qe.quantity is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if qe.is_partial else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                currency=self.payment_spec.currency,
                unit=self.quantity_unit,
                unresolved_requirements=qe.unresolved,
            )

        pay_amt, p_miss = self.payment_spec.compute_payment(qe.quantity, context)
        if p_miss or pay_amt is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL,
                outcome_type=PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                quantity=qe.quantity,
                currency=self.payment_spec.currency,
                unit=self.quantity_unit,
                unresolved_requirements=p_miss,
                diagnostics=qe.diagnostics,
            )

        pay_amt = apply_rounding(pay_amt, self.rounding, unit=self.payment_spec.currency)
        qty_comp = PayoffResult(
            payoff_id=f"{self.payoff_id}:deficiency_quantity",
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.QUANTITY,
            mode=eval_mode,
            value=None,
            quantity=qe.quantity,
            unit=self.quantity_unit,
        )
        cash_comp = PayoffResult(
            payoff_id=f"{self.payoff_id}:deficiency_payment",
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=pay_amt,
            currency=self.payment_spec.currency,
            unit=self.payment_spec.currency,
            diagnostics=(f"payment_basis={self.payment_spec.basis.value}",),
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.COMPOSITE,
            mode=eval_mode,
            value=pay_amt,
            quantity=qe.quantity,
            currency=self.payment_spec.currency,
            unit=self.quantity_unit,
            component_results=(qty_comp, cash_comp),
            diagnostics=(f"payment_basis={self.payment_spec.basis.value}", *qe.diagnostics),
        )

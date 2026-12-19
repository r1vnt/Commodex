"""Freight Forward Agreement (FFA) payoff ``Pi = N_qty * (R_bar - K)`` (Section 23.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..averaging.arithmetic import compute_arithmetic_average
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseFreightPayoff, FreightQuantityBasis

__all__ = ("FreightForwardAgreementPayoff",)


@dataclass(frozen=True, kw_only=True)
class FreightForwardAgreementPayoff(BaseFreightPayoff):
    """FFA settlement: ``Q * (R_bar - K) * (1 - commission_rate)``.

    Supports daily charter-rate FFAs (``N_days * (R_bar - K)``), voyage tonne FFAs
    (``Q_tonnes * (R_bar - K)``), or index-multiplier FFAs, using either a pre-averaged
    ``reference_rate_key`` or a sequence of Baltic/route fixing keys ``route_rate_keys``.
    """

    agreed_rate: Decimal  # Contract rate K
    reference_rate_key: str | None = None
    route_rate_keys: tuple[str, ...] = ()
    contract_quantity: Decimal | None = Decimal("1")  # e.g. N_days or cargo tonnes
    contract_quantity_key: str | None = None
    commission_rate: Decimal = Decimal("0")  # Optional brokerage/address commission in [0, 1)
    route_code: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "agreed_rate", _exact_decimal(self.agreed_rate, "agreed_rate"))
        if self.reference_rate_key is not None:
            object.__setattr__(self, "reference_rate_key", _text(self.reference_rate_key, "reference_rate_key"))
        rks = tuple(_text(k, "route_rate_key") for k in self.route_rate_keys)
        object.__setattr__(self, "route_rate_keys", rks)
        if self.reference_rate_key is None and not rks:
            raise ValueError("FreightForwardAgreementPayoff requires reference_rate_key or route_rate_keys")
        if self.contract_quantity is not None:
            cq = _exact_decimal(self.contract_quantity, "contract_quantity")
            if cq < Decimal("0"):
                raise ValueError("contract_quantity must be >= 0")
            object.__setattr__(self, "contract_quantity", cq)
        if self.contract_quantity_key is not None:
            object.__setattr__(self, "contract_quantity_key", _text(self.contract_quantity_key, "contract_quantity_key"))
        if self.contract_quantity is None and self.contract_quantity_key is None:
            raise ValueError("FreightForwardAgreementPayoff requires contract_quantity or contract_quantity_key")
        cr = _exact_decimal(self.commission_rate, "commission_rate")
        if cr < Decimal("0") or cr >= Decimal("1"):
            raise ValueError("commission_rate must lie in [0, 1)")
        object.__setattr__(self, "commission_rate", cr)
        if self.route_code is not None:
            object.__setattr__(self, "route_code", _text(self.route_code, "route_code"))

    def get_underlying_references(self) -> tuple[str, ...]:
        if self.route_rate_keys:
            return tuple(dict.fromkeys(self.route_rate_keys))
        assert self.reference_rate_key is not None
        return (self.reference_rate_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return tuple(
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:rate:{ref}",
                dependency_kind="observable",
                target_reference=ref,
            )
            for ref in self.get_underlying_references()
        )

    def _resolve_settlement_rate(self, context: Any) -> tuple[Decimal | None, int, tuple[str, ...]]:
        if self.route_rate_keys:
            obs: list[Decimal] = []
            missing: list[str] = []
            for k in self.route_rate_keys:
                v, ok = resolve_linear_input(context, k)
                if ok and v is not None:
                    obs.append(v)
                else:
                    missing.append(k)
            if missing:
                return None, len(obs), tuple(missing)
            return compute_arithmetic_average(obs).value, len(obs), ()
        v, ok = resolve_linear_input(context, self.reference_rate_key)
        if not ok or v is None:
            return None, 0, (self.reference_rate_key or "reference_rate",)
        return v, 1, ()

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        r_bar, resolved_count, r_miss = self._resolve_settlement_rate(context)
        qty, ok_q = resolve_linear_input(
            context,
            self.contract_quantity_key,
            static_value=None if self.contract_quantity_key is not None else self.contract_quantity,
            is_parameter=True,
        )
        missing = [*r_miss, *([] if (ok_q and qty is not None) else [self.contract_quantity_key or "contract_quantity"])]
        if missing or r_bar is None or qty is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if resolved_count > 0 else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(missing)),
            )

        diff = r_bar - self.agreed_rate
        gross = qty * diff
        net = gross * (Decimal("1") - self.commission_rate)
        signed = apply_rounding(
            net * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=qty * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"quantity_basis={self.quantity_basis.value}",
                f"settlement_rate={format(r_bar.normalize(), 'f')}",
                f"agreed_rate={format(self.agreed_rate.normalize(), 'f')}",
            ),
        )

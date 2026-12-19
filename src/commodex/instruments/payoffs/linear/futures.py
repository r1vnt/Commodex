"""Futures linear payoff guarding against double-discharging previously settled variation (Section 7.4)."""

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
    apply_cap_floor,
    apply_quotation_scale,
    build_linear_result,
    resolve_linear_input,
    validate_contract_multiplier,
)

__all__ = ("FuturesPayoff",)


@dataclass(frozen=True, kw_only=True)
class FuturesPayoff(BaseLinearPayoff):
    """Listed futures settlement payoff respecting prior variation settlement (Section 7.4).

    When ``prior_variation_settled=True`` (standard cleared futures), final or daily settlement
    MUST reference ``prior_settlement_key`` / ``prior_settlement_price`` (``F_{t-1}``) and NEVER
    re-discharge the original ``entry_price`` to expiry payoff.
    """

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.LINEAR, PayoffCapability.SCALAR, PayoffCapability.STATE_DEPENDENT}
    )

    settlement_price_key: str
    contract_count: Decimal
    contract_multiplier: Decimal
    prior_settlement_key: str | None = None
    prior_settlement_price: Decimal | None = None
    entry_price: Decimal | None = None
    entry_price_key: str | None = None
    prior_variation_settled: bool = True
    price_unit: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "settlement_price_key", _text(self.settlement_price_key, "settlement_price_key"))
        cnt = _exact_decimal(self.contract_count, "contract_count")
        if cnt < Decimal("0"):
            raise ValueError(f"contract_count must be >= 0 (got {cnt}); use direction for short exposure")
        object.__setattr__(self, "contract_count", cnt)
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        if self.prior_settlement_key is not None:
            object.__setattr__(self, "prior_settlement_key", _text(self.prior_settlement_key, "prior_settlement_key"))
        if self.prior_settlement_price is not None:
            object.__setattr__(self, "prior_settlement_price", _exact_decimal(self.prior_settlement_price, "prior_settlement_price"))
        if self.entry_price is not None:
            object.__setattr__(self, "entry_price", _exact_decimal(self.entry_price, "entry_price"))
        if self.entry_price_key is not None:
            object.__setattr__(self, "entry_price_key", _text(self.entry_price_key, "entry_price_key"))
        if not isinstance(self.prior_variation_settled, bool):
            raise TypeError("prior_variation_settled must be a bool")

        # Strict guard against double discharge (Section 7.4)
        if self.prior_variation_settled:
            if self.prior_settlement_key is None and self.prior_settlement_price is None:
                raise ValueError(
                    "FuturesPayoff with prior_variation_settled=True requires prior_settlement_key or "
                    "prior_settlement_price (must not re-discharge entry_price after prior variation settlements)"
                )
        else:
            if self.entry_price is None and self.entry_price_key is None:
                raise ValueError(
                    "FuturesPayoff with prior_variation_settled=False requires entry_price or entry_price_key"
                )

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:settlement_price",
                dependency_kind="observable",
                target_reference=self.settlement_price_key,
            )
        ]
        if self.prior_variation_settled and self.prior_settlement_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:prior_settlement",
                    dependency_kind="observable",
                    target_reference=self.prior_settlement_key,
                )
            )
        elif not self.prior_variation_settled and self.entry_price_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:entry_price",
                    dependency_kind="parameter",
                    target_reference=self.entry_price_key,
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

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        missing: list[str] = []

        curr, ok_c = resolve_linear_input(context, self.settlement_price_key, expected_unit=self.price_unit)
        if not ok_c or curr is None:
            missing.append(self.settlement_price_key)

        if self.prior_variation_settled:
            # Never fall back to entry_price!
            ref, ok_r = resolve_linear_input(
                context,
                self.prior_settlement_key,
                static_value=self.prior_settlement_price,
                expected_unit=self.price_unit,
            )
            ref_label = self.prior_settlement_key or "prior_settlement_price"
        else:
            ref, ok_r = resolve_linear_input(
                context,
                self.entry_price_key,
                static_value=self.entry_price,
                expected_unit=self.price_unit,
                is_parameter=True,
            )
            ref_label = self.entry_price_key or "entry_price"

        if not ok_r or ref is None:
            missing.append(ref_label)

        if missing:
            return build_linear_result(
                payoff_id=self.payoff_id,
                mode=mode,
                signed_value=None,
                currency=self.output_currency,
                status=EvaluationStatus.UNRESOLVED,
                unresolved=tuple(missing),
            )

        assert curr is not None and ref is not None
        self._validate_price_sign(curr, "settlement price")
        self._validate_price_sign(ref, "reference settlement price")

        curr_s = apply_cap_floor(apply_quotation_scale(curr, self.quotation_scale), self.cap_floor, target="price")
        ref_s = apply_quotation_scale(ref, self.quotation_scale)
        total_qty = self.contract_count * self.contract_multiplier
        raw = total_qty * (curr_s - ref_s)

        final, fx_missing = self._finalize_amount(raw, context)
        if fx_missing:
            return build_linear_result(
                payoff_id=self.payoff_id,
                mode=mode,
                signed_value=None,
                currency=self.output_currency,
                quantity=total_qty,
                status=EvaluationStatus.UNRESOLVED,
                unresolved=fx_missing,
            )

        basis_diag = "reference_basis=prior_variation_settlement" if self.prior_variation_settled else "reference_basis=entry_price"
        return build_linear_result(
            payoff_id=self.payoff_id,
            mode=mode,
            signed_value=final,
            currency=self.output_currency,
            quantity=total_qty,
            diagnostics=(basis_diag,),
        )

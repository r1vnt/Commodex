"""Implied-volatility-linked payoff consuming externally supplied volatility observations (Section 17.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...observables.volatility import (
    VolatilityModelConvention,
    VolatilityObservation,
    VolatilityQuoteScale,
)
from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import (
    RoundingConfig,
    _extract_mode,
    _normalize_ccy,
    apply_rounding,
    resolve_linear_input,
    validate_contract_multiplier,
)
from ..primitives.types import _exact_decimal
from ..spread.base import SpreadPayoffMode
from ..types import PayoffDependency, PayoffResult
from ..vanilla.base import OptionPositionSide
from ..vanilla.intrinsic import call_intrinsic_per_unit, put_intrinsic_per_unit
from ..variance.base import VarianceQuotationBasis, convert_volatility_to_quote_basis

__all__ = ("ImpliedVolatilityLinkedPayoff",)


@dataclass(frozen=True, kw_only=True)
class ImpliedVolatilityLinkedPayoff(NonLinearPayoff):
    """Payoff linked to an externally supplied implied-volatility index or observation.

    Never calibrates or inverts implied volatility internally; validates model convention
    and quotation scale when a typed :class:`VolatilityObservation` is supplied.
    """

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.TERMINAL,
            PayoffCapability.SCALAR,
        }
    )

    implied_vol_key: str
    volatility_strike: Decimal
    currency: str
    mode: SpreadPayoffMode = SpreadPayoffMode.CALL
    quote_basis: VarianceQuotationBasis = VarianceQuotationBasis.VOLATILITY_POINT
    expected_model_convention: VolatilityModelConvention | None = None
    notional: Decimal = Decimal("1")
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "implied_vol_key", _text(self.implied_vol_key, "implied_vol_key"))
        kv = _exact_decimal(self.volatility_strike, "volatility_strike")
        if kv < Decimal("0"):
            raise ValueError(f"volatility_strike must be >= 0 (got {kv})")
        object.__setattr__(self, "volatility_strike", kv)
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        m = self.mode if isinstance(self.mode, SpreadPayoffMode) else SpreadPayoffMode(str(self.mode))
        object.__setattr__(self, "mode", m)
        qb = (
            self.quote_basis
            if isinstance(self.quote_basis, VarianceQuotationBasis)
            else VarianceQuotationBasis(str(self.quote_basis))
        )
        if not qb.is_volatility:
            raise ValueError(
                f"ImpliedVolatilityLinkedPayoff requires VOLATILITY_UNIT or VOLATILITY_POINT (got {qb.value!r})"
            )
        object.__setattr__(self, "quote_basis", qb)
        if self.expected_model_convention is not None:
            mc = (
                self.expected_model_convention
                if isinstance(self.expected_model_convention, VolatilityModelConvention)
                else VolatilityModelConvention(str(self.expected_model_convention))
            )
            object.__setattr__(self, "expected_model_convention", mc)
        n = _exact_decimal(self.notional, "notional")
        if n < Decimal("0"):
            raise ValueError("notional must be >= 0")
        object.__setattr__(self, "notional", n)
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.implied_vol_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:implied_vol",
                dependency_kind="external_volatility_observable",
                target_reference=self.implied_vol_key,
            ),
        )

    def _resolve_quoted_iv(self, context: Any) -> Decimal | None:
        raw: Any = context.get(self.implied_vol_key) if isinstance(context, Mapping) else None
        if isinstance(raw, VolatilityObservation):
            if (
                self.expected_model_convention is not None
                and raw.model_convention is not self.expected_model_convention
            ):
                raise ValueError(
                    f"VolatilityObservation model_convention {raw.model_convention.value!r} "
                    f"does not match expected {self.expected_model_convention.value!r}"
                )
            dec_val = (
                raw.value / Decimal("100")
                if raw.quote_scale is VolatilityQuoteScale.PERCENT
                else raw.value
            )
            return convert_volatility_to_quote_basis(dec_val, self.quote_basis)

        val, ok = resolve_linear_input(context, self.implied_vol_key)
        if not ok or val is None:
            return None
        if val < Decimal("0"):
            raise ValueError(f"Implied volatility cannot be negative (got {val})")
        return val

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        iv = self._resolve_quoted_iv(context)
        if iv is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.implied_vol_key,),
            )

        if self.mode is SpreadPayoffMode.LINEAR:
            per_unit = iv - self.volatility_strike
        elif self.mode is SpreadPayoffMode.CALL:
            per_unit = call_intrinsic_per_unit(iv, self.volatility_strike)
        else:
            per_unit = put_intrinsic_per_unit(iv, self.volatility_strike)

        eff_notional = self.notional * self.contract_multiplier
        signed = apply_rounding(
            eff_notional * per_unit * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=eff_notional,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"quote_basis={self.quote_basis.value}",
                f"implied_vol={format(iv.normalize(), 'f')}",
                f"volatility_strike={format(self.volatility_strike.normalize(), 'f')}",
            ),
        )

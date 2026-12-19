"""Volatility swap payoff ``Pi = N_vol * (sqrt(RV) - K_vol)`` with explicit volatility quotation scale (Section 17.3)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import RoundingConfig, _extract_mode, _normalize_ccy, apply_rounding, validate_contract_multiplier
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from ..vanilla.base import OptionPositionSide
from ..variance.base import VarianceMethodology, VarianceQuotationBasis, extract_price_points
from .realised_volatility import compute_realised_volatility

__all__ = ("VolatilitySwapPayoff",)


@dataclass(frozen=True, kw_only=True)
class VolatilitySwapPayoff(NonLinearPayoff):
    """Volatility swap ``Pi = N_vol * (sqrt(RV) - K_vol)``.

    Strictly enforces ``quote_basis`` in ``(VOLATILITY_UNIT, VOLATILITY_POINT)`` so volatility
    strikes and multipliers cannot be conflated with variance units or variance points.
    """

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.SCALAR,
        }
    )

    series_key: str
    volatility_strike: Decimal
    currency: str
    methodology: VarianceMethodology = VarianceMethodology()
    quote_basis: VarianceQuotationBasis = VarianceQuotationBasis.VOLATILITY_UNIT
    notional: Decimal = Decimal("1")
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    overnight_flags_key: str | None = None
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "series_key", _text(self.series_key, "series_key"))
        kv = _exact_decimal(self.volatility_strike, "volatility_strike")
        if kv < Decimal("0"):
            raise ValueError(f"volatility_strike must be >= 0 (got {kv})")
        object.__setattr__(self, "volatility_strike", kv)
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        if not isinstance(self.methodology, VarianceMethodology):
            raise TypeError("methodology must be a VarianceMethodology")
        qb = (
            self.quote_basis
            if isinstance(self.quote_basis, VarianceQuotationBasis)
            else VarianceQuotationBasis(str(self.quote_basis))
        )
        if not qb.is_volatility:
            raise ValueError(
                f"VolatilitySwapPayoff requires quote_basis in (VOLATILITY_UNIT, VOLATILITY_POINT), got {qb.value!r}"
            )
        object.__setattr__(self, "quote_basis", qb)
        n = _exact_decimal(self.notional, "notional")
        if n < Decimal("0"):
            raise ValueError(f"notional must be >= 0 (got {n})")
        object.__setattr__(self, "notional", n)
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.series_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:series",
                dependency_kind="observation_series",
                target_reference=self.series_key,
            ),
        )

    def _adjust_quoted_vol(self, quoted_vol: Decimal) -> tuple[Decimal, tuple[str, ...]]:
        return quoted_vol, ()

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        pts = extract_price_points(context, self.series_key)
        if pts is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.series_key,),
            )

        ov_flags = (
            context.get(self.overnight_flags_key)
            if (self.overnight_flags_key and isinstance(context, Mapping))
            else None
        )
        vol_res = compute_realised_volatility(
            self.series_key,
            pts,
            self.methodology,
            quote_basis=self.quote_basis,
            overnight_flags=ov_flags,
        )
        if not vol_res.is_complete or vol_res.quoted_volatility is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if vol_res.is_partial else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.series_key,),
                diagnostics=vol_res.diagnostics,
            )

        eff_vol, adj_diags = self._adjust_quoted_vol(vol_res.quoted_volatility)
        eff_notional = self.notional * self.contract_multiplier
        signed = apply_rounding(
            eff_notional * (eff_vol - self.volatility_strike) * self.position_side.sign,
            self.rounding,
            unit=self.currency,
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
                f"quoted_vol={format(vol_res.quoted_volatility.normalize(), 'f')}",
                f"effective_vol={format(eff_vol.normalize(), 'f')}",
                f"volatility_strike={format(self.volatility_strike.normalize(), 'f')}",
                *adj_diags,
                *vol_res.diagnostics,
            ),
        )

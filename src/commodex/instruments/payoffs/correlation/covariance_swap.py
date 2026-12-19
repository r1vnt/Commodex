"""Covariance swap payoff ``Pi = N_cov * (Cov_hat - K_cov)`` with explicit variance-unit/point scale (Section 17.1)."""

from __future__ import annotations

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
from ..variance.base import VarianceQuotationBasis, convert_variance_to_quote_basis, extract_price_points
from .covariance import compute_realised_covariance
from .realised_correlation import CorrelationMethodology

__all__ = ("CovarianceSwapPayoff",)


@dataclass(frozen=True, kw_only=True)
class CovarianceSwapPayoff(NonLinearPayoff):
    """Realised covariance swap ``Pi = N_cov * (Cov_hat - K_cov)`` (note: covariance can be negative)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.MULTI_ASSET,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.SCALAR,
        }
    )

    series_1_key: str
    series_2_key: str
    covariance_strike: Decimal
    currency: str
    methodology: CorrelationMethodology = CorrelationMethodology()
    quote_basis: VarianceQuotationBasis = VarianceQuotationBasis.VARIANCE_UNIT
    notional: Decimal = Decimal("1")
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "series_1_key", _text(self.series_1_key, "series_1_key"))
        object.__setattr__(self, "series_2_key", _text(self.series_2_key, "series_2_key"))
        object.__setattr__(self, "covariance_strike", _exact_decimal(self.covariance_strike, "covariance_strike"))
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        if not isinstance(self.methodology, CorrelationMethodology):
            raise TypeError("methodology must be a CorrelationMethodology")
        qb = (
            self.quote_basis
            if isinstance(self.quote_basis, VarianceQuotationBasis)
            else VarianceQuotationBasis(str(self.quote_basis))
        )
        if not qb.is_variance:
            raise ValueError(
                f"CovarianceSwapPayoff requires VARIANCE_UNIT or VARIANCE_POINT (got {qb.value!r})"
            )
        object.__setattr__(self, "quote_basis", qb)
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
        return tuple(dict.fromkeys((self.series_1_key, self.series_2_key)))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:series_1",
                dependency_kind="observation_series",
                target_reference=self.series_1_key,
            ),
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:series_2",
                dependency_kind="observation_series",
                target_reference=self.series_2_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        p1 = extract_price_points(context, self.series_1_key)
        p2 = extract_price_points(context, self.series_2_key)
        missing: list[str] = []
        if p1 is None:
            missing.append(self.series_1_key)
        if p2 is None:
            missing.append(self.series_2_key)
        if missing or p1 is None or p2 is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if (p1 is not None or p2 is not None) else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        cres = compute_realised_covariance(self.series_1_key, p1, self.series_2_key, p2, self.methodology)
        if not cres.is_complete or cres.annualised_covariance is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if cres.is_partial else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.series_1_key, self.series_2_key),
                diagnostics=cres.diagnostics,
            )

        quoted_cov = convert_variance_to_quote_basis(cres.annualised_covariance, self.quote_basis)
        eff_notional = self.notional * self.contract_multiplier
        signed = apply_rounding(
            eff_notional * (quoted_cov - self.covariance_strike) * self.position_side.sign,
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
                f"quoted_covariance={format(quoted_cov.normalize(), 'f')}",
                f"covariance_strike={format(self.covariance_strike.normalize(), 'f')}",
                *cres.diagnostics,
            ),
        )

"""Pairwise realised correlation payoff (Section 17.1 & 17.4)."""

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
from ..variance.base import extract_price_points
from .realised_correlation import (
    CorrelationMethodology,
    CorrelationQuotationBasis,
    compute_realised_correlation,
    convert_correlation_to_quote_basis,
)

__all__ = ("PairwiseCorrelationPayoff",)


@dataclass(frozen=True, kw_only=True)
class PairwiseCorrelationPayoff(NonLinearPayoff):
    """Payoff returning realised pairwise correlation ``N_rho * rho_hat`` between two aligned series."""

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
    currency: str
    methodology: CorrelationMethodology = CorrelationMethodology()
    quote_basis: CorrelationQuotationBasis = CorrelationQuotationBasis.DECIMAL
    notional: Decimal = Decimal("1")
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "series_1_key", _text(self.series_1_key, "series_1_key"))
        object.__setattr__(self, "series_2_key", _text(self.series_2_key, "series_2_key"))
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        if not isinstance(self.methodology, CorrelationMethodology):
            raise TypeError("methodology must be a CorrelationMethodology")
        qb = (
            self.quote_basis
            if isinstance(self.quote_basis, CorrelationQuotationBasis)
            else CorrelationQuotationBasis(str(self.quote_basis))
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

        res = compute_realised_correlation(self.series_1_key, p1, self.series_2_key, p2, self.methodology)
        if not res.is_complete or res.correlation is None:
            status = (
                EvaluationStatus.INVALID
                if res.is_invalid
                else (EvaluationStatus.PARTIAL if res.is_partial else EvaluationStatus.UNRESOLVED)
            )
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=status,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=() if res.is_invalid else (self.series_1_key, self.series_2_key),
                diagnostics=res.diagnostics,
            )

        quoted_rho = convert_correlation_to_quote_basis(res.correlation, self.quote_basis)
        eff_notional = self.notional * self.contract_multiplier
        signed = apply_rounding(
            eff_notional * quoted_rho * self.position_side.sign, self.rounding, unit=self.currency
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
                f"quoted_correlation={format(quoted_rho.normalize(), 'f')}",
                *res.diagnostics,
            ),
        )

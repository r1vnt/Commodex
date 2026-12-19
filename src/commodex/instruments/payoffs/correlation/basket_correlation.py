"""Basket equicorrelation ``rho_hat = sum_{i<j} w_i w_j rho_ij / sum_{i<j} w_i w_j`` (Section 17.1 & 17.4)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...observables.returns import PricePoint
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

__all__ = (
    "BasketCorrelationMember",
    "BasketCorrelationResult",
    "compute_basket_correlation",
    "BasketCorrelationPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class BasketCorrelationMember:
    """Single asset inside a multi-asset basket correlation structure."""

    asset_id: str
    series_key: str
    weight: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        object.__setattr__(self, "asset_id", _text(self.asset_id, "asset_id"))
        object.__setattr__(self, "series_key", _text(self.series_key, "series_key"))
        w = _exact_decimal(self.weight, "weight")
        if w <= Decimal("0"):
            raise ValueError(f"BasketCorrelationMember weight must be > 0 (got {w})")
        object.__setattr__(self, "weight", w)


@dataclass(frozen=True, slots=True, kw_only=True)
class BasketCorrelationResult:
    """Weighted average pairwise correlation across all ``i < j`` pairs."""

    is_complete: bool
    is_partial: bool
    is_invalid: bool = False
    basket_correlation: Decimal | None = None
    pairwise_correlations: tuple[tuple[str, str, Decimal], ...] = ()
    diagnostics: tuple[str, ...] = ()


def compute_basket_correlation(
    members: Sequence[BasketCorrelationMember],
    series_by_id: dict[str, Sequence[PricePoint]],
    methodology: CorrelationMethodology | None = None,
) -> BasketCorrelationResult:
    """Compute weighted average pairwise realised correlation across ``members``."""
    ms = tuple(members)
    if len(ms) < 2:
        raise ValueError("Basket correlation requires at least 2 members")

    meth = methodology if methodology is not None else CorrelationMethodology()
    pair_vals: list[tuple[str, str, Decimal]] = []
    num = Decimal("0")
    den = Decimal("0")

    for i in range(len(ms)):
        for j in range(i + 1, len(ms)):
            m1, m2 = ms[i], ms[j]
            res = compute_realised_correlation(
                m1.asset_id, series_by_id[m1.asset_id], m2.asset_id, series_by_id[m2.asset_id], meth
            )
            if not res.is_complete or res.correlation is None:
                return BasketCorrelationResult(
                    is_complete=False,
                    is_partial=res.is_partial or (len(pair_vals) > 0),
                    is_invalid=res.is_invalid,
                    pairwise_correlations=tuple(pair_vals),
                    diagnostics=(f"failed_pair={m1.asset_id}:{m2.asset_id}", *res.diagnostics),
                )
            w_pair = m1.weight * m2.weight
            num += w_pair * res.correlation
            den += w_pair
            pair_vals.append((m1.asset_id, m2.asset_id, res.correlation))

    return BasketCorrelationResult(
        is_complete=True,
        is_partial=False,
        basket_correlation=num / den,
        pairwise_correlations=tuple(pair_vals),
        diagnostics=(f"pair_count={len(pair_vals)}",),
    )


@dataclass(frozen=True, kw_only=True)
class BasketCorrelationPayoff(NonLinearPayoff):
    """Multi-asset basket correlation payoff returning ``N_rho * rho_basket``."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.MULTI_ASSET,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.SCALAR,
        }
    )

    members: tuple[BasketCorrelationMember, ...]
    currency: str
    methodology: CorrelationMethodology = CorrelationMethodology()
    quote_basis: CorrelationQuotationBasis = CorrelationQuotationBasis.DECIMAL
    notional: Decimal = Decimal("1")
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        ms = tuple(self.members)
        if len(ms) < 2:
            raise ValueError("BasketCorrelationPayoff requires at least 2 members")
        seen: set[str] = set()
        for m in ms:
            if not isinstance(m, BasketCorrelationMember):
                raise TypeError("All members must be BasketCorrelationMember instances")
            if m.asset_id in seen:
                raise ValueError(f"Duplicate asset_id: {m.asset_id!r}")
            seen.add(m.asset_id)
        object.__setattr__(self, "members", ms)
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
        return tuple(dict.fromkeys(m.series_key for m in self.members))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return tuple(
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:member:{m.asset_id}",
                dependency_kind="observation_series",
                target_reference=m.series_key,
            )
            for m in self.members
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        series_map: dict[str, tuple[PricePoint, ...]] = {}
        missing: list[str] = []
        for m in self.members:
            pts = extract_price_points(context, m.series_key)
            if pts is None:
                missing.append(m.series_key)
            else:
                series_map[m.asset_id] = pts
        if missing:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if series_map else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(missing)),
            )

        bres = compute_basket_correlation(self.members, series_map, self.methodology)
        if not bres.is_complete or bres.basket_correlation is None:
            status = (
                EvaluationStatus.INVALID
                if bres.is_invalid
                else (EvaluationStatus.PARTIAL if bres.is_partial else EvaluationStatus.UNRESOLVED)
            )
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=status,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=() if bres.is_invalid else self.get_underlying_references(),
                diagnostics=bres.diagnostics,
            )

        quoted = convert_correlation_to_quote_basis(bres.basket_correlation, self.quote_basis)
        eff_notional = self.notional * self.contract_multiplier
        signed = apply_rounding(
            eff_notional * quoted * self.position_side.sign, self.rounding, unit=self.currency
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
                f"basket_correlation={format(quoted.normalize(), 'f')}",
                *bres.diagnostics,
            ),
        )

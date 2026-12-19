"""Correlation swap payoff ``Pi = N_rho * (rho_hat - K_rho)`` for pairwise or basket correlation (Section 17.4)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ..base import NonLinearPayoff, PayoffCapability
from ..cliquet.base import clip_return
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import RoundingConfig, _extract_mode, _normalize_ccy, apply_rounding, validate_contract_multiplier
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from ..vanilla.base import OptionPositionSide
from ..variance.base import extract_price_points
from .basket_correlation import BasketCorrelationMember, compute_basket_correlation
from .realised_correlation import (
    CorrelationMethodology,
    CorrelationQuotationBasis,
    compute_realised_correlation,
    convert_correlation_to_quote_basis,
)

__all__ = ("CorrelationSwapPayoff",)


@dataclass(frozen=True, kw_only=True)
class CorrelationSwapPayoff(NonLinearPayoff):
    """Pairwise or multi-asset basket correlation swap ``Pi = N_rho * (rho_hat - K_rho)`` (Section 17.4)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.MULTI_ASSET,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.SCALAR,
        }
    )

    members: tuple[BasketCorrelationMember, ...]
    correlation_strike: Decimal
    currency: str
    methodology: CorrelationMethodology = CorrelationMethodology()
    quote_basis: CorrelationQuotationBasis = CorrelationQuotationBasis.DECIMAL
    correlation_floor: Decimal | None = None
    correlation_cap: Decimal | None = None
    notional: Decimal = Decimal("1")
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        ms = tuple(self.members)
        if len(ms) < 2:
            raise ValueError("CorrelationSwapPayoff requires at least 2 members")
        seen: set[str] = set()
        for m in ms:
            if not isinstance(m, BasketCorrelationMember):
                raise TypeError("All members must be BasketCorrelationMember instances")
            if m.asset_id in seen:
                raise ValueError(f"Duplicate member asset_id: {m.asset_id!r}")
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
        bound = Decimal("1") if qb is CorrelationQuotationBasis.DECIMAL else Decimal("100")

        ks = _exact_decimal(self.correlation_strike, "correlation_strike")
        if ks < -bound or ks > bound:
            raise ValueError(
                f"correlation_strike ({ks}) must lie within [{-bound}, {bound}] for quote_basis={qb.value!r}"
            )
        object.__setattr__(self, "correlation_strike", ks)

        cf = _exact_decimal(self.correlation_floor, "correlation_floor") if self.correlation_floor is not None else None
        cc = _exact_decimal(self.correlation_cap, "correlation_cap") if self.correlation_cap is not None else None
        if cf is not None and (cf < -bound or cf > bound):
            raise ValueError(f"correlation_floor ({cf}) out of bounds [{-bound}, {bound}]")
        if cc is not None and (cc < -bound or cc > bound):
            raise ValueError(f"correlation_cap ({cc}) out of bounds [{-bound}, {bound}]")
        if cf is not None and cc is not None and cf > cc:
            raise ValueError("correlation_floor cannot exceed correlation_cap")
        object.__setattr__(self, "correlation_floor", cf)
        object.__setattr__(self, "correlation_cap", cc)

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

    @classmethod
    def pairwise(
        cls,
        *,
        payoff_id: str,
        series_1_key: str,
        series_2_key: str,
        correlation_strike: Decimal,
        currency: str,
        methodology: CorrelationMethodology = CorrelationMethodology(),
        quote_basis: CorrelationQuotationBasis = CorrelationQuotationBasis.DECIMAL,
        notional: Decimal = Decimal("1"),
        **kwargs: Any,
    ) -> CorrelationSwapPayoff:
        """Convenience constructor for a two-asset pairwise correlation swap."""
        return cls(
            payoff_id=payoff_id,
            members=(
                BasketCorrelationMember(asset_id="asset_1", series_key=series_1_key),
                BasketCorrelationMember(asset_id="asset_2", series_key=series_2_key),
            ),
            correlation_strike=correlation_strike,
            currency=currency,
            methodology=methodology,
            quote_basis=quote_basis,
            notional=notional,
            **kwargs,
        )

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
        series_map = {}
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

        if len(self.members) == 2:
            m1, m2 = self.members
            pres = compute_realised_correlation(
                m1.asset_id, series_map[m1.asset_id], m2.asset_id, series_map[m2.asset_id], self.methodology
            )
            is_complete, is_partial, is_invalid = pres.is_complete, pres.is_partial, pres.is_invalid
            dec_rho = pres.correlation
            diags = pres.diagnostics
        else:
            bres = compute_basket_correlation(self.members, series_map, self.methodology)
            is_complete, is_partial, is_invalid = bres.is_complete, bres.is_partial, bres.is_invalid
            dec_rho = bres.basket_correlation
            diags = bres.diagnostics

        if not is_complete or dec_rho is None:
            status = (
                EvaluationStatus.INVALID
                if is_invalid
                else (EvaluationStatus.PARTIAL if is_partial else EvaluationStatus.UNRESOLVED)
            )
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=status,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=() if is_invalid else self.get_underlying_references(),
                diagnostics=diags,
            )

        quoted_rho = convert_correlation_to_quote_basis(dec_rho, self.quote_basis)
        eff_rho = clip_return(quoted_rho, floor=self.correlation_floor, cap=self.correlation_cap)
        eff_notional = self.notional * self.contract_multiplier
        signed = apply_rounding(
            eff_notional * (eff_rho - self.correlation_strike) * self.position_side.sign,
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
                f"quoted_correlation={format(quoted_rho.normalize(), 'f')}",
                f"effective_correlation={format(eff_rho.normalize(), 'f')}",
                f"correlation_strike={format(self.correlation_strike.normalize(), 'f')}",
                *diags,
            ),
        )

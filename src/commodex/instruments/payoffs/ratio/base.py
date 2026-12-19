"""Shared immutable base for commodity ratio payoffs ``R = (a * S_1) / (b * S_2)`` (Section 15)."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, ClassVar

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
from ..primitives.dimensional import are_units_compatible, validate_unit_string
from ..primitives.types import _exact_decimal
from ..spread.base import SpreadPayoffMode
from ..spread.normalisation import LegNormalisationSpec, normalise_leg_price
from ..types import PayoffDependency, PayoffResult
from ..vanilla.base import OptionPositionSide
from ..vanilla.intrinsic import call_intrinsic_per_unit, put_intrinsic_per_unit
from .denominator_policy import (
    DenominatorEvaluation,
    DenominatorPolicy,
    evaluate_ratio_quotient,
)

__all__ = (
    "RatioLegSpec",
    "RatioLevelEvaluation",
    "BaseRatioPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RatioLegSpec:
    """Explicit numerator or denominator specification with mandatory unit and optional currency/normalisation."""

    leg_id: str
    observable_key: str
    unit: str
    coefficient: Decimal = Decimal("1")
    currency: str | None = None
    normalisation: LegNormalisationSpec | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "leg_id", _text(self.leg_id, "leg_id"))
        object.__setattr__(self, "observable_key", _text(self.observable_key, "observable_key"))
        u = _text(self.unit, "unit")
        validate_unit_string(u)
        object.__setattr__(self, "unit", u)
        c = _exact_decimal(self.coefficient, "coefficient")
        if c == Decimal("0"):
            raise ValueError("RatioLegSpec coefficient cannot be zero")
        object.__setattr__(self, "coefficient", c)
        if self.currency is not None:
            object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        if self.normalisation is not None and not isinstance(self.normalisation, LegNormalisationSpec):
            raise TypeError("normalisation must be a LegNormalisationSpec or None")

    @property
    def effective_unit(self) -> str:
        if self.normalisation is not None and self.normalisation.target_unit is not None:
            return self.normalisation.target_unit
        return self.unit

    @property
    def effective_currency(self) -> str | None:
        if self.normalisation is not None and self.normalisation.target_currency is not None:
            return self.normalisation.target_currency
        return self.currency


@dataclass(frozen=True, slots=True, kw_only=True)
class RatioLevelEvaluation:
    """Result of resolving numerator, denominator, and ratio ``R = (a * S_1) / (b * S_2)``."""

    status: EvaluationStatus
    ratio_value: Decimal | None
    scaled_numerator: Decimal | None
    scaled_denominator: Decimal | None
    numerator_unit: str
    denominator_unit: str
    ratio_unit: str
    near_zero_warning: bool = False
    unresolved: tuple[str, ...] = ()
    diagnostics: tuple[str, ...] = ()


def _derive_ratio_unit(num_unit: str, den_unit: str) -> str:
    if num_unit == den_unit:
        return "1"
    if are_units_compatible(num_unit, den_unit):
        return f"({num_unit})/({den_unit})"
    return f"({num_unit})/({den_unit})"


@dataclass(frozen=True, kw_only=True)
class BaseRatioPayoff(NonLinearPayoff):
    """Common immutable base for commodity ratio payoffs (Section 15).

    Computes ``R = (a * S_1) / (b * S_2)`` under an explicit :class:`DenominatorPolicy`,
    then applies a separate contractual monetary multiplier ``M``:
    - ``LINEAR``: ``Pi = M * (R - K)``
    - ``CALL``:   ``Pi = M * max(R - K, 0)``
    - ``PUT``:    ``Pi = M * max(K - R, 0)``
    """

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.MULTI_ASSET,
            PayoffCapability.SCALAR,
        }
    )

    numerator: RatioLegSpec
    denominator: RatioLegSpec
    currency: str
    mode: SpreadPayoffMode = SpreadPayoffMode.LINEAR
    strike: Decimal = Decimal("0")
    monetary_multiplier: Decimal | None = Decimal("1")
    monetary_multiplier_reference: str | None = None
    contract_multiplier: Decimal = Decimal("1")
    denominator_policy: DenominatorPolicy = field(default_factory=DenominatorPolicy)
    allow_cross_currency_ratio: bool = False
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.numerator, RatioLegSpec):
            raise TypeError("numerator must be a RatioLegSpec")
        if not isinstance(self.denominator, RatioLegSpec):
            raise TypeError("denominator must be a RatioLegSpec")
        if not isinstance(self.denominator_policy, DenominatorPolicy):
            raise TypeError("denominator_policy must be a DenominatorPolicy")
        if not isinstance(self.allow_cross_currency_ratio, bool):
            raise TypeError("allow_cross_currency_ratio must be a bool")

        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))

        # Compatible currency treatment: reject mismatched effective leg currencies unless explicitly allowed
        n_ccy = self.numerator.effective_currency
        d_ccy = self.denominator.effective_currency
        if not self.allow_cross_currency_ratio and n_ccy is not None and d_ccy is not None and n_ccy != d_ccy:
            raise ValueError(
                f"Incompatible ratio leg currencies: numerator {n_ccy!r} vs denominator {d_ccy!r}. "
                "Supply an explicit FX normalisation on one leg or set allow_cross_currency_ratio=True."
            )

        m = self.mode if isinstance(self.mode, SpreadPayoffMode) else SpreadPayoffMode(str(self.mode))
        object.__setattr__(self, "mode", m)
        object.__setattr__(self, "strike", _exact_decimal(self.strike, "strike"))

        mm = _exact_decimal(self.monetary_multiplier, "monetary_multiplier") if self.monetary_multiplier is not None else None
        if mm is not None and mm < Decimal("0"):
            raise ValueError(f"monetary_multiplier must be >= 0 (got {mm})")
        object.__setattr__(self, "monetary_multiplier", mm)
        if self.monetary_multiplier_reference is not None:
            object.__setattr__(
                self,
                "monetary_multiplier_reference",
                _text(self.monetary_multiplier_reference, "monetary_multiplier_reference"),
            )
        if self.monetary_multiplier is None and self.monetary_multiplier_reference is None:
            raise ValueError("BaseRatioPayoff requires either monetary_multiplier or monetary_multiplier_reference")

        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)

    @property
    def ratio_unit(self) -> str:
        return _derive_ratio_unit(self.numerator.effective_unit, self.denominator.effective_unit)

    def get_underlying_references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((self.numerator.observable_key, self.denominator.observable_key)))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:numerator:{self.numerator.leg_id}",
                dependency_kind="observable",
                target_reference=self.numerator.observable_key,
            ),
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:denominator:{self.denominator.leg_id}",
                dependency_kind="observable",
                target_reference=self.denominator.observable_key,
            ),
        ]
        if self.numerator.normalisation is not None and self.numerator.normalisation.fx_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:numerator:fx",
                    dependency_kind="fx",
                    target_reference=self.numerator.normalisation.fx_reference,
                )
            )
        if self.denominator.normalisation is not None and self.denominator.normalisation.fx_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:denominator:fx",
                    dependency_kind="fx",
                    target_reference=self.denominator.normalisation.fx_reference,
                )
            )
        if self.monetary_multiplier_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:multiplier",
                    dependency_kind="parameter",
                    target_reference=self.monetary_multiplier_reference,
                )
            )
        return tuple(deps)

    def _resolve_leg(self, leg: RatioLegSpec, context: Any) -> tuple[Decimal | None, tuple[str, ...]]:
        raw, ok = resolve_linear_input(context, leg.observable_key)
        if not ok or raw is None:
            return None, (leg.observable_key,)
        val, fx_miss = normalise_leg_price(raw, leg.normalisation, context)
        if fx_miss:
            return None, fx_miss
        return val, ()

    def compute_ratio(self, context: Any) -> RatioLevelEvaluation:
        """Resolve numerator and denominator and compute ``R = (a * S_1) / (b * S_2)``."""
        s1, miss1 = self._resolve_leg(self.numerator, context)
        s2, miss2 = self._resolve_leg(self.denominator, context)
        missing = tuple(dict.fromkeys((*miss1, *miss2)))
        if missing or s1 is None or s2 is None:
            is_partial = (s1 is not None) != (s2 is not None)
            return RatioLevelEvaluation(
                status=EvaluationStatus.PARTIAL if is_partial else EvaluationStatus.UNRESOLVED,
                ratio_value=None,
                scaled_numerator=None if s1 is None else (self.numerator.coefficient * s1),
                scaled_denominator=None if s2 is None else (self.denominator.coefficient * s2),
                numerator_unit=self.numerator.effective_unit,
                denominator_unit=self.denominator.effective_unit,
                ratio_unit=self.ratio_unit,
                unresolved=missing,
            )

        de: DenominatorEvaluation = evaluate_ratio_quotient(
            s1,
            s2,
            numerator_coeff=self.numerator.coefficient,
            denominator_coeff=self.denominator.coefficient,
            policy=self.denominator_policy,
        )
        if not de.is_valid:
            return RatioLevelEvaluation(
                status=EvaluationStatus.UNRESOLVED if de.is_unresolved else EvaluationStatus.INVALID,
                ratio_value=None,
                scaled_numerator=de.scaled_numerator,
                scaled_denominator=de.scaled_denominator,
                numerator_unit=self.numerator.effective_unit,
                denominator_unit=self.denominator.effective_unit,
                ratio_unit=self.ratio_unit,
                near_zero_warning=de.near_zero_warning,
                unresolved=(self.denominator.observable_key,) if de.is_unresolved else (),
                diagnostics=de.diagnostics,
            )

        return RatioLevelEvaluation(
            status=EvaluationStatus.COMPLETE,
            ratio_value=de.ratio_value,
            scaled_numerator=de.scaled_numerator,
            scaled_denominator=de.scaled_denominator,
            numerator_unit=self.numerator.effective_unit,
            denominator_unit=self.denominator.effective_unit,
            ratio_unit=self.ratio_unit,
            near_zero_warning=de.near_zero_warning,
            diagnostics=de.diagnostics,
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        re = self.compute_ratio(context)
        m_val, ok_m = resolve_linear_input(
            context,
            self.monetary_multiplier_reference,
            static_value=self.monetary_multiplier,
            is_parameter=True,
        )
        m_miss = () if (ok_m and m_val is not None) else (self.monetary_multiplier_reference or "monetary_multiplier",)

        if re.status is not EvaluationStatus.COMPLETE or re.ratio_value is None or m_miss:
            status = re.status if re.status is not EvaluationStatus.COMPLETE else EvaluationStatus.UNRESOLVED
            unres = tuple(dict.fromkeys((*re.unresolved, *m_miss)))
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=status,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=unres,
                diagnostics=(
                    f"numerator_unit={re.numerator_unit}",
                    f"denominator_unit={re.denominator_unit}",
                    f"ratio_unit={re.ratio_unit}",
                    *re.diagnostics,
                ),
            )

        assert m_val is not None
        if m_val < Decimal("0"):
            raise ValueError(f"Resolved monetary_multiplier must be >= 0 (got {m_val})")

        eff_multiplier = m_val * self.contract_multiplier
        if self.mode is SpreadPayoffMode.LINEAR:
            per_ratio_unit = re.ratio_value - self.strike
        elif self.mode is SpreadPayoffMode.CALL:
            per_ratio_unit = call_intrinsic_per_unit(re.ratio_value, self.strike)
        else:
            per_ratio_unit = put_intrinsic_per_unit(re.ratio_value, self.strike)

        signed = apply_rounding(
            eff_multiplier * per_ratio_unit * self.position_side.sign,
            self.rounding,
            unit=self.currency,
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=eff_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"ratio_value={format(re.ratio_value.normalize(), 'f')}",
                f"ratio_unit={re.ratio_unit}",
                f"numerator_unit={re.numerator_unit}",
                f"denominator_unit={re.denominator_unit}",
                f"monetary_multiplier={format(eff_multiplier.normalize(), 'f')}",
                *re.diagnostics,
            ),
        )
